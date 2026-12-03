import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.knowledge import router as knowledge_router
from app.api.tickets import router as tickets_router
from app.core import auth
from app.core.config import get_settings
from app.core.observability import log_event, new_request_id, set_request_id
from app.db.pool import close_pool

settings = get_settings()

# 无需登录即可访问的接口
PUBLIC_PATHS = {"/api/health", "/api/auth/login"}

# 消耗每日额度（会真正调用模型的接口）
QUOTA_PATHS = {"/api/chat"}


class AuthMiddleware(BaseHTTPMiddleware):
    """演示访问控制：token 校验 + 每日额度。

    未配置 `DEMO_PASSWORD` 时整体放行（本地开发无感）。
    IP 维度的限流由外层 Nginx 的 `limit_req` 负责，这里不重复实现。
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api"):
            return await call_next(request)

        if not auth.auth_enabled():
            return await call_next(request)

        if path in PUBLIC_PATHS:
            return await call_next(request)

        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if not auth.verify(token):
            return JSONResponse(
                status_code=401,
                content={"detail": "未登录或登录已过期，请重新输入演示密码"},
            )

        if path in QUOTA_PATHS:
            # 配额按访问者 IP 计（换 token 无法绕过）
            allowed, reason = auth.consume(auth.client_key(request))
            if not allowed:
                log_event("quota.rejected", path=path, reason=reason)
                return JSONResponse(status_code=429, content={"detail": reason})

        request.state.demo_token = token
        return await call_next(request)


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """给每个 /api 请求分配 request_id，写请求级日志并回传响应头。"""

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

# add_middleware 是 LIFO：先加的在最内层。期望顺序（外→内）：
# CORS → Observability → Auth → 路由
app.add_middleware(AuthMiddleware)
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(knowledge_router)
app.include_router(tickets_router)
