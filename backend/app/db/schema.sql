-- 售后助手知识库表结构（第 2 周 RAG 主链路）
-- 执行方式：python scripts/init_db.py（幂等，可重复执行）

CREATE EXTENSION IF NOT EXISTS vector;

-- 文档表：一篇 Markdown/PDF 一行
CREATE TABLE IF NOT EXISTS documents (
    id         BIGSERIAL PRIMARY KEY,
    title      TEXT NOT NULL,
    source     TEXT,                 -- 文件名 / URL
    doc_type   TEXT,                 -- 保修/退换/安装/…（第 3 周元数据过滤用）
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 同 source 唯一，支持幂等重导（ON CONFLICT (source)）
CREATE UNIQUE INDEX IF NOT EXISTS documents_source_idx ON documents(source);

-- 分块表：文档切分后的片段 + 向量
CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    seq         INT NOT NULL,        -- 文档内分块序号，从 1 开始
    content     TEXT NOT NULL,
    embedding   vector(1024),        -- 维度与 bge-m3 一致；换模型需重建
    UNIQUE (document_id, seq)
);

-- HNSW 余弦索引：加速 Top-K 向量检索
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

-- 按文档查分块（删除/重建文档时用）
CREATE INDEX IF NOT EXISTS chunks_doc_id_idx ON chunks (document_id);
