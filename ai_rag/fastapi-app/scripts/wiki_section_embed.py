"""给 Wiki 小节建向量，供「Wiki 问答」直接按小节语义检索。

为什么单独建一层：片段向量回答的是“这句话在哪”，小节向量回答的是“这个主题在哪”。
问答先按小节向量找到主题稿，再用片段命中兜底，引用就能稳定落在整节而不是半句话上。

用法：
    python scripts/wiki_section_embed.py --space 1
    python scripts/wiki_section_embed.py --all
"""

import argparse
import asyncio
import sys

sys.path.insert(0, ".")

from tortoise import Tortoise

from ai import model_factory, wiki_store
from models.wiki import WikiPage, WikiSection, WikiSpace
from settings import TORTOISE_ORM

# 百炼 text-embedding-v4 单次最多 10 条，和片段向量化保持一致
BATCH_SIZE = 10


async def embed_space(space_id: int, config) -> int:
    space = await WikiSpace.get_or_none(id=space_id)
    if space is None:
        print(f"空间 {space_id} 不存在，跳过")
        return 0
    pages = await WikiPage.filter(space_id=space_id).values("id", "kb_id")
    kb_by_page = {row["id"]: row["kb_id"] for row in pages}
    sections = await WikiSection.filter(space_id=space_id).order_by("page_id", "sort_no")
    if not sections:
        print(f"空间 {space_id}（{space.name}）还没有小节")
        return 0

    embeddings = model_factory.build_embeddings(config)
    done = 0
    for start in range(0, len(sections), BATCH_SIZE):
        batch = sections[start:start + BATCH_SIZE]
        texts = [f"{section.heading}\n{section.content_md or ''}"[:3000] for section in batch]
        vectors = await embeddings.aembed_documents(texts)
        rows = [
            {
                "section_id": section.id,
                "page_id": section.page_id,
                "space_id": section.space_id,
                "kb_id": kb_by_page.get(section.page_id, space.kb_id),
                "heading": section.heading,
                "content": texts[index],
                "embedding": vectors[index],
            }
            for index, section in enumerate(batch)
        ]
        await wiki_store.upsert_sections(rows, model=str(config.id))
        await WikiSection.filter(id__in=[section.id for section in batch]).update(embedding_status="done")
        done += len(batch)
        print(f"  空间 {space_id}: {done}/{len(sections)}")
    return done


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--space", type=int, default=0)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        config = await model_factory.load_enabled(model_factory.EMBEDDING)
        space_ids = [space.id for space in await WikiSpace.all()] if args.all else [args.space]
        if not space_ids or space_ids == [0]:
            print("请用 --space <id> 指定空间，或 --all 处理全部")
            return
        total = 0
        for space_id in space_ids:
            total += await embed_space(space_id, config)
        print(f"完成，共写入 {total} 个小节向量")
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    # psycopg 的异步模式在 Windows 上只认 SelectorEventLoop，
    # 默认的 ProactorEventLoop 会在第一次连 PG 时报错，和 main.py 里的处理保持一致
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
