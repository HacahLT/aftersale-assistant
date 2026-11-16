# 售后智能助手（aftersale-assistant）

企业售后场景作品：知识库问答（RAG）+ 查/建工单 Agent。当前完成 **第 1 周**：DeepSeek 流式对话 + `get_ticket` 工具调用 + Vue 对话页。

## 第 1 周验收

发送：「查一下工单 T-1001」

期望：模型调用 `get_ticket` → 返回 mock 状态（处理中 / 张师傅等）→ 页面流式展示回复，并可看到工具调用步骤。

## 准备 DeepSeek Key

1. 打开 [DeepSeek 开放平台](https://platform.deepseek.com/) 创建 API Key  
2. 复制根目录 `.env.example` 为 `.env`  
3. 填入 `DEEPSEEK_API_KEY`

```powershell
cd D:\work\Code\aftersale-assistant
copy .env.example .env
# 编辑 .env，写入真实 Key
```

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

健康检查：`http://127.0.0.1:8000/api/health`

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
  backend/app/{api,core,models,services,tools}
  backend/data/tickets.json   # mock 工单，含 T-1001
  frontend/                   # Vue3 + Vite
  docs/plan/学习与作品计划.md
```

## 后续

第 1 周验收通过后进入第 2 周：RAG（上传文档 + 引用问答）。详见 `docs/plan/学习与作品计划.md`。
