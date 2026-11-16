# 第 2 周计划：知识库入库 + 带引用的问答（RAG 主链路）

> 状态：已定稿（口径待开工前再确认一次即可）  
> 日期：2026-11-16  
> 关联：[学习与作品计划](学习与作品计划.md) 第 2 周；存储选型见 [ADR-001-存储选型](../adr/ADR-001-存储选型.md)

---

## 一、主题与已定口径

**主题：知识库入库 + 带引用的问答。**

| 决策点 | 口径（不再重开讨论） |
|--------|----------------------|
| 存储 | 云服务器 Docker 跑 `pgvector/pgvector:pg16`，公网直连 |
| Embedding | 硅基流动 `BAAI/bge-m3`，1024 维 |
| 工单数据 | 本周不迁，仍读 `tickets.json`，第 4 周建单时再迁 PG |

---

## 二、总览

| 顺序 | 任务 | 验收 |
|------|------|------|
| 1 | 准备 10～20 篇 FAQ/手册 Markdown（保修、登录、退换货、安装、故障码等） | 有可喂的语料 |
| 2 | 上 PostgreSQL + pgvector（云服务器 Docker 起库） | 能连库、`vector` 扩展可用 |
| 3 | 上传 → 解析 → chunk → embedding → 写入向量库 | 文档可入库，`chunks` 有向量 |
| 4 | `search_knowledge(query)` Top-K 检索 | 能搜到相关片段 + 分数 |
| 5 | 问答 Prompt：只依据检索内容答，返回 citation | 「保修政策」答对且指出段落 |
| 6 | Vue：上传页 + 答案下展示引用来源 | 演示完整 |

**第 2 周结束的里程碑**：简历可以写「RAG + 引用」并投第一批练手岗。

**第 3 周再做**：混合检索（向量 + 关键词）、rerank、相似度阈值拒答。

---

## 三、每个任务具体要做什么

### 任务 1｜语料
- 写 10～20 篇 Markdown，放 `backend/data/kb/`
- 主题：保修政策、退换货规则、安装说明、常见故障码、账号登录、发票、配件、维修时效、收费标准、投诉渠道等
- 每篇含能被提问命中的事实句（如「整机保修 2 年」）

### 任务 2｜数据库
- 云服务器：装 Docker → 起 pgvector 容器 → 建库 + `CREATE EXTENSION vector`
- 本地：`.env` 加 `DATABASE_URL`；后端加连接池
- 产出：`backend/app/db/`（连接池 + `schema.sql`）+ 建表脚本
- 建表：`documents`、`chunks`（`embedding vector(1024)` + HNSW 余弦索引）

### 任务 3｜入库链路
- 新增 `chunking`（按标题/段落切，约 400 字，overlap 60）
- 新增 `embeddings`（批量调 bge-m3，带重试）
- 新增 `ingest`（解析 md/txt → 切块 → 向量 → 事务写入）
- 产出：`POST /api/knowledge/upload` + `scripts/ingest_kb.py`

### 任务 4｜检索
- 新增 `retrieval.search(query, top_k=5)`：query 向量化 → `ORDER BY embedding <=> $1` 取 Top-K，join 出文档标题
- 包装成工具 `search_knowledge`，与 `get_ticket` 一起注册进 Agent 工具列表

### 任务 5｜问答 Prompt + citation
- 改 system prompt：知识类先检索、只依据检索片段作答、片段标注 `[1][2]`
- 检索结果额外通过 SSE 事件 `citation` 推给前端（片段 + 标题 + 相似度）

### 任务 6｜前端
- `App.vue`：答案下的引用卡片（标题 + 片段 + 分数，正文 `[n]` 高亮）
- 上传入口（可后置，脚本导入先跑通验收）

---

## 四、开工前置（先做这 3 件）

- [ ] `.venv` 装依赖：`.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt`
- [ ] 提交当前未提交的文档改动（ADR-001、学习与作品计划.md 的修订）
- [ ] 办硅基流动 Key（bge-m3），写入 `.env`

---

## 五、不在本周做

- 混合检索（tsvector / 分词）、rerank、相似度阈值拒答 → 第 3 周
- 创建工单、人工确认弹窗 → 第 4 周
- 评测黄金集、指标表 → 第 5 周

---

## 修订记录

| 日期 | 说明 |
|------|------|
| 2026-11-16 | 初版：第 2 周 RAG 主链路计划概览，定死存储/embedding/工单口径 |
