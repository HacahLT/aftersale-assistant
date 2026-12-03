# 售后智能助手（aftersale-assistant）

企业售后场景作品：知识库问答（RAG，带引用）+ 查/建工单 Agent。

## 在线演示

**<http://8.148.236.237/>** —— 页面可直接打开；点功能时输入演示密码（单独提供）。

> 三道闸防滥用：Nginx 限流（30 次/分/IP）→ 登录换 token → 每日额度（单 IP 50 次、全站 300 次）。

![演示截图 1：知识库问答与引用来源](assets/image-20261126171405057.png)

![演示截图 2：查工单](assets/image-20261126171446785.png)

![演示截图 3：报修建单确认](assets/image-20261127112633501.png)

## 能做什么（演示）

| 演示 | 输入 | 效果 |
|---|---|---|
| 知识库问答 | 「空调保修多久」 | 混合检索（向量 + 关键词）→ 流式回答 + `[1][2]` 引用 → 下方「引用来源」卡片 |
| 查工单 | 「查一下工单 T-1001」 | 调 `get_ticket` → 从 PostgreSQL 读出状态（处理中 / 张师傅等） |
| **拒答** | 「你们支持花呗分期吗」 | 判定为知识库未覆盖 → 明确告知 + 建议转人工，**不编造** |
| **报修建单** | 「空调不制冷，帮我报修，电话 13800001111」 | `create_ticket` 只生成**待确认提案** → 卡片确认后才落库生成 `T-1006`（AI 不能擅自建单） |

## 评测数据（第 5 周，42 题）

| 类别 | 通过率 |
|---|---|
| 知识问答（18 题） | **18/18 = 100%** |
| 应拒答（12 题） | **12/12 = 100%** |
| 查工单（6 题） | **6/6 = 100%** |
| 建单（6 题） | **6/6 = 100%** |
| **整体** | **42/42 = 100%** |

| 性能 | 数值 |
|---|---|
| 平均响应 | **3.3 s** |
| 首 token | **2.5 s** |

**检索层**（30 题，只调 embedding）：Top1 命中 **94.4%**、拒答准确率 **100%**。

```powershell
# 端到端（需先起后端 + 隧道）
.\.venv\Scripts\python.exe backend\scripts\run_e2e_eval.py

# 检索层（便宜，只调 embedding）
.\.venv\Scripts\python.exe backend\scripts\run_retrieval_eval.py

# A/B 对比：关闭关键词路，只走向量
.\.venv\Scripts\python.exe backend\scripts\run_retrieval_eval.py --no-hybrid
```

> 评测结论（含 A/B 实验与失败归因）见 [第 5 周评测计划](docs/plan/第5周-评测计划.md)。

## 准备环境变量

复制 `.env.example` 为 `.env`，填入：

| 变量 | 说明 |
|---|---|
| `DEEPSEEK_API_KEY` | 对话模型（DeepSeek） |
| `EMBEDDING_API_KEY` | 向量化（硅基流动 `BAAI/bge-m3`，1024 维） |
| `DATABASE_URL` | PostgreSQL + pgvector，如 `postgresql://aftersale:密码@127.0.0.1:5432/aftersale` |

```powershell
cd D:\work\Code\aftersale-assistant
copy .env.example .env
# 编辑 .env，写入真实 Key 与数据库连接串
```

## 数据库准备（RAG 需要，一次即可）

1. 云服务器起 pgvector 容器（详见 [数据库部署与 SSH 隧道手册](docs/guide/数据库部署与SSH隧道手册.md)）
2. 本地起 SSH 隧道：`ssh -N pg-aftersale`
3. 建表（幂等，可重复执行）
4. 导入 20 篇语料 → 分块 → 向量 → 写库

```powershell
.\.venv\Scripts\python.exe backend\scripts\init_db.py
.\.venv\Scripts\python.exe backend\scripts\ingest_kb.py
```

检索自测：`.\.venv\Scripts\python.exe backend\scripts\search_kb.py "空调保修多久"`

## 创建虚拟环境（首次一次）

依赖装在项目内的 `.venv/`，不污染系统 Python；该目录已被 `.gitignore` 忽略，不会提交。

```powershell
cd D:\work\Code\aftersale-assistant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

`requirements.txt` 有增删后，重复执行最后一条 `pip install` 即可。

> 若 `Activate.ps1` 被执行策略拦截，可以不激活，直接用完整路径 `.\.venv\Scripts\python.exe` 运行命令。

## 启动后端

```powershell
cd D:\work\Code\aftersale-assistant
.\.venv\Scripts\Activate.ps1     # 提示符出现 (.venv) 表示已激活
cd backend
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

健康检查：`http://127.0.0.1:8000/api/health`；接口文档：`/docs`。

## 启动前端

```powershell
cd D:\work\Code\aftersale-assistant\frontend
npm install
npm run dev
```

浏览器打开 Vite 提示的地址（默认 `http://127.0.0.1:5173`）。`/api` 已代理到后端 `8000`。

## Docker 部署（演示站）

生产/演示用 Compose 只编排 `api` + `web` 两个容器；**数据库用你现有的 pgvector 容器**，通过 docker 网络直连（`aftersale-db:5432`），不走宿主机端口映射——所以 db 的 `127.0.0.1:5432` 绑定不变，本地开发的 SSH 隧道照旧可用。

前置：服务器已装 Docker，且已有 pgvector 容器（见 [数据库部署与 SSH 隧道手册](docs/guide/数据库部署与SSH隧道手册.md)）。

```bash
# 1. 拿代码
cd /opt && git clone https://github.com/HacahLT/aftersale-assistant.git
cd aftersale-assistant

# 2. 部署变量（DATABASE_URL 必须用容器名 aftersale-db，不是 127.0.0.1）
cp .env.deploy.example .env.deploy && vi .env.deploy
#    DEMO_PASSWORD=演示密码        ← 页面点功能时要求输入；留空等于关闭鉴权
#    DAILY_CHAT_QUOTA=50           ← 单 IP 每天对话次数
#    GLOBAL_DAILY_QUOTA=300        ← 全站每天对话次数

# 3. 一键部署（建网络 → 接入 db → 构建 → 启动 → 等健康）
bash scripts/deploy.sh
```

访问 `http://<服务器IP>/`。**首屏不拦**（访客能直接看到界面和架构说明），点「发送」/「查询工单」时才弹登录框要演示密码。

### 访问控制：不让人把我的额度烧完

三道闸，按从外到内的顺序：

| 层 | 手段 | 作用 |
|---|---|---|
| Nginx | `limit_req 30r/m`（按 IP） | 挡脚本刷接口，也挡扫描器 |
| API | 登录换 token，`/api/chat` 需 `Authorization` | 首屏可见，功能要密码 |
| API | 额度：单 IP **50 次/天**、全站 **300 次/天** | 直接卡住大模型调用次数 |

关键设计：**额度按客户端 IP 记，不按 token 记**。否则重新登录换一个新 token 就能重置额度，等于没有限制。日志里 `401` 只是没登录，`429` 才是真的把额度用完了。

额外建议：把模型账户余额也设上限——最根本的止损不依赖代码。

完整步骤、排障表与运维命令见 [部署与运维手册](docs/guide/部署与运维手册.md)。

### 部署后的容器

![容器状态：api / web 运行中，api 健康检查通过](assets/image-20261203115003378.png)

## 可观测性（第 6 周）

每条请求有唯一 `request_id`，贯穿全链路并写 JSON Lines 日志到 `logs/app.jsonl`：

```powershell
.\.venv\Scripts\python.exe backend\scripts\log_stats.py
```

输出示例：

```
=== 对话耗时 ===
平均 2.86s  P50 2.73s  P95 5.80s
=== 耗时构成 ===
LLM   40.34s  占 78.3%
工具  11.05s  占 21.5%
其他   0.10s  占  0.2%
```

**能回答**：这次为什么慢（慢在模型还是检索）、哪个工具被调最多、有没有失败。

容器内部看统计：`docker compose exec api python scripts/log_stats.py`

### 监控统计图：`log_stats`

![日志统计：请求量、对话耗时 P50/P95、耗时构成（LLM / 工具）、工具调用次数](assets/image-20261203115802913.png)

## 项目结构

```text
aftersale-assistant/
  backend/
    app/
      api/            # /api/chat、/api/auth、/api/knowledge、/api/tickets
      core/           # 配置、演示鉴权与额度（auth）、可观测性（request_id + JSON 日志）
      db/             # 连接池、schema.sql、tickets_repo
      models/         # Pydantic 模型
      services/       # agent、llm、chunking、embeddings、tokenize、retrieval、ingest、ticket_proposals
      tools/          # get_ticket、create_ticket、search_knowledge
    data/             # kb 语料、eval 手测集、tickets.json
    scripts/          # init_db / ingest_kb / search_kb / 评测 / 迁移 / log_stats / mcp / langgraph
    Dockerfile        # 运行时镜像（只装 requirements.txt）
    requirements.txt  # 运行时依赖
    requirements-dev.txt  # 脚本依赖（langgraph / mcp）
  frontend/
    Dockerfile        # 多阶段：node build → nginx
    nginx.conf        # 静态 + /api 反代 + 限流 + SSE 不缓冲
  docker-compose.yml  # api + web（db 独立，走 external 网络）
  scripts/deploy.sh   # 服务器一键部署
  assets/             # README 演示截图
  docs/               # plan/ design/ guide/ adr/
```

## 自检脚本

| 脚本 | 用途 |
|---|---|
| `scripts/init_db.py` | 建表 + `vector` 扩展 + HNSW/GIN 索引（幂等） |
| `scripts/ingest_kb.py` | 批量导入 `data/kb/*.md`（写向量 + jieba 分词后的 tsv） |
| `scripts/search_kb.py "查询"` | 命令行检索 Top-K，显示相关度/cos/关键词分与拒答判定 |
| `scripts/run_retrieval_eval.py` | 跑 30 题检索评测，输出命中率 + 三段式阈值校准（`--no-hybrid` 做 A/B） |
| `scripts/run_e2e_eval.py` | 跑 42 题端到端评测（调 `/api/chat`，判工具 + 答案 + 耗时） |
| `scripts/migrate_tickets.py` | 把 `data/tickets.json` 迁移到 PostgreSQL（幂等，对齐单号序列） |
| `scripts/agent_langgraph_demo.py "问题"` | LangGraph 对照版 Agent（命令行，不接 SSE） |
| `scripts/mcp_server.py` / `mcp_client_demo.py` | 3 个工具的 MCP Server 与客户端验证 |
| `scripts/log_stats.py` | 从 `logs/app.jsonl` 汇总请求数、耗时构成、工具调用、token |
| `scripts/deploy.sh` | 服务器一键部署（建网络 + 接入 db + 构建 + 启动） |
| `scripts/test_embedding.py` | 验证 embedding Key 与维度（1024） |
| `scripts/verify_week1.py` | 第 1 周离线验收（mock LLM + mock 仓储层跑工具链） |

## 架构

```mermaid
flowchart LR
    U["用户 / 访客"] --> W["web<br/>Nginx：限流 · SSE 不缓冲"]
    W --> A["api<br/>FastAPI：登录鉴权 · 每日额度 · 手写 Agent 循环 · SSE · 可观测"]
    A <--> M["DeepSeek deepseek-flash"]
    A <--> E["硅基流动 bge-m3（1024 维）"]
    A <--> D[("PostgreSQL + pgvector<br/>chunks 41 · tickets 表")]
    A -. "建单只生成提案，不落库" .-> P["待确认卡片（内存 TTL 10 分钟）"]
    P -. "用户点确认 → /api/tickets/confirm" .-> D
```

**一句话说明**：一条链路三次调用——模型决定调不调工具 → 工具查库（检索/查单/提案）→ 模型依据结果生成回答；写操作（建单）被「提案 + 人工确认」拦在落库之前。

### 关键取舍

| 设计 | 原因 |
|---|---|
| 工单和向量放同一个 PostgreSQL | 同事务、同 SQL 做混合检索，少一套组件的部署/备份/一致性维护 |
| Agent 循环手写，不用框架 | 能讲清每一步：tool_calls 分片拼接、结果回填、轮次上限 |
| 建单两阶段确认 | AI 只「提议」，人保留「确认权」；提案取出即删，物理上不可能重复建单 |
| 拒答用 cos + 首名领先度 | 该答/应拒题在 cos 上间隙为负，单靠固定阈值分不开 |
| 自建 request_id + JSON 日志 | 单人项目上 Langfuse 是多余运维；日志格式标准，将来可平滑接入 |
| 演示额度按客户端 IP 记，不按 token | 按 token 记的话，重新登录换个新 token 额度就重置了，限制形同虚设 |


## 进阶：LangGraph 对照版与 MCP Server

这两项不参与前端对话，是第 4 周的「对照实现」与「工具复用」演示。

### 一、LangGraph 对照版

用手写 Function Calling 和 LangGraph 两种方式实现同一个 Agent，用于对比「工具封装 / 循环控制 / 状态管理」三处差异（对比结论见 [AI 应用设计要点](docs/design/AI应用设计要点.md)）。

```powershell
cd D:\work\Code\aftersale-assistant
.\.venv\Scripts\python.exe backend\scripts\agent_langgraph_demo.py "查一下工单 T-1001"
.\.venv\Scripts\python.exe backend\scripts\agent_langgraph_demo.py "空调保修多久"
.\.venv\Scripts\python.exe backend\scripts\agent_langgraph_demo.py "空调不制冷，帮我报修，电话 13800001111"
```

输出是「工具调用 → 工具结果 → 最终回答」，不接 SSE。三个场景的行为与手写版一致。

> 依赖 `langgraph` / `langchain-core` / `langchain-openai`，已包含在 `backend/requirements.txt`。仅此脚本使用，主链路不依赖。

### 二、MCP Server

把 3 个工具（`get_ticket` / `search_knowledge` / `create_ticket`）按 MCP 协议暴露，任何 MCP 客户端都能发现并调用；工具函数复用已有实现，不复制业务逻辑。

**方式 1：项目自带的最小客户端（最简单）**

```powershell
.\.venv\Scripts\python.exe backend\scripts\mcp_client_demo.py
```

预期：列出 3 个工具 → 调用 `get_ticket(T-1001)` → 调用 `search_knowledge`，输出 JSON 结果。

**方式 2：官方 MCP Inspector（可视化，需 node）**

```powershell
npx -y @modelcontextprotocol/inspector .\.venv\Scripts\python.exe backend\scripts\mcp_server.py
```

浏览器打开后能看到工具列表，直接填参数调用。

**方式 3：Claude Desktop（可选）**

编辑 `%APPDATA%\Claude\claude_desktop_config.json`（路径按你的实际环境替换）：

```json
{
  "mcpServers": {
    "aftersale-assistant": {
      "command": "D:\\work\\Code\\aftersale-assistant\\.venv\\Scripts\\python.exe",
      "args": ["D:\\work\\Code\\aftersale-assistant\\backend\\scripts\\mcp_server.py"]
    }
  }
}
```

重启 Claude Desktop 后，即可在对话中调用这三个工具。

> **两个前提**：
> 1. `get_ticket` / `search_knowledge` 依赖数据库，运行前需开 SSH 隧道（`ssh -N pg-aftersale`）；
> 2. `mcp` 依赖锁定在 **1.x**（2.0 起 `FastMCP` 改名 `MCPServer`、模块路径变更，API 不兼容），`requirements.txt` 已写 `mcp>=1.0.0,<2`。

## 文档

| 想了解 | 看哪份 |
|---|---|
| 整体流程与每个功能的实现 | [项目流程与功能说明](docs/guide/项目流程与功能说明.md) |
| 怎么部署、怎么排障 | [部署与运维手册](docs/guide/部署与运维手册.md) |
| 数据库与本地 SSH 隧道 | [数据库部署与 SSH 隧道手册](docs/guide/数据库部署与SSH隧道手册.md) |
| 为什么这么选型 | [ADR-001 存储选型](docs/adr/ADR-001-存储选型.md) · [ADR-002 公网访问控制](docs/adr/ADR-002-公网访问控制选型.md) |
| 设计取舍与常见追问 | [AI 应用设计要点](docs/design/AI应用设计要点.md) |
| 分周计划与过程记录 | [学习与作品计划](docs/plan/学习与作品计划.md) |
