import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.chat import router as chat_router
from app.api.knowledge import router as knowledge_router
from app.api.tickets import router as tickets_router
from app.core.config import get_settings
from app.core.observability import log_event, new_request_id, set_request_id
from app.db.pool import close_pool

settings = get_settings()


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """给每个 /api 请求分配 request_id，写请求级日志并回传响应头。

    注意：中间件计时覆盖「到响应头返回」为止；流式内容的总时长在 agent 内记录
    （`chat.end` 事件），两者分别对应「首字节延迟」与「完整对话时长」。
    """

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api"):
            return await call_next(request)

        request_id = new_request_id()
        set_request_id(request_id)
        client = request.client.host if request.client else "-"
        log_event(
            "request.start",
            path=request.url.path,
            method=request.method,
            client=client,
        )

        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - 记录后继续抛出
            log_event(
                "request.error",
                path=request.url.path,
                error=str(exc)[:200],
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            raise

        elapsed_ms = int((time.monotonic() - started) * 1000)
        log_event(
            "request.header",
            path=request.url.path,
            status=response.status_code,
            header_ms=elapsed_ms,
        )
        response.headers["X-Request-ID"] = request_id
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_pool()


app = FastAPI(title="Aftersale Assistant", version="0.1.0", lifespan=lifespan)

# 先加的可观测中间件在内层：CORS 预检请求不会进日志
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)
app.include_router(knowledge_router)
app.include_router(tickets_router)
