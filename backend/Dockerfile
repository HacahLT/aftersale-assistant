FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LOG_DIR=/app/logs

WORKDIR /app

# 只装运行时依赖；LangGraph / MCP 等脚本依赖在 requirements-dev.txt，不进生产镜像
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY data ./data
COPY scripts ./scripts

# 非 root 运行；logs 目录必须显式创建（observability 默认写在项目根/logs）
RUN useradd -m appuser \
    && mkdir -p /app/logs \
    && chown -R appuser /app
USER appuser

EXPOSE 8000

# 单 worker：建单提案存在进程内存里（services/ticket_proposals.py），
# 多 worker 会导致「确认」请求落到另一个进程、找不到提案。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
