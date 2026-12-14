"""离线 wiki 骨架生成器（阶段 1 验收用）。

目标：不调用任何 LLM，仅用「片段向量 + 平均连接聚类 + 关键词」把知识库
组织成 wiki 页面骨架，验证三件事：
  1) 页面粒度是否合理（一个主题一页，而不是一份文档一页）
  2) 跨文档聚合是否发生（同一页里出现多份文档的片段）
  3) 每个页面能否追溯回具体片段（来源映射是否完整）

用法：
    .venv/Scripts/python.exe scripts/wiki_offline_build.py --kb 208 --threshold 0.55

产物：
    _wiki_out/kb208/index.json    页面/小节/来源片段的结构化结果（后续入库用）
    _wiki_out/kb208/*.md          单页 Markdown 预览
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict

import jieba
import jieba.analyse
import numpy as np
import psycopg
import pymysql

MYSQL = dict(host="127.0.0.1", port=3306, user="root", password="123456", database="ai_rag", charset="utf8mb4")
PG = dict(host="127.0.0.1", port=5432, user="postgres", password="123456", dbname="ai_rag_vector")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "_wiki_out")

STOP = set("的 了 和 与 及 或 在 是 为 对 将 把 被 从 到 由 按 并 等 中 上 下 内 外 时 后 前 个 项 条 页 第 一 二 三 四 五 六 七 八 九 十 我 你 他 它 们 这 那 有 无 不 也 都 就 很 更 最 可 以 能 会 要 需 应 该 如 若 则 其 之 者 所".split())


def load_chunks(kb_id: int) -> list[dict]:
    conn = pymysql.connect(**MYSQL)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """select c.id, c.document_id, c.chunk_type, c.chunk_index, c.content, c.char_count,
                          c.page_no, d.file_name
                     from knowledge_chunk c
                     left join knowledge_document d on d.id = c.document_id
                    where c.kb_id = %s
                    order by c.document_id, c.chunk_index""",
                (kb_id,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    chunks = []
    for cid, did, ctype, idx, content, chars, page_no, fname in rows:
        chunks.append(
            dict(
                id=cid,
                doc_id=did,
                doc_name=(fname or f"doc-{did}"),
                doc_stem=os.path.splitext(fname or f"doc-{did}")[0],
                chunk_type=ctype,
                chunk_index=idx,
                content=content or "",
                char_count=chars or len(content or ""),
                page_no=page_no,
            )
        )
    return chunks


def load_vectors(ids: list[int]) -> dict[int, np.ndarray]:
    if not ids:
        return {}
    conn = psycopg.connect(**PG)
    try:
        with conn.cursor() as cur:
            cur.execute("select chunk_id, embedding from knowledge_chunk_vector where chunk_id = any(%s)", (ids,))
            out = {}
            for cid, emb in cur.fetchall():
                vec = np.array(json.loads(emb) if isinstance(emb, str) else list(emb), dtype=np.float32)
                norm = np.linalg.norm(vec)
                if norm > 0:
                    out[cid] = vec / norm
            return out
    finally:
        conn.close()


def similarity_matrix(ids: list[int], vectors: dict[int, np.ndarray]) -> np.ndarray:
    n = len(ids)
    mat = np.eye(n, dtype=np.float32)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = vectors.get(ids[i]), vectors.get(ids[j])
            if a is None or b is None:
                sim = 0.0
            else:
                sim = float(np.dot(a, b))
            mat[i, j] = mat[j, i] = sim
    return mat


def average_linkage(sim: np.ndarray, threshold: float) -> list[list[int]]:
    """平均连接层次聚类：只要簇间平均相似度 >= 阈值就继续合并。"""
    clusters = [[i] for i in range(len(sim))]

    def link(a: list[int], b: list[int]) -> float:
        return float(np.mean([sim[i, j] for i in a for j in b]))

    while len(clusters) > 1:
        best, bi, bj = -1.0, -1, -1
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                s = link(clusters[i], clusters[j])
                if s > best:
                    best, bi, bj = s, i, j
        if best < threshold:
            break
        clusters[bi] = clusters[bi] + clusters[bj]
        clusters.pop(bj)
    return clusters


def page_title(items: list[dict]) -> tuple[str, str]:
    text = "\n".join(i["content"] for i in items)
    tags = [
        t
        for t in jieba.analyse.extract_tags(text, topK=10, allowPOS=("n", "nz", "vn", "an", "l"))
        if t not in STOP and len(t) > 1 and not re.fullmatch(r"[A-Za-z]{1,2}", t)
    ]
    docs = Counter(i["doc_stem"] for i in items)
    top_doc, top_n = docs.most_common(1)[0]
    if top_n / len(items) >= 0.6 or len(docs) == 1:
        kw = tags[0] if tags else "总览"
        return f"{top_doc} · {kw}", "主题"
    if len(tags) >= 2:
        return f"{tags[0]} / {tags[1]}", "主题"
    return (tags[0] if tags else "未命名主题"), "主题"


def section_heading(chunk: dict) -> str:
    """取片段的第一句有信息量的话作小节标题，跳过 Markdown 结构与表格行。"""
    for raw in chunk["content"].splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "---", "|", "<!--", "```")):
            continue
        line = re.sub(r"^[>*\-+\d.、)\s]+", "", line)
        line = re.sub(r"\*\*|__|`", "", line).strip()
        if len(line) < 4:
            continue
        return line[:36] + ("…" if len(line) > 36 else "")
    return f"{chunk['doc_stem']} 片段 {chunk['chunk_index'] + 1}"


def build(kb_id: int, threshold: float, out_dir: str) -> dict:
    chunks = load_chunks(kb_id)
    vectors = load_vectors([c["id"] for c in chunks])
    usable = [c for c in chunks if c["id"] in vectors]
    dropped = [c for c in chunks if c["id"] not in vectors]
    ids = [c["id"] for c in usable]
    sim = similarity_matrix(ids, vectors)

    off = sim[np.triu_indices(len(ids), k=1)]
    stats = {q: round(float(np.percentile(off, q)), 3) for q in (50, 75, 90, 95)} if off.size else {}

    clusters = average_linkage(sim, threshold)
    pages = []
    for idx, cluster in enumerate(sorted(clusters, key=lambda c: -sum(usable[i]["char_count"] for i in c)), 1):
        items = sorted((usable[i] for i in cluster), key=lambda c: (c["doc_id"], c["chunk_index"]))
        title, ptype = page_title(items)
        sections = []
        for it in items:
            sections.append(
                dict(
                    heading=section_heading(it),
                    doc=it["doc_name"],
                    chunk_id=it["id"],
                    content=it["content"],
                    char_count=it["char_count"],
                )
            )
        pages.append(
            dict(
                page_no=idx,
                title=title,
                page_type=ptype,
                docs=sorted({i["doc_name"] for i in items}),
                chunk_ids=[i["id"] for i in items],
                char_count=sum(i["char_count"] for i in items),
                sections=sections,
            )
        )

    result = dict(
        kb_id=kb_id,
        threshold=threshold,
        chunk_total=len(chunks),
        chunk_used=len(usable),
        chunk_without_vector=[c["id"] for c in dropped],
        similarity_percentiles=stats,
        page_count=len(pages),
        pages=pages,
    )
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    for page in pages:
        lines = [f"# {page['title']}", ""]
        lines.append(f"> 页面类型：{page['page_type']} ｜ 片段数：{len(page['chunk_ids'])} ｜ 字符数：{page['char_count']}")
        lines.append(f"> 来源文档：{'、'.join(page['docs'])}")
        lines.append("")
        for sec in page["sections"]:
            lines.append(f"## {sec['heading']}")
            lines.append("")
            lines.append(sec["content"].strip())
            lines.append("")
            lines.append(f"<!-- 来源：{sec['doc']} · 片段 {sec['chunk_id']} -->")
            lines.append("")
        fname = f"page-{page['page_no']:02d}.md"
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        page["file"] = fname
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", type=int, required=True)
    ap.add_argument("--threshold", type=float, default=0.55)
    ap.add_argument("--sweep", action="store_true", help="打印不同阈值下的页面数，用于校准")
    args = ap.parse_args()

    out_dir = os.path.join(OUT_ROOT, f"kb{args.kb}")
    if args.sweep:
        for t in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
            r = build(args.kb, t, os.path.join(OUT_ROOT, f"_sweep_{t}"))
            print(f"threshold {t:.2f} -> pages {r['page_count']:2d} (chunks {r['chunk_used']})")
        return

    r = build(args.kb, args.threshold, out_dir)
    print(f"kb={r['kb_id']} chunks={r['chunk_total']} used={r['chunk_used']} pages={r['page_count']}")
    print(f"sim percentiles: {r['similarity_percentiles']}")
    if r["chunk_without_vector"]:
        print(f"no-vector chunks: {r['chunk_without_vector']}")
    for p in r["pages"]:
        docs = len(p["docs"])
        print(f"  [{p['page_no']:02d}] {len(p['chunk_ids']):2d} chunks / {docs} docs / {p['char_count']:5d} chars | {p['title']}")


if __name__ == "__main__":
    main()
