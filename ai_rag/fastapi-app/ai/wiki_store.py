"""Wiki 小节向量库（PGVector）。

Wiki 问答想直接按小节语义检索，而不是“先查片段、再猜片段属于哪个小节”。
这里只做三件事：写入、按空间检索、按空间清空；连接参数和片段向量库共用一份配置。
"""

from pgvector.psycopg import Vector

from ai.vector_store import _connect


async def upsert_sections(rows: list[dict], model: str) -> int:
    """按 section_id 覆盖写入。重复跑脚本不会产生重复行。"""
    if not rows:
        return 0
    connection = await _connect()
    async with connection:
        async with connection.cursor() as cursor:
            for row in rows:
                await cursor.execute(
                    """
                    insert into wiki_section_vector
                        (section_id, page_id, space_id, kb_id, heading, content, embedding, model)
                    values (%s, %s, %s, %s, %s, %s, %s, %s)
                    on conflict (section_id) do update set
                        page_id = excluded.page_id,
                        space_id = excluded.space_id,
                        kb_id = excluded.kb_id,
                        heading = excluded.heading,
                        content = excluded.content,
                        embedding = excluded.embedding,
                        model = excluded.model,
                        create_time = now()
                    """,
                    (
                        row["section_id"],
                        row["page_id"],
                        row["space_id"],
                        row["kb_id"],
                        (row.get("heading") or "")[:255],
                        row.get("content") or "",
                        Vector(row["embedding"]),
                        model,
                    ),
                )
        await connection.commit()
    return len(rows)


async def search_sections(space_ids: list[int], embedding: list[float], top_k: int = 20) -> list[dict]:
    """按余弦相似度检索小节；score 是相似度（0~1，越大越像）。"""
    if not space_ids:
        return []
    sql = """
        select section_id, page_id, space_id, heading,
               1 - (embedding <=> %(embedding)s) as score
        from wiki_section_vector
        where space_id = any(%(space_ids)s)
        order by embedding <=> %(embedding)s
        limit %(top_k)s
    """
    connection = await _connect()
    async with connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                sql,
                {"embedding": Vector(embedding), "space_ids": space_ids, "top_k": top_k},
            )
            rows = await cursor.fetchall()
    return [
        {
            "section_id": row[0],
            "page_id": row[1],
            "space_id": row[2],
            "heading": row[3],
            "score": float(row[4]),
        }
        for row in rows
    ]


async def delete_by_space(space_id: int) -> int:
    connection = await _connect()
    async with connection:
        async with connection.cursor() as cursor:
            await cursor.execute("delete from wiki_section_vector where space_id = %s", (space_id,))
            deleted = cursor.rowcount
        await connection.commit()
    return deleted


async def count_by_space(space_id: int) -> int:
    connection = await _connect()
    async with connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "select count(*) from wiki_section_vector where space_id = %s", (space_id,)
            )
            row = await cursor.fetchone()
    return row[0] if row else 0
