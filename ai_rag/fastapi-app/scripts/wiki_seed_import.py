"""把离线骨架结果导入 wiki 表（阶段 1 落库）。

输入：_wiki_out/kb<id>/index.json（由 wiki_offline_build.py 生成）
输出：wiki_space / wiki_page / wiki_section / wiki_section_source 四张表

重复执行会先清空该空间的旧页面再写入，保证幂等。

用法：
    .venv/Scripts/python.exe scripts/wiki_seed_import.py --kb 208
"""

from __future__ import annotations

import argparse
import json
import os

import pymysql

MYSQL = dict(host="127.0.0.1", port=3306, user="root", password="123456", database="ai_rag", charset="utf8mb4")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "_wiki_out")


def load_index(kb_id: int) -> dict:
    path = os.path.join(OUT_ROOT, f"kb{kb_id}", "index.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def ensure_space(cur, kb_id: int, page_count: int, chunk_used: int) -> int:
    # 分母只算真正入库向量的片段：父块按设计不向量化，算进去覆盖率永远上不去
    cur.execute("select count(*) from knowledge_chunk where kb_id=%s and vector_status='已完成'", (kb_id,))
    chunk_total = cur.fetchone()[0]
    cur.execute("select id from wiki_space where kb_id=%s order by id limit 1", (kb_id,))
    row = cur.fetchone()
    if row:
        space_id = row[0]
        cur.execute(
            """update wiki_space
                  set page_count=%s, status='已就绪', build_mode='SKELETON',
                      chunk_total=%s, chunk_covered=%s, last_build_time=now()
                where id=%s""",
            (page_count, chunk_total, chunk_used, space_id),
        )
        return space_id
    cur.execute("select name from knowledge_base where id=%s", (kb_id,))
    kb = cur.fetchone()
    name = (kb[0] if kb else f"知识库{kb_id}") + " · Wiki"
    cur.execute(
        """insert into wiki_space (kb_id, name, description, build_mode, status, page_count, chunk_total, chunk_covered, last_build_time)
           values (%s, %s, %s, 'SKELETON', '已就绪', %s, %s, %s, now())""",
        (kb_id, name, "由片段向量聚类生成的页面骨架", page_count, chunk_total, chunk_used),
    )
    return cur.lastrowid


def clear_space(cur, space_id: int) -> None:
    cur.execute("delete from wiki_section_source where page_id in (select id from wiki_page where space_id=%s)", (space_id,))
    cur.execute("delete from wiki_section where space_id=%s", (space_id,))
    cur.execute("delete from wiki_page_link where space_id=%s", (space_id,))
    cur.execute("delete from wiki_page where space_id=%s", (space_id,))


def chunk_docs(cur, chunk_ids: list[int]) -> dict[int, int]:
    if not chunk_ids:
        return {}
    placeholders = ",".join(["%s"] * len(chunk_ids))
    cur.execute(f"select id, document_id from knowledge_chunk where id in ({placeholders})", chunk_ids)
    return {cid: did for cid, did in cur.fetchall()}


def import_kb(kb_id: int) -> None:
    data = load_index(kb_id)
    pages = data["pages"]
    conn = pymysql.connect(**MYSQL)
    try:
        with conn.cursor() as cur:
            space_id = ensure_space(cur, kb_id, len(pages), data["chunk_used"])
            clear_space(cur, space_id)

            all_chunks = [cid for p in pages for cid in p["chunk_ids"]]
            doc_map = chunk_docs(cur, all_chunks)

            sec_total = 0
            for page in pages:
                slug = f"kb{kb_id}-p{page['page_no']:02d}"
                body = "\n\n".join(f"## {s['heading']}\n\n{s['content'].strip()}" for s in page["sections"])
                summary = (page["sections"][0]["content"].strip().replace("\n", " ")[:180] if page["sections"] else "")
                keywords = "、".join(page["docs"])[:500]
                cur.execute(
                    """insert into wiki_page
                       (space_id, kb_id, title, slug, page_type, summary, content_md, keywords,
                        section_count, char_count, source_doc_count, status, sort_no)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'草稿',%s)""",
                    (
                        space_id, kb_id, page["title"], slug, page["page_type"], summary, body, keywords,
                        len(page["sections"]), page["char_count"], len(page["docs"]), page["page_no"],
                    ),
                )
                page_id = cur.lastrowid

                for idx, sec in enumerate(page["sections"], 1):
                    cur.execute(
                        """insert into wiki_section
                           (page_id, space_id, heading, level, content_md, char_count, sort_no, source_chunk_ids, embedding_status)
                           values (%s,%s,%s,2,%s,%s,%s,%s,'待向量化')""",
                        (
                            page_id, space_id, sec["heading"], sec["content"].strip(), sec["char_count"],
                            idx, json.dumps([sec["chunk_id"]]),
                        ),
                    )
                    section_id = cur.lastrowid
                    cur.execute(
                        """insert into wiki_section_source (section_id, page_id, chunk_id, document_id, kb_id, similarity)
                           values (%s,%s,%s,%s,%s,NULL)""",
                        (section_id, page_id, sec["chunk_id"], doc_map.get(sec["chunk_id"]), kb_id),
                    )
                    sec_total += 1

            cur.execute("update wiki_space set section_count=%s where id=%s", (sec_total, space_id))
        conn.commit()
        print(f"imported kb={kb_id} space={space_id} pages={len(pages)} sections={sec_total} chunks={data['chunk_used']}")
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", type=int, required=True)
    args = ap.parse_args()
    import_kb(args.kb)


if __name__ == "__main__":
    main()
