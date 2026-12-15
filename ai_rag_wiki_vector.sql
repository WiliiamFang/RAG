-- =============================================================
-- Wiki 知识库：PostgreSQL / PGVector 侧结构
-- 与 MySQL 侧 ai_rag_wiki.sql 配套：
--   wiki_section.id（MySQL int） ←→ wiki_section_vector.section_id（本表 bigint）
-- 用法：
--   1) CREATE DATABASE ai_rag_vector;（若已存在可跳过）
--   2) 连接到 ai_rag_vector
--   3) 执行本脚本
-- 说明：
--   向量维度 1024，必须与 ai_model_config 中启用的向量模型输出维度一致
--   换向量模型需要重建本表并全量重新向量化
-- =============================================================

CREATE EXTENSION IF NOT EXISTS vector;

DROP TABLE IF EXISTS public.wiki_section_vector;

CREATE TABLE public.wiki_section_vector (
    id bigserial NOT NULL,
    section_id integer NOT NULL,
    page_id integer NOT NULL,
    space_id integer NOT NULL,
    kb_id integer NOT NULL,
    heading character varying(255),
    content text,
    embedding public.vector(1024),
    model character varying(100),
    create_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    CONSTRAINT uk_wiki_section_vector_section UNIQUE (section_id)
);

COMMENT ON TABLE public.wiki_section_vector IS 'wiki 小节向量表，section_id 对应 MySQL wiki_section.id';
COMMENT ON COLUMN public.wiki_section_vector.content IS '小节正文，用于向量化与命中后直接回填';
COMMENT ON COLUMN public.wiki_section_vector.embedding IS '1024 维向量，与 knowledge_chunk_vector 使用同一模型';

CREATE INDEX idx_wiki_section_vector_space ON public.wiki_section_vector USING btree (space_id, kb_id);
CREATE INDEX idx_wiki_section_vector_page ON public.wiki_section_vector USING btree (page_id);
CREATE INDEX idx_wiki_section_vector_embedding ON public.wiki_section_vector
    USING ivfflat (embedding public.vector_cosine_ops) WITH (lists = '100');
