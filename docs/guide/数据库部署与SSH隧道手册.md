# 数据库部署与 SSH 隧道手册（方案 A）

> 用途：云服务器部署 PostgreSQL + pgvector，并通过 SSH 隧道让本地开发机安全连接。本文档供后续部署、排障与审计追溯。
> 状态：已定稿（方案 A，替代此前的公网直连）
> 日期：2026-11-17
> 关联：[ADR-001-存储选型](../adr/ADR-001-存储选型.md) 第六节；[第 2 周 RAG 计划](../plan/第2周-RAG计划.md) 任务 2

---

## 1. 目标与拓扑

```
本地开发机 (Windows)
   │  连 127.0.0.1:5432
   ▼
本机 ssh 客户端（监听 5432，充当代理）
   │  SSH 加密隧道（走 22 端口）
   ▼
云服务器 sshd
   │  在服务器本地发起新连接
   ▼
云服务器 127.0.0.1:5432 = Postgres 容器（pgvector）

公网仅暴露 SSH(22)，Postgres(5432) 只绑服务器回环地址，公网不可直连。
```

**方案 A 原理**：SSH 本地端口转发（`-L`）。`ssh -N -L 5432:127.0.0.1:5432` 中，中间的 `127.0.0.1` 是**从云服务器视角**解析的地址（服务器自己的回环），不是本机地址。

---

## 2. 前置条件

| 项 | 要求 |
|----|------|
| 云服务器 | Linux（Ubuntu 22.04/24.04 或 CentOS/Rocky），1 核 2G 起 |
| 本地 | Windows 自带 OpenSSH（`ssh` / `ssh-keygen` 可用） |
| 认证 | 推荐 SSH 密钥登录（隧道需常驻，免交互） |
| 密码 | 16 位以上字母+数字，避免 `@ : / #` 等需 URL 转义的符号 |

---

## 3. 操作步骤

### 3.1 云服务器：安装 Docker

Ubuntu / Debian：

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker
docker --version && docker compose version
```

CentOS / Rocky：

```bash
sudo dnf install -y dnf-plugins-core
# 按官方文档添加 docker-ce 源后：
sudo dnf install -y docker-ce docker-compose-plugin
sudo systemctl enable --now docker
```

> 拉镜像慢时，配置 `/etc/docker/daemon.json` 的 `registry-mirrors` 后 `sudo systemctl restart docker`。

### 3.2 云服务器：起 pgvector（只绑回环）

```bash
sudo mkdir -p /opt/aftersale-db && cd /opt/aftersale-db
sudo tee docker-compose.yml >/dev/null <<'YAML'
services:
  db:
    image: pgvector/pgvector:pg16
    container_name: aftersale-db
    restart: unless-stopped
    environment:
      POSTGRES_USER: aftersale
      POSTGRES_PASSWORD: <强密码>
      POSTGRES_DB: aftersale
    ports:
      - "127.0.0.1:5432:5432"      # 关键：只绑回环，公网扫不到
    volumes:
      - pgdata:/var/lib/postgresql/data
    command: >
      postgres -c shared_buffers=256MB -c work_mem=8MB -c max_connections=50
volumes:
  pgdata:
YAML
sudo docker compose up -d
```

建扩展并验证：

```bash
sudo docker exec -it aftersale-db psql -U aftersale -d aftersale \
  -c "CREATE EXTENSION IF NOT EXISTS vector;" \
  -c "SELECT extname, extversion FROM pg_extension WHERE extname='vector';"
```

验证端口只绑回环（应看到挂在 `127.0.0.1` 而非 `0.0.0.0`）：

```bash
sudo ss -lntp | grep 5432
```

### 3.3 本地：打通 SSH 隧道

确认能登录（首次交互输密码）：

```powershell
ssh root@<云服务器IP>
```

生成密钥并复制公钥到服务器：

```powershell
ssh-keygen -t ed25519                     # 一路回车
type $env:USERPROFILE\.ssh\id_ed25519.pub   # 复制输出
```

服务器上（或手工粘贴）：

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
echo "<粘贴的公钥>" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

写本地 SSH 配置（`C:\Users\<用户>\.ssh\config`，无则新建）：

```sshconfig
Host pg-aftersale
    HostName <云服务器IP>
    User root
    LocalForward 5432 127.0.0.1:5432
    ServerAliveInterval 30
```

起隧道（该窗口保持开启）：

```powershell
ssh -N pg-aftersale
```

验证本机 5432 已通：

```powershell
Test-NetConnection 127.0.0.1 -Port 5432
# 期望 TcpTestSucceeded : True
```

### 3.4 本地：验证连库

```powershell
cd D:\work\Code\aftersale-assistant
.\.venv\Scripts\python.exe -m pip install asyncpg
.\.venv\Scripts\python.exe -c "import asyncio, asyncpg; print(asyncio.run(asyncpg.connect('postgresql://aftersale:<密码>@127.0.0.1:5432/aftersale')).get_server_version())"
```

打印出版本号（如 `16.x`）即链路全通。

### 3.5 本地：配置 .env

在项目根目录 `.env` 增加：

```dotenv
DATABASE_URL=postgresql://aftersale:<密码>@127.0.0.1:5432/aftersale
```

> 后端用 asyncpg 直连，连接串为 `postgresql://`；ADR-001 中的 `postgresql+asyncpg://` 是 SQLAlchemy 写法，二者指向同一库，勿混用。

---

## 4. 验收清单

- [ ] 服务器 `docker compose up -d` 无报错
- [ ] `vector` 扩展 `SELECT extversion` 有值
- [ ] 服务器 `ss -lntp | grep 5432` 只见 `127.0.0.1:5432`
- [ ] 本机 `Test-NetConnection 127.0.0.1 -Port 5432` 为 True
- [ ] asyncpg 连接能打印服务器版本号
- [ ] `.env` 中 `DATABASE_URL` 已配置且未提交到 git

---

## 5. 安全与审计要点

- 公网仅暴露 SSH(22)；Postgres(5432) 只绑服务器回环地址，不做 `0.0.0.0` 暴露。
- SSH 使用密钥认证；服务器密码不要写进仓库，`.env` 已被 `.gitignore` 忽略。
- 隧道断开即无法连库，属预期行为；恢复方式：重新 `ssh -N pg-aftersale`。
- 备份命令（开发期手动即可）：

```bash
sudo docker exec -t aftersale-db pg_dump -U aftersale aftersale > backup-$(date +%F).sql
```

---

## 6. 故障排查

| 现象 | 排查方向 |
|------|----------|
| `Test-NetConnection 5432` 不通 | 隧道是否挂着；`ssh -N pg-aftersale` 是否报错 |
| 本机 5432 被占用 | `netstat -ano | findstr :5432` 查占用进程 |
| ssh 提示 Host key / 权限 | 服务器 `~/.ssh` 与 `authorized_keys` 权限（700 / 600） |
| 隧道空闲即断 | `ServerAliveInterval 30` 是否已配；或改用 `autossh` |
| pip 装依赖卡住 | 确认 `.venv/pip.ini` 已指向阿里云镜像 |

---

## 7. 操作/变更记录（审计用）

> 每次对数据库、隧道、服务器环境做变更时，追加一行并注明结果，供后续追溯。

| 日期 | 操作人 | 操作内容 | 结果 / 备注 |
|------|--------|----------|-------------|
| 2026-11-17 | - | 建立本文档，方案 A 定稿 | 待执行 |
|      |        |          |             |

---

## 修订记录

| 日期 | 说明 |
|------|------|
| 2026-11-17 | 初版：方案 A 部署与 SSH 隧道完整步骤、验收清单、审计记录 |
