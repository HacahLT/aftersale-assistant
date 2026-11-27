# 第 4 周计划：售后 Agent 闭环（建单 + HITL + 对照实现）

> 状态：**已完成**（2026-11-27）
> 日期：2026-11-26（初版） / 2026-11-27（完成）
> 关联：[学习与作品计划](学习与作品计划.md) 第 4 周；[第 2 周 RAG 计划](第2周-RAG计划.md)；[第 3 周调优计划](第3周-RAG调优计划.md)；过程与话术见 [第 4 周 Agent 面试要点](../interview/第4周-Agent面试要点.md)

---

## 一、主题与口径

**主题：售后 Agent 闭环 —— 从「只能查」到「能建单，且必须人确认」。**

第 2、3 周做完了「读」的能力（查工单、查知识库），这周补「写」：创建工单 + 人工确认（HITL），并用两种框架写法对照、把工具标准化成 MCP Server。

| 决策点 | 口径（与计划初稿的差异已标注） |
|--------|------|
| HITL 实现 | **两阶段**：模型只生成提案（不写库），用户在前端确认后调 `/api/tickets/confirm` 才 INSERT |
| 工单存储 | 从 `tickets.json` **迁到 PostgreSQL**（`tickets` 表 + `ticket_seq` 序列） |
| LangChain 对照 | **缩范围**：只用 LangGraph 对照「工具封装 + 循环控制 + 状态管理」，不做全量重写、不接 SSE |
| MCP 验证 | **用自写最小 client + Inspector**，不依赖 Claude Desktop |
| 前端交互 | 「待确认建单卡片」（内联卡片，非 modal）—— 多个提案能留在历史里可追溯 |

---

## 二、总览与完成情况

| # | 任务 | 验收 | 状态 |
|---|---|---|---|
| 1 | 工单落库（建表 + 迁移 + 仓储层） | `get_ticket` 改读 PG，5 条 mock 数据入库 | ✅ |
| 2 | 创建工单：先提案、不写库 | 工具返回 `pending_confirmation` + `proposal_id` | ✅ |
| 3 | 前端确认卡片（HITL 第二阶段） | 点确认 → 生成真实工单号；重复确认不重复建单 | ✅ |
| 4 | Agent 循环限制与建单接入 | 3 个工具共存；`max_tool_rounds` 3 → 4 | ✅ |
| 5 | LangGraph 对照版 | 查单 / 知识问答 / 建单三场景行为与手写版一致 | ✅ |
| 6 | MCP Server（3 工具） | 外部客户端能 list_tools 并调用 | ✅ |

**里程碑达成**：三条演示脚本（知识问答、查单、建单）全部稳定；手写版与 LangGraph 版都能跑；工具已 MCP 化。

---

## 三、各任务实现要点

### 任务 1｜工单落库

**表结构**（`schema.sql`）：

```sql
CREATE TABLE IF NOT EXISTS tickets (
    id          TEXT PRIMARY KEY,      -- 工单号，如 T-1001
    title       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT '待处理',
    contact     TEXT NOT NULL,
    description TEXT NOT NULL,
    priority    TEXT NOT NULL DEFAULT 'medium',
    assignee    TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE SEQUENCE IF NOT EXISTS ticket_seq START WITH 1006;   -- 新单号从 T-1006 起
```

**关键点**：

- 工单号不再手写，改由 `'T-' || nextval('ticket_seq')` 生成；迁移脚本 `setval` 对齐到现有最大号
- **asyncpg 不做隐式类型转换**：`created_at` 必须传 `datetime` 对象，否则报 `expected a datetime.date or datetime.datetime instance, got 'str'`
- **时区**：asyncpg 取回的 `timestamptz` 是 UTC（`2026-10-28T02:20:00+00:00`），仓储层转回 `+08:00` 再给模型，否则跨日工单会显示错日期

产出：`backend/app/db/tickets_repo.py`（`get_ticket` / `create_ticket` / `list_tickets`）、`scripts/migrate_tickets.py`。

### 任务 2｜创建工单 = 只提案

`tools/tickets.py` 的 `execute_create_ticket`：

1. 校验必填（title / description / contact），缺失返回 `missing_fields` + `missing` 列表
2. 调用 `ticket_proposals.create_proposal` 生成 `proposal_id`，**不写库**
3. 返回 `{"status": "pending_confirmation", "proposal_id": ..., 参数副本}`

**提案存储**（`services/ticket_proposals.py`）：

- 进程内字典，TTL 600 秒
- `pop_proposal` **取出即删**：同一 `proposal_id` 点两次确认，第二次 404 —— 防重复建单（幂等保护）
- 正式环境应换 Redis（重启丢失、单进程限制是已知局限）

### 任务 3｜前端确认卡片（HITL 第二阶段）

- Agent 在 `create_ticket` 后推送新的 SSE 事件 `ticket_proposal`
- 前端把它存进该条助手消息的 `proposals`，渲染成琥珀色「待确认」卡片（字段 + 确认/取消按钮）
- 点确认 → `POST /api/tickets/confirm {proposal_id}` → 后端 `pop_proposal` + 真正 INSERT → 返回 `T-1006`
- 卡片状态机：`pending → confirming → confirmed / failed`，取消走 `cancelled`

**为什么不用 modal 弹窗**：对话里可能同时出现多个提案，卡片能留在历史里（用户之后还能看到「那张单我确认过了」）；modal 一关就找不回来。

### 任务 4｜循环限制与建单接入

- 工具总数 3 个：`get_ticket` / `search_knowledge` / `create_ticket`
- `max_tool_rounds` 3 → **4**：建单可能需要「查重 → 建单 → 说确认话术」多步
- prompt 明确两条规则：
  - 用户原话已能概括问题就直接用作描述，**不要为凑细节反复追问**
  - `create_ticket` 返回提案后说「请在页面确认后提交」，**不能说「已创建」**；`proposal_id` 不是工单号

### 任务 5｜LangGraph 对照版

`scripts/agent_langgraph_demo.py`（命令行 demo，不接 SSE，前端仍走手写版）：

| 对照点 | 手写版（`services/agent.py`） | LangGraph 版 |
|---|---|---|
| **工具封装** | 手写三份 JSON schema dict（`type`/`function`/`parameters`/`required`）+ `_run_tool` 手动 if/elif 分发 | `@tool` 装饰器，schema 由函数签名 + docstring 自动生成 |
| **循环控制** | `for _ in range(max_tool_rounds)` + 手动解析流式 `tool_calls` 增量、执行、append 回 history | `StateGraph` 的 `agent → tools → agent` 边 + `tools_condition` 条件边，轮次由 `recursion_limit` 兜底 |
| **状态管理** | 函数内 `history: list`，每步 `history.append(...)` | `TypedDict` state + `add_messages` reducer，节点只返回增量 |

**验证**：查单 / 知识问答（带引用）/ 建单三场景输出与手写版一致。

### 任务 6｜MCP 化

- `scripts/mcp_server.py`：`FastMCP` + `@mcp.tool()` 注册 3 个工具，stdio 传输
- `scripts/mcp_client_demo.py`：最小客户端（`StdioServerParameters` → `initialize` → `list_tools` → `call_tool`）
- **工具函数复用已有实现**（不复制逻辑），所以同一套业务能力同时供 Agent、MCP 客户端、命令行使用

**验证结果**：

```
工具列表: get_ticket / search_knowledge / create_ticket（描述取自 docstring）
get_ticket(T-1001) → 完整工单（时间已转 +08:00）
search_knowledge("空调保修多久") → found: true, reason: strong, max_cos: 0.7387, lead: 0.1011
```

**依赖坑**：mcp 2.0 是破坏性升级（`FastMCP` → `MCPServer`、路径改为 `mcp.server.mcpserver`），`requirements.txt` 锁 `mcp>=1.0.0,<2`。

---

## 四、代码改动清单

| 文件 | 动作 |
|---|---|
| `backend/app/db/schema.sql` | 加 `tickets` 表 + `ticket_seq` + 索引 |
| `backend/app/db/tickets_repo.py` | 新增：工单读写（含时区转换） |
| `backend/app/services/ticket_proposals.py` | 新增：提案存储（TTL + 取出即删） |
| `backend/app/tools/tickets.py` | 改：`get_ticket` 改读 PG；新增 `create_ticket` |
| `backend/app/api/tickets.py` | 新增：`confirm` / `cancel` / `pending` |
| `backend/app/services/agent.py` | 改：注册第 3 个工具、`ticket_proposal` 事件、prompt |
| `backend/app/core/config.py` | 改：`max_tool_rounds` 3 → 4 |
| `backend/scripts/migrate_tickets.py` | 新增：JSON → PG 迁移 |
| `backend/scripts/agent_langgraph_demo.py` | 新增：LangGraph 对照版 |
| `backend/scripts/mcp_server.py` / `mcp_client_demo.py` | 新增：MCP Server 与客户端验证 |
| `backend/requirements.txt` | 加 langgraph / langchain-core / langchain-openai / mcp（锁 <2） |
| `frontend/src/App.vue` | 改：`ticket_proposal` 事件 + 建单确认卡片 |

---

## 五、验收标准（本周完成的定义）

- [x] 工单落库，`get_ticket` 从 PG 读取（5 条 mock 已迁移，序列对齐到 1005）
- [x] `create_ticket` 只生成提案，确认前库里不新增工单
- [x] 前端确认后生成真实工单号；`pop_proposal` 防重复确认
- [x] 三条演示脚本稳定（知识问答带引用 / 查单 / 建单确认）
- [x] LangGraph 版三场景可跑，能讲清三处差异
- [x] MCP Server 可被外部客户端发现并调用
- [ ] 简历更新并投递（第 8 周持续做）

---

## 六、已知局限

| 局限 | 说明 | 后续 |
|---|---|---|
| 提案存内存 | 单进程有效，重启丢失 | 正式环境换 Redis |
| 建单不校验重复 | 同一电话/同类问题可重复建单（模型会提示但后端不拦） | 可加「同联系方式+未关闭工单」查重 |
| LangGraph 版无流式 | 只做命令行对照 | 若前端要切换需接 `astream_events` |
| MCP 仅 stdio | 已够 Claude Desktop / Inspector 使用 | 需要时可加 `streamable-http` |
| 只支持 md/txt 上传 | PDF 未接入 | 视需求再加 |

---

## 七、不在本周做

- 工单状态流转（分派、关闭）→ 作品不做，讲「可对接真实工单系统」
- 真实工单系统对接 → 明确用 mock/PG
- 多 Agent / 复杂编排 → 计划明确不做
- 评测黄金集 → 第 5 周

---

## 修订记录

| 日期 | 说明 |
|------|------|
| 2026-11-26 | 初版：按 D1–D5 拆解，确定 HITL 两阶段、LangGraph 缩范围、MCP 用 Inspector |
| 2026-11-27 | 标记完成：补实现要点、对照表、踩坑（asyncpg 时间类型、时区、mcp 2.x）与已知局限 |
