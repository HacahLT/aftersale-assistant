from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    tickets_path: Path = BACKEND_DIR / "data" / "tickets.json"
    max_tool_rounds: int = 3

    # 数据库（PostgreSQL + pgvector）
    database_url: str = ""  # 例：postgresql://aftersale:密码@服务器IP:5432/aftersale

    # RAG / 知识库
    embedding_api_key: str = ""  # 硅基流动 Key（DeepSeek 无 embedding 接口）
    embedding_base_url: str = "https://api.siliconflow.cn/v1"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024  # 与 schema.sql 的 vector(N) 保持一致，换模型需重建索引
    chunk_size: int = 400      # 分块目标字数
    chunk_overlap: int = 60    # 相邻块重叠字数
    top_k: int = 5             # 检索返回的片段数
    recall_k: int = 20         # 混合检索每路召回数量（召回后再融合）
    hybrid_kw_bonus: float = 0.15  # 关键词命中的加分上限：最终分 = cos + bonus*kw_norm
    relevance_threshold: float = 0.45  # 低于该相似度视为知识库未覆盖（第 3 周拒答用）
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
