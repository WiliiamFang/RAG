"""Wiki 成稿后处理：清理 Markdown 残留、去相邻小节重复、合并同主题页。

用法：
    python scripts/wiki_polish.py --space-id 1            # 执行
    python scripts/wiki_polish.py --space-id 1 --dry-run  # 只看合并计划
"""

import argparse
import asyncio
import re
import sys

sys.path.insert(0, ".")

import jieba
from tortoise import Tortoise, connections

from settings import TORTOISE_ORM
from models.wiki import WikiPage, WikiSection, WikiSectionSource, WikiSpace

STOP_TOKENS = {"广联", "智造", "公司", "政策", "条款", "说明", "文档", "相关", "以及"}
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
PAGE_MARK_RE = re.compile(r"【第\s*\d+\s*页】")
MIN_DUP_LINE = 12


def strip_noise(text: str) -> str:
    lines = []
    for raw in (text or "").splitlines():
        line = PAGE_MARK_RE.sub("", raw)
        line = HEADING_RE.sub("", line).rstrip()
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


PUNCT_RE = re.compile(r"[\s，。；：、,.;:!?！？“”‘’\"'()（）\[\]【】<>《》\-—_]")


def normalize(text: str) -> str:
    return PUNCT_RE.sub("", text or "")


def strip_leading_heading(content: str, heading: str) -> str:
    """模型有时把小节标题也写进正文开头，渲染时会和 h3 重复，这里去掉。"""
    head = (heading or "").strip()
    if not head:
        return content
    norm_head = normalize(head)
    norm_body = normalize(content)
    if norm_body.startswith(norm_head):
        # 用原文长度近似切回：标题里的标点很少，按标题字符数往后找到第一个换行
        pos = content.find("\n")
        first = content[:pos] if pos != -1 else content
        if normalize(first) == norm_head:
            return content[pos + 1:].strip() if pos != -1 else ""
    return content


def dedupe_against_prev(content: str, prev_tail: str) -> tuple[str, int]:
    """去掉 content 开头与 prev_tail 重复的行，返回 (新内容, 删除行数)。"""
    if not prev_tail:
        return content, 0
    # 比较前统一去掉标点空白：模型常把上一节的结尾抄下来，只改标点
    tail = normalize(prev_tail)[-500:]
    lines = content.splitlines()
    removed = 0
    while lines:
        head = lines[0].strip()
        norm_head = normalize(head)
        if len(norm_head) < 10 or norm_head not in tail:
            break
        lines.pop(0)
        removed += 1
    return "\n".join(lines).strip(), removed


def title_tokens(title: str) -> set[str]:
    tokens = {w.strip() for w in jieba.cut(title or "") if len(w.strip()) >= 2}
    return {t for t in tokens if t not in STOP_TOKENS}


def similar(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


async def polish(space_id: int, dry_run: bool) -> None:
    pages = await WikiPage.filter(space_id=space_id).order_by("sort_no")
    total_removed = 0
    for page in pages:
        sections = await WikiSection.filter(page_id=page.id).order_by("sort_no")
        prev_tail = ""
        prev_sec = None
        kept = []
        for sec in sections:
            clean = strip_noise(sec.content_md)
            clean = strip_leading_heading(clean, sec.heading)
            clean, removed = dedupe_against_prev(clean, prev_tail)
            total_removed += removed
            # 整节都是上一节的重复内容：把出处挂到上一节，本节删掉，避免只剩一个空标题
            if len(clean) < 10 and prev_sec is not None and not dry_run:
                await WikiSectionSource.filter(section_id=sec.id).update(section_id=prev_sec.id)
                await WikiSection.filter(id=sec.id).delete()
                continue
            if clean != sec.content_md and not dry_run:
                sec.content_md = clean
                await sec.save(update_fields=["content_md"])
            prev_tail = clean
            prev_sec = sec
            kept.append(sec)
        if not dry_run:
            sections = kept
            body = "\n\n".join(f"## {s.heading}\n\n{s.content_md}" for s in sections)
            page.content_md = body[:20000]
            page.char_count = sum(len(s.content_md) for s in sections)
            page.section_count = len(sections)
            await page.save(update_fields=["content_md", "char_count", "section_count"])

    # 同主题页合并（标题词 Jaccard ≥ 0.5）
    pages = list(await WikiPage.filter(space_id=space_id).order_by("sort_no"))
    tokens = {p.id: title_tokens(p.title) for p in pages}
    parent = {p.id: p.id for p in pages}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    plans = []
    for i, a in enumerate(pages):
        for b in pages[i + 1:]:
            score = similar(tokens[a.id], tokens[b.id])
            if score >= 0.5:
                plans.append((a, b, score))
                parent[find(b.id)] = find(a.id)

    groups: dict[int, list[WikiPage]] = {}
    for p in pages:
        groups.setdefault(find(p.id), []).append(p)
    multi = {k: v for k, v in groups.items() if len(v) > 1}
    if dry_run:
        for root, members in multi.items():
            print("merge:", [f"{m.id}:{m.title}" for m in members])
        print("removed_dup_lines:", total_removed)
        return

    moved = 0
    for root, members in multi.items():
        members.sort(key=lambda p: (-p.section_count, p.id))
        keeper, rest = members[0], members[1:]
        sort_no = keeper.section_count
        for page in rest:
            sections = await WikiSection.filter(page_id=page.id).order_by("sort_no")
            for sec in sections:
                sec.page_id = keeper.id
                sec.sort_no = sort_no + 1
                sort_no += 1
                await sec.save(update_fields=["page_id", "sort_no"])
            moved += 1
            await page.delete()
        keeper.section_count = sort_no
        await keeper.save(update_fields=["section_count"])

    # 重新编号并刷新页摘要
    for page in await WikiPage.filter(space_id=space_id).order_by("sort_no"):
        sections = await WikiSection.filter(page_id=page.id).order_by("sort_no")
        for idx, sec in enumerate(sections, 1):
            if sec.sort_no != idx:
                sec.sort_no = idx
                await sec.save(update_fields=["sort_no"])
        page.content_md = "\n\n".join(f"## {s.heading}\n\n{s.content_md}" for s in sections)[:20000]
        page.char_count = sum(len(s.content_md) for s in sections)
        page.section_count = len(sections)
        await page.save(update_fields=["content_md", "char_count", "section_count"])

    print(f"removed_dup_lines={total_removed} merged_pages={moved} pages_left={await WikiPage.filter(space_id=space_id).count()}")
    await refresh_space(space_id)


async def refresh_space(space_id: int) -> None:
    """页面/小节合并后同步空间统计，否则管理台顶部数字会和左侧树对不上。"""
    # 合并页时来源行可能残留在已删小节上，先清掉孤儿行，覆盖率才算得准
    conn = connections.get("default")
    await conn.execute_query(
        "delete s from wiki_section_source s"
        " left join wiki_section w on w.id = s.section_id where w.id is null"
    )
    pages = await WikiPage.filter(space_id=space_id).count()
    sections = await WikiSection.filter(space_id=space_id).count()
    page_ids = [p.id for p in await WikiPage.filter(space_id=space_id)]
    covered_ids = await WikiSectionSource.filter(page_id__in=page_ids).values_list("chunk_id", flat=True)
    # 分母只算真正入库向量的片段：父块按设计不向量化，算进去覆盖率永远上不去
    rows = await conn.execute_query_dict(
        "select count(*) as n from knowledge_chunk c"
        " join wiki_space s on s.kb_id = c.kb_id"
        " where s.id = %s and c.vector_status = '已完成'",
        [space_id],
    )
    chunk_total = rows[0]["n"] if rows else len(set(covered_ids))
    await WikiSpace.filter(id=space_id).update(
        page_count=pages,
        section_count=sections,
        chunk_covered=len(set(covered_ids)),
        chunk_total=chunk_total,
    )


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--space-id", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        await polish(args.space_id, args.dry_run)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
