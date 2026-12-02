-- Spike 4：pgvector 混合检索（RAG）—— 参考 SQL
-- 需要：PostgreSQL 16 + pgvector 扩展（对应设计 §6.4 / §11）
-- 验证点：历史数据（客户/报告/文案）能否做"关键词 + 语义向量"混合检索

CREATE EXTENSION IF NOT EXISTS vector;

-- 1) 语义检索目标表（示例：给调研/文案 Agent 做 RAG 引用）
CREATE TABLE embedding_doc (
    id          uuid PRIMARY KEY,
    tenant_id   uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000000',
    entity_type text NOT NULL,          -- customer_card | research_report | copywriting
    entity_id   uuid NOT NULL,
    content     text NOT NULL,          -- 用于全文检索的原文
    embedding   vector(1536) NOT NULL   -- 向量维度按 embedding 模型定
);

-- 2) 索引：向量用 HNSW，全文用 GIN(tsvector)
CREATE INDEX ON embedding_doc USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON embedding_doc USING gin (to_tsvector('simple', content));

-- 3) 混合检索：向量相似度 + 全文相关度 加权
--    $1 = 查询向量, $2 = 关键词, $3 = 实体类型过滤
SELECT id, entity_id, content,
       (0.7 * (1 - (embedding <=> $1::vector))            -- 余弦相似度
      + 0.3 * ts_rank(to_tsvector('simple', content), plainto_tsquery('simple', $2)))
       AS score
FROM embedding_doc
WHERE entity_type = $3
ORDER BY score DESC
LIMIT 10;
