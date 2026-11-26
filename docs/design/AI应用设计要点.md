# AI 应用设计要点

> 基于本仓库 `backend/app/services/agent.py`、`tools/`、前端对话组装逻辑整理。  
> 用途：记录 Agent / 工具调用 / 上下文记忆，以及 RAG 检索（召回 / 精排 / 拒答）等可复用的设计要点，不绑定某一周的业务进度。

---

## 1. 核心心智模型

Agent 在本项目里不是「一个会自己跑的机器人类」，而是：

```text
把 messages + tools 交给大模型
  → 模型决定：直接说话 或 发起 function call
  → 若要工具：本地执行 → 结果写回 messages → 再问模型
  → 用 SSE 把过程推给前端
```

代码只做**协议执行器**，不做「用户话里有没有工单号」这类规则意图分类。  
「要不要调工具」由模型根据 system prompt + tools 说明书 + `tool_choice="auto"` 决定。

---

## 2. 工具调用（Function Calling）设计

### 2.1 三件套缺一不可

| 部件 | 本项目位置 | 作用 |
|------|------------|------|
| System prompt | `agent.py` 的 `SYSTEM_PROMPT` | 告诉模型规则（问工单必须查，勿编造） |
| Tools schema | `tools/tickets.py` 的 `GET_TICKET_TOOL` | 告诉模型「有哪些工具、参数长什么样」 |
| 执行层 | `execute_tool` / `get_ticket` | 模型不会真的跑代码；你们本地执行并回填结果 |

### 2.2 工具 JSON：协议壳 + 业务内容

发给模型的 tools 必须符合 **OpenAI 兼容 Function Calling** 格式（DeepSeek 同套）：

```json
{
  "type": "function",
  "function": {
    "name": "get_ticket",
    "description": "...",
    "parameters": { "type": "object", "properties": {...}, "required": [...] }
  }
}
```

- **不能乱改的**：`type` / `function` / `name` / `parameters` 等字段名与结构  
- **可以自定义的**：工具名、中文描述、参数名、是否必填  

`tool_choice="auto"`：允许模型自己选「只说话」或「先调工具」。

### 2.3 识别工具调用的方式

不是字符串匹配用户输入，而是读模型流式返回里的结构化字段：

```text
chunk.choices[0].delta.tool_calls 非空  → 本轮要调工具
只有 delta.content、没有 tool_calls     → 直接回答，结束
```

这些字段来自 **Chat Completions 流式协议**（经 `openai` SDK 解析为 `ChoiceDelta`），不是本项目自定义的。

### 2.4 流式下如何「拼出」一次完整 tool call

工具调用在 `stream=True` 时会被拆成多片 chunk。本项目用 `tool_calls_acc` 按 `index` 分槽累加：

| 字段 | 处理方式 | 原因 |
|------|----------|------|
| `index` | 作为槽位 key | 协议保证每片有，用于区分第几个工具 |
| `id` | 有则写入 | 通常只在首片出现，是整段标识 |
| `function.name` | 有则写入 | 一般一次给全 |
| `function.arguments` | 字符串 `+=` | 参数是 JSON **文本**，被切成多片 |
| `delta.content` | 列表 append / 立刻 SSE | 对用户说的话同样按 token 增量 |

拼完后再 `json.loads(arguments)` 得到真正的参数 dict，交给 `execute_tool`。

**设计要点：** 对「标识类」字段赋值；对「生成中的文本」字段累加。否则后一片会覆盖前一片，参数残缺。

### 2.5 工具循环与上限

```text
for _ in range(max_tool_rounds):   # 默认 3
    问模型（带 tools）
    若无 tool_calls → done，return
    若有 → 执行 → 结果 append 进 history → 继续下一圈

# 若 3 次仍在调工具：再问一次（不带 tools）强迫收尾
```

- **一轮** = 一次「带着 tools 定义去问模型」  
- 查一个工单的常见路径：第 1 次要工具 → 执行 → 第 2 次生成话术 → 结束  
- `max_tool_rounds` 是**防死循环的安全阀**，不是必须跑满 3 次  

### 2.6 把工具结果交还给模型（关键）

执行完工具后，必须按协议往 messages 里追加两类消息，再二次调用：

1. `assistant` + `tool_calls`：模型刚才的决定  
2. `role: "tool"` + `tool_call_id` + 结果 JSON：本地执行结果  

缺少第 2 步，模型下一轮仍看不到工单数据，只能瞎编或再调工具。

---

## 3. History /「记忆」设计

### 3.1 History 是什么

`history` = **这一次 `stream_chat()` 里，反复拿去问大模型的消息列表**。  
模型本身无会话状态；每次调用都必须把当前已知上下文再传一遍。

### 3.2 两层记忆，不要混

| 层 | 存活范围 | 装什么 | 作用 |
|----|----------|--------|------|
| A. 请求内 history | 单次 HTTP `/api/chat` | system + 前端消息 +（临时）tool 轨迹 | 支撑当轮工具循环 |
| B. 前端对话 messages | 页面生命周期 | 仅 user / 最终 assistant 正文 | 多轮追问时再 POST 给后端 |

要点：

- **跨多轮对话的「记忆」**主要靠前端把旧的 user/assistant 原文再次提交。  
- **当轮工具细节**（`tool_calls` / `tool` 结果）默认**不会**持久化进下一次 POST。  
- 下一轮模型只能看见上一轮助手**总结成中文**的那句话，除非再次调工具查询。

### 3.3 每次请求如何组装起点

后端 `_to_openai_messages`：

```text
history = [ system 强制插入 ] + 前端传来的 messages
```

前端发送前：

- 只保留 `user`，以及**已有 content 的** `assistant`  
- 不把「正在流式、content 为空」的助手气泡发给后端  

### 3.4 叠加示例

**用户第 1 次发送「查一下工单 T-1001」**

- 前端 POST：`[U1]`  
- 后端第 1 次问模型：`[S, U1]`  
- 调工具后第 2 次问模型：`[S, U1, assistant(tool_calls), tool(结果)]`  
- 结束后前端只存：`U1` + 助手最终中文 `A1`  

**用户第 2 次发送「那大概什么时候能修好？」**

- 前端 POST：`[U1, A1, U2]`  
- 后端新 history 起点：`[S, U1, A1, U2]`（system 重新插入；上轮 tool JSON 不在）  

设计取舍：实现简单、上下文更短；代价是模型不自动保留原始工单 JSON，复杂追问可能需再次 `get_ticket`。

---

## 4. 流式输出（模型流 → SSE）

### 4.1 两套流

| 流 | 来源 | 消费方式 |
|----|------|----------|
| 模型 chunk 流 | DeepSeek `stream=True` | `async for chunk in stream` |
| 浏览器 SSE 流 | `yield _sse(event, data)` | 前端 `fetch` + `parseSseChunk` |

关系：读模型增量 → 必要时拼工具 → `yield` 成 SSE → 前端渲染。

### 4.2 SSE 事件约定（本项目自定义）

与模型协议分开：SSE 的 `event` 名和 `data` 形状是前后端约定。

| event | 含义 |
|-------|------|
| `token` | 文字片段 |
| `tool_call` | 即将/正在调用的工具 |
| `tool_result` | 工具返回 |
| `done` | 正常结束 |
| `error` | 异常 |

格式：`event:` + `data:` + 空行 `\n\n`。前端用 buffer 处理半包。

### 4.3 为何 POST + 手写解析

标准 `EventSource` 只适合 GET；本接口要带 JSON body，故用 `fetch` 读 `ReadableStream`，自行按 SSE 协议拆包。

---

## 5. 配置与边界（和 Agent 相关的）

| 配置 | 作用 |
|------|------|
| `DEEPSEEK_*` | 模型与鉴权 |
| `max_tool_rounds` | 带 tools 问模型的最大次数 |
| `tickets_path` | mock 工单数据源 |

当前边界：

- 工单是本地 JSON，不是真实工单系统  
- 无登录、无服务端会话库；记忆在前端消息列表  
- RAG 检索链路（分块 / 向量 / 混合检索 / 拒答）在第 2~3 周落地，设计要点见第 6 节

---

## 6. RAG 检索三段式：召回 / 精排 / 拒答

> **混合检索解决「召回得全不全」，Rerank 解决「排得准不准」，阈值解决「该不该答」。**

| 阶段 | 手段 | 解决的问题 | 本项目状态 |
|------|------|-----------|------------|
| 召回 | 向量（pgvector 余弦）+ 关键词（jieba 分词写 `tsv`，GIN 索引）双路各取 20 条 | 别漏掉相关片段 | ✅ 已实现 |
| 融合 | `最终分 = cos + 0.15 × 归一化关键词分` | 两路结果怎么合并成一个可排序、可展示的分 | ✅ 已实现（早期用过 RRF，因排序与展示矛盾替换） |
| 精排 | Rerank（cross-encoder 重打分） | 让最相关的排前面 | ⚠️ 未实现（成本考虑，见 ADR/计划） |
| 拒答 | 三段式：`max_cos ≥ 0.68` 放行 / `< 0.45` 拒答 / 灰色区间看首名领先度 `lead ≥ 0.05` | 没依据时不瞎编 | ✅ 已实现（29 题评测：拒答 100%、误拒 0） |

**三个关键设计点**：

1. **融合用「加分制」而非 RRF**：RRF 只看名次不看分数，会出现「cos 63.7% 排在 62.0% 后面」的反直觉结果，且 `1/(60+rank)` 相邻名次只差 0.5%，区分度太低。加分制保证「单路命中的分数不挨罚、双路命中最多 +0.15」，排序依据与展示分数统一。
2. **拒答用 `max(cos)` 而非 Top-1 的 cos**：排序按 `cos + 关键词加成`，低 cos 块可能因加成排第一。实测中「客服电话」一题 Top1 的 cos 是 0.6564，真正该用的「保修政策」排第 5 但 cos 0.7117——按 Top1 判会误拒。
3. **拒答靠「首名领先度」而非单纯绝对阈值**：该答题第一名通常领先第二名 0.10+；不该答题所有片段只是同领域泛泛相关，lead 仅 0.005~0.011，差 10 倍。绝对阈值在该答/应拒两类问题上间隙甚至为负，不可用。

详细数据与迭代过程见 [第 3 周 RAG 调优实录](../interview/第3周-RAG调优实录.md)。

---

## 7. 可复用的设计清单（面试 / 下一项目）

1. **System + Tools + Executor 三件套**，用协议而不是 if-else 路由意图。  
2. **`tool_choice=auto` + 本地执行 + 结果回填 messages**，形成工具循环。  
3. **流式 tool call 按 index 分槽；id/name 写入，arguments/content 累加。**  
4. **限制 tool rounds**，避免模型连环调工具。  
5. **区分「请求内 history」与「跨轮前端记忆」**，清楚什么被持久化、什么只当轮有效。  
6. **SSE 把推理过程可视化**（tool_call / tool_result），便于演示与排障。  
7. **chunk 字段跟官方 schema，不跟业务自定义**；业务自定义放在 SSE / 领域工具实现里。

---

## 8. 对照代码入口

| 主题 | 文件 |
|------|------|
| Agent 主循环 | `backend/app/services/agent.py` |
| 工具定义与执行 | `backend/app/tools/tickets.py` |
| LLM 客户端 | `backend/app/services/llm.py` |
| HTTP / SSE 出口 | `backend/app/api/chat.py` |
| 前端历史组装与 SSE 解析 | `frontend/src/App.vue` |
| 配置 | `backend/app/core/config.py` |

相关说明文档：[项目流程与功能说明](../guide/项目流程与功能说明.md)
