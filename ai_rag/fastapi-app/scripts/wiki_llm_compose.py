"""LLM 成稿：把骨架页面重写成可读的 Wiki 页面。

骨架只做“片段聚类”：页面标题是关键词拼接、小节标题是原文截断。
这一步分两段交给对话模型，**每段都只做一件事**，失败不会互相污染：

    整页元信息：标题、导语、关键词（一次调用，输入是各小节标题 + 首句摘要）
    小节重写：逐个小节改标题 + 润色正文（一次调用一个小节，1:1 对应）

为什么不一次调用重写整页：模型返回的小节数量经常和输入对不上（实测 20 → 17），
一旦数量不一致，小节与原始片段的绑定就断了，出处无法反查。
拆成“一小节一调用”后，绑定关系天然保持，单个小节失败也只影响自己。

合并小页在本地做：同一来源文档、同标题前缀（“客户常见问题解答 · 出厂/固件/…”）
的小页并进该组的最大页，不花模型 token。

用法：
    python scripts/wiki_llm_compose.py --space 1            # 正式写回
    python scripts/wiki_llm_compose.py --space 1 --dry-run  # 只打印，不落库
"""

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tortoise import Tortoise

from ai import model_factory, prompt_loader, usage
from models import PromptTemplate
from models.wiki import WikiPage, WikiSection, WikiSectionSource, WikiSpace
from settings import TORTOISE_ORM

META_CODE = "WIKI_PAGE_META"
SECTION_CODE = "WIKI_SECTION"
# 小节并发的上限：百炼单账号有限流，5 路已经能把 35 节压到 1 分钟内
CONCURRENCY = 5

META_PROMPT = """你在整理一页企业 Wiki。下面这一页由若干原始片段组成，每个小节对应一段原文。

请给出这一页的：
1. title：准确、具体、能被搜到的标题，6-16 字，不要用“/”拼接关键词。
2. summary：1-2 句导语，说明这页解决什么问题、谁会用。
3. keywords：3-6 个关键词，数组。

各小节标题与首句：
{digest}

只输出 JSON，不要解释：
{{"title":"...","summary":"...","keywords":["..."]}}"""

SECTION_PROMPT = """你在整理企业 Wiki 页面《{page_title}》中的一个小节。

这个小节紧挨在上一节之后。上一节的结尾是：
{prev_tail}

原始片段如下（可能有页眉页脚、断句、被截断的句子）：
{content}

要求：
1. heading：给这个小节起一个具体、可读的标题，6-14 字；不要保留“【第 1 页】”“文档编号：…”这类页眉。
2. content：润色正文，接上被截断的句子，去掉页眉页脚和重复内容；如果开头内容与上一节结尾重复，直接删掉重复部分；保留全部条款号、型号、数字、电话；不要新增原文没有的事实；用纯文本，不要写 Markdown 标题。

只输出 JSON，不要解释：
{{"heading":"...","content":"..."}}"""

# 单个小节送给模型的字数上限：太长的片段尾部多为表格噪声，先截断控制成本
SECTION_CHAR_LIMIT = 900
# 小页合并的门槛：小节少、字数少，且同文档同标题前缀
SMALL_SECTION_MAX = 3
SMALL_CHAR_MAX = 500


def parse_json(text: str) -> dict:
    """模型偶尔会包 ```json 或带解释，这里取第一个 { 到最后一个 }。"""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"模型没有返回 JSON：{text[:120]}")
    return json.loads(cleaned[start:end + 1])


async def ensure_prompts() -> None:
    # 两个模板都放表里，管理台能看到、能改；脚本只在缺失时补
    for code, name, content, variables in (
        (META_CODE, "Wiki 页面元信息", META_PROMPT, "digest"),
        (SECTION_CODE, "Wiki 小节重写", SECTION_PROMPT, "page_title,prev_tail,content"),
    ):
        # 模板内容以代码为准同步一次：改了提示词直接重跑脚本就生效，不用手删表记录
        exists = await PromptTemplate.get_or_none(code=code)
        if exists:
            await PromptTemplate.filter(code=code).update(
                name=name, content=content, variables=variables
            )
            continue
        await PromptTemplate.create(
            code=code, name=name, scene="Wiki 成稿", content=content,
            variables=variables, enabled="是", remark="LLM 成稿阶段使用",
        )
        print(f"已补提示词模板 {code}")


async def load_pages(space_id: int) -> list[dict]:
    pages = await WikiPage.filter(space_id=space_id).order_by("sort_no", "id")
    result = []
    for page in pages:
        sections = await WikiSection.filter(page_id=page.id).order_by("sort_no", "id")
        rows = await WikiSectionSource.filter(page_id=page.id)
        sources: dict[int, list] = {}
        for row in rows:
            sources.setdefault(row.section_id, []).append(row)
        result.append({
            "page": page,
            "sections": [
                {
                    "id": s.id,
                    "heading": s.heading,
                    "content_md": s.content_md or "",
                    "sources": sources.get(s.id, []),
                }
                for s in sections
            ],
        })
    return result


def dominant_doc(item: dict) -> int | None:
    """页面最主要的来源文档，用来判断两个小页是不是同一份材料。"""
    counter = Counter()
    for section in item["sections"]:
        for source in section["sources"]:
            if source.document_id:
                counter[source.document_id] += 1
    return counter.most_common(1)[0][0] if counter else None


def title_prefix(title: str) -> str:
    # 骨架标题用“ · ”表示“文档 · 关键词”，取前半段就是主题名
    return title.split(" · ")[0] if " · " in title else title


def merge_groups(pages: list[dict]) -> list[list[dict]]:
    """同文档、同标题前缀的小页并进该组最大的页。

    只并“小节 ≤ 3 且字数 < 500”的页；大页与主题不同的页一律独立成稿，
    避免把“备件供应”和“常见问题”硬拼成一页。
    """
    buckets: dict[tuple, list[dict]] = {}
    for item in pages:
        key = (dominant_doc(item), title_prefix(item["page"].title))
        buckets.setdefault(key, []).append(item)

    groups: list[list[dict]] = []
    for items in buckets.values():
        main = max(items, key=lambda p: (len(p["sections"]), p["page"].char_count or 0))
        group = [main]
        for item in items:
            if item is main:
                continue
            small = (
                len(item["sections"]) <= SMALL_SECTION_MAX
                and (item["page"].char_count or 0) < SMALL_CHAR_MAX
            )
            if small:
                group.append(item)
            else:
                groups.append([item])
        groups.append(group)
    groups.sort(key=lambda g: g[0]["page"].sort_no or g[0]["page"].id)
    return groups


def build_digest(group: list[dict]) -> list[dict]:
    """把页组展平成有序小节列表，并生成给模型的标题摘要。"""
    joined = []
    for item in group:
        for section in item["sections"]:
            joined.append({"page": item["page"], "section": section})
    lines = [
        f"{idx}. {entry['section']['heading']}：{entry['section']['content_md'].strip()[:120]}"
        for idx, entry in enumerate(joined, 1)
    ]
    return joined, "\n".join(lines)


async def compose_meta(group: list[dict], model) -> dict:
    _, digest = build_digest(group)
    prompt = await prompt_loader.render(META_CODE, digest=digest)
    reply = await model.ainvoke(prompt)
    return parse_json(reply.content)


async def compose_section(page_title: str, section: dict, model, semaphore, prev_tail: str = "") -> dict:
    raw = section["content_md"].strip()[:SECTION_CHAR_LIMIT]
    prompt = await prompt_loader.render(
        SECTION_CODE, page_title=page_title, content=raw, prev_tail=prev_tail or "（这是本页第一节，没有上一节）"
    )
    async with semaphore:
        reply = await model.ainvoke(prompt)
    data = parse_json(reply.content)
    heading = (data.get("heading") or section["heading"]).strip()[:255]
    content = (data.get("content") or "").strip()
    # 模型偶尔返回空正文，这种小节保留原文，别把内容弄丢
    if len(content) < 20:
        content = raw
    return {"heading": heading, "content": content}


async def apply(group: list[dict], meta: dict, sections: list[dict], dry_run: bool) -> None:
    main_page = group[0]["page"]
    joined, _ = build_digest(group)

    title = (meta.get("title") or main_page.title).strip()[:255]
    summary = (meta.get("summary") or "").strip()[:1000]
    keywords = "、".join(meta.get("keywords") or [])[:500]

    body_parts, char_total, doc_ids = [], 0, set()
    for rewritten, entry in zip(sections, joined):
        body_parts.append(f"## {rewritten['heading']}\n\n{rewritten['content']}")
        char_total += len(rewritten["content"])
        for source in entry["section"]["sources"]:
            if source.document_id:
                doc_ids.add(source.document_id)
    content_md = "\n\n".join(body_parts)
    print(f"  → 《{title}》 小节 {len(sections)} 字 {char_total}")
    if dry_run:
        return

    # 合并进来的页面先删，来源改挂到主页面
    for item in group[1:]:
        await WikiSectionSource.filter(page_id=item["page"].id).update(page_id=main_page.id)
        await WikiSection.filter(page_id=item["page"].id).delete()
        await WikiPage.filter(id=item["page"].id).delete()

    await WikiPage.filter(id=main_page.id).update(
        title=title, summary=summary, content_md=content_md, keywords=keywords,
        section_count=len(sections), char_count=char_total,
        source_doc_count=len(doc_ids), status="已生成",
        version=(main_page.version or 1) + 1,
    )

    # 小节整体重建：ID 会变，但每个小节仍绑着原来那批片段
    await WikiSection.filter(page_id=main_page.id).delete()
    for idx, (rewritten, entry) in enumerate(zip(sections, joined), 1):
        chunk_ids = [src.chunk_id for src in entry["section"]["sources"]]
        section = await WikiSection.create(
            page_id=main_page.id, space_id=main_page.space_id,
            heading=rewritten["heading"], level=2, content_md=rewritten["content"],
            char_count=len(rewritten["content"]), sort_no=idx,
            source_chunk_ids=json.dumps(chunk_ids),
        )
        for src in entry["section"]["sources"]:
            await WikiSectionSource.filter(id=src.id).update(section_id=section.id)


async def run(space_id: int, dry_run: bool) -> None:
    space = await WikiSpace.get_or_none(id=space_id)
    if space is None:
        raise SystemExit(f"没有 id={space_id} 的 wiki 空间")
    await ensure_prompts()
    pages = await load_pages(space_id)
    groups = merge_groups(pages)
    print(f"空间 {space.name}：{len(pages)} 页 → 合并后 {len(groups)} 组，开始成稿")

    config = await model_factory.load_enabled(model_factory.CHAT)
    model = model_factory.build_chat_model(config, temperature=0.2)
    semaphore = asyncio.Semaphore(CONCURRENCY)

    for group in groups:
        labels = " + ".join(item["page"].title for item in group)
        print(f"[{len(group)} 页] {labels}")
        # 这一组成稿花了多少 token：记在合并后的主页面，作为「写入时价格」
        meter = usage.start()
        try:
            meta = await compose_meta(group, model)
            # 先用元信息标题给小节润色，再统一落库；标题不一致时以元信息为准
            page_title = meta.get("title") or group[0]["page"].title
            joined, _ = build_digest(group)
            # 顺序改写：每节都要看到上一节的结尾，才能删掉跨节重复的句子；35 节串行约 1-2 分钟
            rewritten, prev_tail = [], ""
            for entry in joined:
                result = await compose_section(page_title, entry["section"], model, semaphore, prev_tail)
                rewritten.append(result)
                prev_tail = result["content"][-200:]
            await apply(group, meta, rewritten, dry_run)
            bill = meter.summary()
            if not dry_run:
                await WikiPage.filter(id=group[0]["page"].id).update(
                    build_prompt_tokens=bill["prompt_tokens"],
                    build_completion_tokens=bill["completion_tokens"],
                    build_cost=bill["cost"],
                    build_model=bill["model_name"] or None,
                    build_source="实测",
                )
            print(
                f"    成本：输入 {bill['prompt_tokens']} / 输出 {bill['completion_tokens']} tokens"
                f"，约 {bill['cost']:.6f} 元"
            )
        finally:
            usage.stop()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--space", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    async def _main():
        await Tortoise.init(config=TORTOISE_ORM)
        try:
            await run(args.space, args.dry_run)
        finally:
            await Tortoise.close_connections()

    asyncio.run(_main())


if __name__ == "__main__":
    main()
