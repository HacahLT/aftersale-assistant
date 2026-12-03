<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'

const input = ref('查一下工单 T-1001')
const sending = ref(false)
const messages = ref([])
const listRef = ref(null)

// ---------------- 演示访问控制（第 6 周）----------------
const token = ref(localStorage.getItem('demo_token') || '')
const authed = computed(() => !!token.value)
const loginPassword = ref('')
const loginError = ref('')
const loggingIn = ref(false)
const quota = ref(null)
// 首屏不拦：页面始终可看，点功能时才弹登录框
const showLogin = ref(false)
let afterLogin = null

function authHeaders(extra = {}) {
  return token.value ? { ...extra, Authorization: `Bearer ${token.value}` } : extra
}

function clearToken(message = '') {
  token.value = ''
  localStorage.removeItem('demo_token')
  if (message) loginError.value = message
}

/** 需要登录才能继续的动作：没 token 就弹框，登录成功后自动接着做。 */
function requireLogin(action) {
  if (token.value) {
    action()
    return
  }
  afterLogin = action
  loginError.value = ''
  showLogin.value = true
}

async function login() {
  const pwd = loginPassword.value.trim()
  if (!pwd || loggingIn.value) return
  loggingIn.value = true
  loginError.value = ''
  try {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: pwd }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(data.detail || `登录失败: ${res.status}`)
    token.value = data.token
    localStorage.setItem('demo_token', data.token)
    quota.value = { client: data.client_left, global: data.global_left }
    loginPassword.value = ''
    showLogin.value = false
    const next = afterLogin
    afterLogin = null
    if (next) next()
  } catch (err) {
    loginError.value = err.message || String(err)
  } finally {
    loggingIn.value = false
  }
}

function closeLogin() {
  showLogin.value = false
  afterLogin = null
  loginError.value = ''
}

async function refreshQuota() {
  try {
    const res = await fetch('/api/auth/status', { headers: authHeaders() })
    if (res.status === 401) {
      clearToken('登录已过期，请重新输入演示密码')
      return
    }
    const data = await res.json()
    quota.value = { client: data.client_left, global: data.global_left }
  } catch {
    // 查询额度失败不影响使用
  }
}

onMounted(() => {
  if (token.value) refreshQuota()
})

function scrollToBottom() {
  nextTick(() => {
    if (listRef.value) {
      listRef.value.scrollTop = listRef.value.scrollHeight
    }
  })
}

function parseSseChunk(buffer) {
  const events = []
  const parts = buffer.split('\n\n')
  const rest = parts.pop() ?? ''
  for (const part of parts) {
    if (!part.trim()) continue
    let event = 'message'
    const dataLines = []
    for (const line of part.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!dataLines.length) continue
    try {
      events.push({ event, data: JSON.parse(dataLines.join('\n')) })
    } catch {
      events.push({ event, data: { raw: dataLines.join('\n') } })
    }
  }
  return { events, rest }
}

// 渲染助手回复的 Markdown；先消毒（防 XSS），再把 [1][2] 引用编号高亮
function renderContent(text) {
  if (!text) return ''
  const raw = marked.parse(text, { breaks: true })
  const safe = DOMPurify.sanitize(raw)
  return safe.replace(/\[(\d+)\]/g, '<span class="cite-ref">[$1]</span>')
}

function send() {
  const text = input.value.trim()
  if (!text || sending.value) return
  // 页面不拦，点「发送」时才要求登录
  requireLogin(() => doSend(text))
}

async function doSend(text) {
  messages.value.push({ role: 'user', content: text })
  input.value = ''
  sending.value = true
  scrollToBottom()

  const assistant = {
    role: 'assistant',
    content: '',
    tools: [],
    citations: [],
    proposals: [],
  }
  messages.value.push(assistant)

  const history = messages.value
    .filter((m) => m.role === 'user' || (m.role === 'assistant' && m.content))
    .slice(0, -1)
    .map((m) => ({ role: m.role, content: m.content }))
  history.push({ role: 'user', content: text })

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ messages: history }),
    })
    if (res.status === 401) {
      clearToken('登录已过期，请重新登录后再发送')
      showLogin.value = true
      afterLogin = null
      throw new Error('未登录，请重新登录后再试')
    }
    if (res.status === 429) {
      const data = await res.json().catch(() => ({}))
      throw new Error(data.detail || '今日演示额度已用完')
    }
    if (!res.ok || !res.body) {
      throw new Error(`请求失败: ${res.status}`)
    }

    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const { events, rest } = parseSseChunk(buffer)
      buffer = rest
      for (const { event, data } of events) {
        if (event === 'token') {
          assistant.content += data.content || ''
          scrollToBottom()
        } else if (event === 'tool_call') {
          assistant.tools.push({
            id: data.id,
            name: data.name,
            arguments: data.arguments,
            result: null,
          })
          scrollToBottom()
        } else if (event === 'tool_result') {
          const item = assistant.tools.find((t) => t.id === data.id)
          if (item) item.result = data.result
          else {
            assistant.tools.push({
              id: data.id,
              name: data.name,
              arguments: {},
              result: data.result,
            })
          }
          scrollToBottom()
        } else if (event === 'citation') {
          assistant.citations.push({
            ref: data.ref,
            title: data.title,
            seq: data.seq,
            score: data.score,
            snippet: data.snippet,
          })
          scrollToBottom()
        } else if (event === 'ticket_proposal') {
          // 待确认建单：只渲染确认卡片，真正写库在用户点「确认」后
          assistant.proposals.push({
            proposalId: data.proposal_id,
            ticket: data.ticket || {},
            status: 'pending',
            result: null,
            error: null,
          })
          scrollToBottom()
        } else if (event === 'error') {
          assistant.content += `\n[错误] ${data.message || '未知错误'}`
        }
      }
    }
  } catch (err) {
    assistant.content = `[错误] ${err.message || err}`
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

async function confirmProposal(proposal) {
  if (proposal.status !== 'pending') return
  proposal.status = 'confirming'
  try {
    const res = await fetch('/api/tickets/confirm', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ proposal_id: proposal.proposalId }),
    })
    if (res.status === 401) {
      clearToken('登录已过期，请重新登录后再发送')
      showLogin.value = true
      afterLogin = null
      throw new Error('未登录，请重新登录后再试')
    }
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      throw new Error(data.detail || `确认失败: ${res.status}`)
    }
    proposal.status = 'confirmed'
    proposal.result = data.ticket
  } catch (err) {
    proposal.status = 'failed'
    proposal.error = err.message || String(err)
  } finally {
    scrollToBottom()
  }
}

async function cancelProposal(proposal) {
  if (proposal.status !== 'pending') return
  proposal.status = 'cancelled'
  try {
    await fetch('/api/tickets/cancel', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ proposal_id: proposal.proposalId }),
    })
  } catch {
    // 取消失败不影响界面：提案到期后后端会自动清理
  }
  scrollToBottom()
}

function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}
</script>

<template>
  <!-- 首屏不拦：页面先给人看，点功能时才弹登录框 -->
  <div class="page">
    <header class="header">
      <h1>售后智能助手</h1>
      <p>
        知识库问答（带引用）+ 工单查询 + 报修建单
        <span v-if="quota" class="quota" :class="{ low: quota.client <= 5 }">
          · 今日剩余 {{ quota.client }} 次
        </span>
        <span v-else-if="!authed" class="quota">· 演示模式，点发送需输入访问密码</span>
        <button v-if="authed" class="logout" @click="clearToken()">退出</button>
      </p>
    </header>

    <main ref="listRef" class="messages">
      <div v-if="!messages.length" class="empty">
        试试发送：「空调保修多久」「查一下工单 T-1001」或「空调不制冷，帮我报修」
      </div>
      <div
        v-for="(msg, idx) in messages"
        :key="idx"
        class="bubble"
        :class="msg.role"
      >
        <div class="role">{{ msg.role === 'user' ? '你' : '助手' }}</div>
        <div v-if="msg.tools?.length" class="tools">
          <div v-for="tool in msg.tools" :key="tool.id" class="tool">
            <div class="tool-title">调用工具：{{ tool.name }}</div>
            <pre>{{ JSON.stringify(tool.arguments, null, 2) }}</pre>
            <div v-if="tool.result" class="tool-result">
              <div class="tool-title">工具结果</div>
              <pre>{{ JSON.stringify(tool.result, null, 2) }}</pre>
            </div>
          </div>
        </div>
        <div v-if="msg.role === 'user'" class="content">{{ msg.content }}</div>
        <div
          v-else
          class="content md"
          v-html="msg.content ? renderContent(msg.content) : (sending ? '…' : '')"
        ></div>
        <div v-if="msg.citations?.length" class="citations">
          <div class="cite-title">引用来源</div>
          <div v-for="c in msg.citations" :key="c.ref" class="cite-card">
            <div class="cite-head">
              <span class="cite-ref">[{{ c.ref }}]</span>
              <span class="cite-src">{{ c.title }} #{{ c.seq }}</span>
              <span class="cite-score">{{ (c.score * 100).toFixed(0) }}%</span>
            </div>
            <div class="cite-snippet">{{ c.snippet }}</div>
          </div>
        </div>
        <div v-if="msg.proposals?.length" class="proposals">
          <div v-for="p in msg.proposals" :key="p.proposalId" class="proposal-card">
            <div class="proposal-head">
              <span class="proposal-badge">待确认建单</span>
              <span class="proposal-id">{{ p.proposalId }}</span>
            </div>
            <dl class="proposal-fields">
              <div><dt>标题</dt><dd>{{ p.ticket.title }}</dd></div>
              <div><dt>描述</dt><dd>{{ p.ticket.description }}</dd></div>
              <div><dt>联系电话</dt><dd>{{ p.ticket.contact }}</dd></div>
              <div><dt>优先级</dt><dd>{{ p.ticket.priority }}</dd></div>
            </dl>
            <div v-if="p.status === 'pending'" class="proposal-actions">
              <button class="btn-confirm" @click="confirmProposal(p)">确认建单</button>
              <button class="btn-cancel" @click="cancelProposal(p)">取消</button>
            </div>
            <div v-else-if="p.status === 'confirming'" class="proposal-note">提交中…</div>
            <div v-else-if="p.status === 'confirmed'" class="proposal-note ok">
              已创建工单 <strong>{{ p.result.id }}</strong>（状态：{{ p.result.status }}）
            </div>
            <div v-else-if="p.status === 'cancelled'" class="proposal-note">已取消</div>
            <div v-else-if="p.status === 'failed'" class="proposal-note err">
              失败：{{ p.error }}
            </div>
          </div>
        </div>
      </div>
    </main>

    <footer class="composer">
      <textarea
        v-model="input"
        rows="2"
        placeholder="输入消息，Enter 发送"
        :disabled="sending"
        @keydown="onKeydown"
      />
      <button :disabled="sending || !input.trim()" @click="send">
        {{ sending ? '发送中…' : '发送' }}
      </button>
    </footer>
  </div>

  <!-- 登录弹层：只在需要调用功能时出现 -->
  <div v-if="showLogin" class="gate" @click.self="closeLogin">
    <div class="gate-card">
      <h1>请输入演示密码</h1>
      <p class="gate-tip">
        本站公开演示，涉及模型调用的功能需要访问密码。<br />请联系项目作者获取。
      </p>
      <input
        v-model="loginPassword"
        type="password"
        placeholder="演示密码"
        autofocus
        @keydown.enter="login"
      />
      <button :disabled="!loginPassword.trim() || loggingIn" @click="login">
        {{ loggingIn ? '验证中…' : '确认' }}
      </button>
      <button class="ghost" @click="closeLogin">取消</button>
      <p v-if="loginError" class="gate-error">{{ loginError }}</p>
    </div>
  </div>
</template>

<style scoped>
.gate {
  position: fixed;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(17, 24, 39, 0.45);
  padding: 24px;
  box-sizing: border-box;
  font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  color: #1f2937;
  z-index: 50;
}

.logout {
  margin-left: 8px;
  border: none;
  background: none;
  color: #6b7280;
  font: inherit;
  cursor: pointer;
  text-decoration: underline;
  padding: 0;
}

.gate-card {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  padding: 32px 28px;
  width: 100%;
  max-width: 380px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
  text-align: center;
}

.gate-card h1 {
  margin: 0 0 8px;
  font-size: 1.3rem;
}

.gate-tip {
  color: #6b7280;
  font-size: 0.85rem;
  margin: 0 0 16px;
  line-height: 1.6;
}

.gate-card input {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  border: 1px solid #d1d5db;
  border-radius: 10px;
  font: inherit;
  margin-bottom: 10px;
}

.gate-card button {
  width: 100%;
  padding: 10px;
  border: none;
  border-radius: 10px;
  background: #2563eb;
  color: #fff;
  font: inherit;
  cursor: pointer;
}

.gate-card button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.gate-card button.ghost {
  background: #fff;
  color: #6b7280;
  border: 1px solid #d1d5db;
  margin-top: 8px;
}

.gate-error {
  color: #b91c1c;
  font-size: 0.85rem;
  margin: 12px 0 0;
}

.quota {
  color: #6b7280;
}

.quota.low {
  color: #b45309;
  font-weight: 600;
}

.page {
  max-width: 860px;
  margin: 0 auto;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  padding: 20px 16px 24px;
  box-sizing: border-box;
  font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  color: #1f2937;
}

.header h1 {
  margin: 0 0 6px;
  font-size: 1.5rem;
}

.header p {
  margin: 0;
  color: #6b7280;
  font-size: 0.9rem;
}

.messages {
  flex: 1;
  overflow-y: auto;
  margin: 16px 0;
  padding: 12px;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  background: #fafafa;
}

.empty {
  color: #9ca3af;
  text-align: center;
  margin-top: 48px;
}

.bubble {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  max-width: 90%;
  white-space: pre-wrap;
  word-break: break-word;
}

.bubble.user {
  margin-left: auto;
  background: #dbeafe;
}

.bubble.assistant {
  margin-right: auto;
  background: #fff;
  border: 1px solid #e5e7eb;
}

.role {
  font-size: 0.75rem;
  color: #6b7280;
  margin-bottom: 4px;
}

.tools {
  margin-bottom: 8px;
}

.tool {
  background: #f3f4f6;
  border-radius: 8px;
  padding: 8px;
  margin-bottom: 6px;
  font-size: 0.8rem;
}

.tool-title {
  font-weight: 600;
  margin-bottom: 4px;
}

.tool pre {
  margin: 0;
  overflow-x: auto;
  white-space: pre-wrap;
}

.citations {
  margin-top: 8px;
  border-top: 1px solid #e5e7eb;
  padding-top: 8px;
}

.cite-title {
  font-size: 0.75rem;
  color: #6b7280;
  margin-bottom: 6px;
}

.cite-card {
  background: #f3f4f6;
  border-radius: 8px;
  padding: 6px 8px;
  margin-bottom: 6px;
  font-size: 0.8rem;
}

.cite-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.cite-src {
  font-weight: 600;
}

.cite-score {
  margin-left: auto;
  color: #6b7280;
  font-size: 0.75rem;
}

.cite-snippet {
  white-space: pre-wrap;
  word-break: break-word;
  color: #4b5563;
}

.proposals {
  margin-top: 8px;
}

.proposal-card {
  border: 1px solid #fbbf24;
  background: #fffbeb;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
  font-size: 0.85rem;
  white-space: normal;
}

.proposal-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.proposal-badge {
  background: #f59e0b;
  color: #fff;
  font-size: 0.7rem;
  padding: 2px 6px;
  border-radius: 4px;
}

.proposal-id {
  margin-left: auto;
  color: #9ca3af;
  font-size: 0.7rem;
}

.proposal-fields {
  margin: 0 0 8px;
  display: grid;
  gap: 4px;
}

.proposal-fields > div {
  display: flex;
  gap: 8px;
}

.proposal-fields dt {
  color: #92400e;
  min-width: 64px;
  flex-shrink: 0;
}

.proposal-fields dd {
  margin: 0;
  flex: 1;
  word-break: break-word;
}

.proposal-actions {
  display: flex;
  gap: 8px;
}

.btn-confirm {
  border: none;
  border-radius: 6px;
  background: #16a34a;
  color: #fff;
  padding: 5px 14px;
  font: inherit;
  cursor: pointer;
}

.btn-cancel {
  border: 1px solid #d1d5db;
  border-radius: 6px;
  background: #fff;
  color: #4b5563;
  padding: 5px 14px;
  font: inherit;
  cursor: pointer;
}

.proposal-note {
  color: #6b7280;
  font-size: 0.8rem;
}

.proposal-note.ok {
  color: #15803d;
  font-weight: 600;
}

.proposal-note.err {
  color: #b91c1c;
}

.composer {
  display: flex;
  gap: 8px;
}

.composer textarea {
  flex: 1;
  resize: vertical;
  border: 1px solid #d1d5db;
  border-radius: 10px;
  padding: 10px 12px;
  font: inherit;
}

.composer button {
  min-width: 96px;
  border: none;
  border-radius: 10px;
  background: #2563eb;
  color: #fff;
  font: inherit;
  cursor: pointer;
}

.composer button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>

<style>
/* Markdown 渲染内容（v-html 注入，需非 scoped 才能命中；.md 只作用于助手回复） */
.content.md {
  white-space: normal;
}

.content.md p {
  margin: 0 0 6px;
}

.content.md ul,
.content.md ol {
  margin: 0 0 6px;
  padding-left: 20px;
}

.content.md li {
  margin: 2px 0;
}

.content.md strong {
  font-weight: 600;
}

.cite-ref {
  color: #2563eb;
  font-weight: 600;
}
</style>
