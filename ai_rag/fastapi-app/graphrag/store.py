"""v2 元素向量表（PostgreSQL + pgvector）。

与 v1 的 knowledge_chunk_vector 完全分开：多模态 embedding 和文本 embedding
不在同一个向量空间，混在一张表里查出来的相似度没有意义。

表结构由 ensure_schema() 负责建，维度取自环境变量 MULTIMODAL_VECTOR_DIM，
默认 1024，必须与 ai_model_config 里启用的多模态模型配置的 dimension 一致。
"""

import os

import psycopg
from pgvector.psycopg import Vector, register_vector_async

from common.exception_handler import CustomException
from settings import PGVECTOR


def vector_dimension() -> int:
    """多模态向量的维度，允许用环境变量覆盖，默认与百炼多模态模型一致。"""
    return int(os.getenv("MULTIMODAL_VECTOR_DIM", "1024"))


def _dsn() -> str:
    return (
        f"host={PGVECTOR['host']} port={PGVECTOR['port']} dbname={PGVECTOR['database']} "
        f"user={PGVECTOR['user']} password={PGVECTOR['password']}"
    )


async def _connect() -> psycopg.AsyncConnection:
    try:
        connection = await psycopg.AsyncConnection.connect(_dsn())
    except Exception as exc:
        raise CustomException(f"连不上向量库，请确认 PostgreSQL 已启动：{str(exc)[:200]}")
    await register_vector_async(connection)
    return connection


async def ensure_schema() -> int:
    """建表并返回实际维度。

    表已存在但维度与当前配置不一致时直接报错——不自动 ALTER，因为
    自动改维度会把已有向量整列作废，必须由人确认后重建。
    """
    dim = vector_dimension()
    async with await _connect() as connection:
        await connection.execute("create extension if not exists vector")
        existing = await (await connection.execute(
            """
            select a.atttypmod
            from pg_attribute a
            join pg_class c on c.oid = a.attrelid
            where c.relname = 'element_vector' and a.attname = 'embedding'
            """
        )).fetchone()
        if existing and existing[0] > 0 and existing[0] != dim:
            raise CustomException(
                f"element_vector 表当前是 {existing[0]} 维，配置是 {dim} 维。"
                "改维度需要重建表：drop table element_vector 后重启服务再入库"
            )
        await connection.execute(
            f"""
            create table if not exists element_vector (
                element_id bigint primary key,
                document_id bigint not null,
                kb_id bigint,
                page_no int not null default 1,
                embedding vector({dim})
            )
            """
        )
        await connection.execute(
            "create index if not exists idx_element_vector_document on element_vector(document_id)"
        )
    return dim


async def upsert(rows: list[dict]) -> int:
    """写入或覆盖元素向量，按 element_id 幂等。"""
    if not rows:
        return 0
    async with await _connect() as connection:
        for row in rows:
            await connection.execute(
                """
                insert into element_vector (element_id, document_id, kb_id, page_no, embedding)
                values (%(element_id)s, %(document_id)s, %(kb_id)s, %(page_no)s, %(embedding)s)
                on conflict (element_id) do update set
                    document_id = excluded.document_id,
                    kb_id = excluded.kb_id,
                    page_no = excluded.page_no,
                    embedding = excluded.embedding
                """,
                {
                    "element_id": row["element_id"],
                    "document_id": row["document_id"],
                    "kb_id": row.get("kb_id"),
                    "page_no": row.get("page_no", 1),
                    "embedding": Vector(row["embedding"]),
                },
            )
    return len(rows)


async def clear_for_document(document_id: int) -> int:
    """删文档时清掉它的元素向量，避免留下查不到实体的孤儿向量。"""
    async with await _connect() as connection:
        cursor = await connection.execute(
            "delete from element_vector where document_id = %s", (document_id,)
        )
        return cursor.rowcount or 0


async def search(embedding: list[float], limit: int = 8, document_id: int | None = None) -> list[dict]:
    """按余弦距离找最相似的元素，返回相似度（0~1，越大越像）。"""
    params: dict = {"embedding": Vector(embedding), "limit": limit}
    condition = ""
    if document_id:
        condition = "where document_id = %(document_id)s"
        params["document_id"] = document_id
    sql = f"""
        select element_id, document_id, page_no, 1 - (embedding <=> %(embedding)s) as score
        from element_vector
        {condition}
        order by embedding <=> %(embedding)s
        limit %(limit)s
    """
    async with await _connect() as connection:
        rows = await (await connection.execute(sql, params)).fetchall()
    return [
        {"element_id": row[0], "document_id": row[1], "page_no": row[2], "score": float(row[3])}
        for row in rows
    ]
