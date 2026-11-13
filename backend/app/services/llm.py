from openai import AsyncOpenAI

from app.core.config import Settings, get_settings


def create_llm_client(settings: Settings | None = None) -> AsyncOpenAI:
    cfg = settings or get_settings()
    if not cfg.deepseek_api_key:
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY。请在项目根目录或 backend/.env 中设置。"
        )
    return AsyncOpenAI(
        api_key=cfg.deepseek_api_key,
        base_url=cfg.deepseek_base_url,
    )
