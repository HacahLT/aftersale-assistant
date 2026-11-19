# 售后智能助手（aftersale-assistant）

企业售后场景作品：知识库问答（RAG，带引用）+ 查/建工单 Agent。

**当前进度：第 2 周完成** —— RAG 知识库问答（分块/向量化/带引用）+ 工单查询，SSE 流式 + 工具过程可视化。

## 能做什么（演示）

| 演示 | 输入 | 效果 |
|---|---|---|
| 知识库问答 | 「空调保修多久」 | 调 `search_knowledge` 检索 → 流式回答 + `[1][2]` 引用 → 下方「引用来源」卡片（标题/段落/相似度） |
| 查工单 | 「查一下工单 T-1001」 | 调 `get_ticket` → 返回 mock 状态（处理中 / 张师傅等） |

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

## 项目结构

```text
aftersale-assistant/
  backend/
    app/
      api/            # /api/chat、/api/knowledge（上传/列表）
      core/           # 配置（读 .env）
      db/             # asyncpg 连接池 + schema.sql
      models/         # Pydantic 模型
      services/       # agent、llm、chunking、embeddings、retrieval、ingest
      tools/          # get_ticket、search_knowledge
    data/
      kb/             # 20 篇 FAQ/手册语料（保修/退换/安装/故障…）
      tickets.json    # mock 工单（T-1001~T-1005）
    scripts/          # init_db / ingest_kb / search_kb / verify_week1 等
  frontend/           # Vue3 + Vite 对话页（Markdown 渲染 + 引用卡片）
  docs/               # plan/ design/ guide/ adr/
```

## 自检脚本

| 脚本 | 用途 |
|---|---|
| `scripts/init_db.py` | 建表 + `vector` 扩展 + HNSW 索引（幂等） |
| `scripts/ingest_kb.py` | 批量导入 `data/kb/*.md` 到知识库 |
| `scripts/search_kb.py "查询"` | 命令行检索 Top-K，验证召回 |
| `scripts/test_embedding.py` | 验证 embedding Key 与维度（1024） |
| `scripts/verify_week1.py` | 第 1 周离线验收（mock LLM 跑工具链） |

## 后续

第 2 周完成，按计划进入「边做边投」：简历写入 RAG + 引用，投第一批练手岗；第 3 周做混合检索（向量 + 关键词）、相似度阈值拒答。详见 [学习与作品计划](docs/plan/学习与作品计划.md)。
