#!/usr/bin/env bash
# 一键部署（在云服务器上执行）
#
#   bash scripts/deploy.sh
#
# 做四件事：
#   1. 检查 .env.deploy 与 Basic Auth 密码文件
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
if [ ! -f deploy/.htpasswd ]; then
  echo "  缺少 deploy/.htpasswd（访问密码文件），生成："
  echo "    sudo apt install -y apache2-utils"
  echo "    htpasswd -c deploy/.htpasswd demo"
  echo "  （会提示输入密码，演示用记下来发给面试官）"
  exit 1
fi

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
echo "访问需要 Basic Auth，账号密码见 deploy/.htpasswd（用户名 demo）"
echo ""
echo "查看日志： docker compose logs -f api"
echo "看统计：   docker compose exec api python scripts/log_stats.py"
