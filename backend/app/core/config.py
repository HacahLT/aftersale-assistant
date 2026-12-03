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
    max_tool_rounds: int = 4  # 带 tools 问模型的最大轮次（建单场景可能需查重+建单两步）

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
    hybrid_kw_bonus: float = 0.05  # 关键词命中的加分上限：最终分 = cos + bonus*kw_norm
    # 注：0.15 → 0.05。A/B 实测发现 0.15 会让「客服」这类泛词命中的低 cos 块反超语义更相关的块
    enable_hybrid: bool = True     # 混合检索总开关：关闭则只走向量路（对比实验用）

    # 拒答判定（第 3 周）。全部基于 cos，不含关键词加成：
    # - 关键词加分会把「字面命中但语义无关」的片段抬高，用它判拒答会误放行
    # - 判据用 max(cos) 而非 Top-1 的 cos，因为排序按 score，关键词加成可能让低 cos 的排第一
    reject_cos: float = 0.45       # max_cos 低于此值 → 直接拒答
    accept_cos: float = 0.68       # max_cos 高于此值 → 直接放行（不看 lead）
    min_lead: float = 0.05         # 灰色区间：首名领先第二名不足此值 → 拒答（无真正相关片段）
    keep_ratio: float = 0.70       # 片段保留比例：cos >= max_cos * keep_ratio 的才喂给模型
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # 演示访问控制（第 6 周）
    # demo_password 为空时不启用认证（本地开发）；部署时必须设置
    demo_password: str = ""
    daily_chat_quota: int = 50   # 每个访问者（按 IP）每天可发起的对话数
    global_daily_quota: int = 300  # 全站每天对话总数上限（额度兜底）


@lru_cache
def get_settings() -> Settings:
    return Settings()
