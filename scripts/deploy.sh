#!/usr/bin/env bash
# 一键部署（在云服务器上执行）
#
#   bash scripts/deploy.sh
#
# 做四件事：
#   1. 检查 .env.deploy（含 DEMO_PASSWORD、每日额度）
#   2. 创建 docker 网络并接入现有数据库容器（热操作，不重启 db）
#   3. 构建并启动 api + web
#   4. 等待 api 健康并打印访问地址
set -euo pipefail

cd "$(dirname "$0")/.."

echo "==> [1/4] 检查前置条件"
if [ ! -f .env.deploy ]; then
  echo "  缺少 .env.deploy，请先复制模板并填写："
  echo "    cp .env.deploy.example .env.deploy && vi .env.deploy"
  exit 1
fi
# DEMO_PASSWORD 为空等于关闭鉴权，公网上不允许
DEMO_PASSWORD=$(grep -E '^DEMO_PASSWORD=' .env.deploy | tail -n1 | cut -d= -f2- | tr -d '\r')
if [ -z "${DEMO_PASSWORD}" ]; then
  echo "  .env.deploy 里 DEMO_PASSWORD 为空 —— 这会让任何人都能直接调用大模型。"
  echo "  请设置一个演示密码："
  echo "    echo 'DEMO_PASSWORD=$(openssl rand -base64 9)' >> .env.deploy"
  echo "  （密码发给面试官即可，页面点功能时会要求输入）"
  exit 1
fi
echo "  DEMO_PASSWORD 已设置（长度 ${#DEMO_PASSWORD}）"

echo "==> [2/4] 准备 docker 网络"
if ! docker network inspect aftersale-net >/dev/null 2>&1; then
  docker network create aftersale-net
  echo "  已创建网络 aftersale-net"
fi
if docker network inspect aftersale-net -f '{{range .Containers}}{{.Name}} {{end}}' | grep -q 'aftersale-db'; then
  echo "  aftersale-db 已在网络中"
else
  docker network connect aftersale-net aftersale-db
  echo "  已把 aftersale-db 接入网络（未重启容器）"
fi

echo "==> [3/4] 构建并启动"
docker compose build
docker compose up -d

echo "==> [4/4] 等待 api 健康"
for _ in $(seq 1 30); do
  if docker compose ps api 2>/dev/null | grep -q 'healthy'; then
    break
  fi
  sleep 2
done
docker compose ps

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo ""
echo "部署完成： http://${IP}/"
echo "  页面可直接打开（不拦首屏），点击功能时才要求输入演示密码 = .env.deploy 的 DEMO_PASSWORD"
echo "  限流：nginx 30 次/分钟/IP；大模型额度：单 IP 每日 50 次、全局每日 300 次"
echo ""
echo "查看日志： docker compose logs -f api"
echo "看统计：   docker compose exec api python scripts/log_stats.py"
echo "看额度：   docker compose exec api cat logs/quota.json"
