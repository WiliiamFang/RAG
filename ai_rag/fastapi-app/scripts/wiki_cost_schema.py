"""补齐成本字段（可重复执行）。

项目没有迁移框架，表结构以 ai_rag.sql / ai_rag_wiki.sql 为准；这里只
ADD COLUMN 补成本相关字段，不动任何已有列和数据。

    agent_run / agent_step               Agentic 问答的 token 与费用
    wiki_ask_run / wiki_ask_step          Wiki 问答的 token 与费用，run 上多一列知识库成本
    wiki_page                             页面成稿时消耗的 token 与费用（写入时价格）
"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tortoise import Tortoise  # noqa: E402

from settings import TORTOISE_ORM  # noqa: E402

TOKEN_COLUMNS = [
    ("prompt_tokens", "int NOT NULL DEFAULT 0 COMMENT '输入 token'"),
    ("completion_tokens", "int NOT NULL DEFAULT 0 COMMENT '输出 token'"),
    ("cached_tokens", "int NOT NULL DEFAULT 0 COMMENT '命中缓存的输入 token'"),
    ("cost", "decimal(12,6) NOT NULL DEFAULT 0 COMMENT '费用（元）'"),
    ("model_name", "varchar(64) DEFAULT NULL COMMENT '计费模型名'"),
]

COLUMNS = {
    "agent_run": TOKEN_COLUMNS,
    "agent_step": TOKEN_COLUMNS,
    "wiki_ask_run": TOKEN_COLUMNS
    + [("kb_cost", "decimal(12,6) NOT NULL DEFAULT 0 COMMENT '引用的知识库页面构建成本（元）'")],
    "wiki_ask_step": TOKEN_COLUMNS,
    "wiki_page": [
        ("build_prompt_tokens", "int NOT NULL DEFAULT 0 COMMENT '成稿输入 token'"),
        ("build_completion_tokens", "int NOT NULL DEFAULT 0 COMMENT '成稿输出 token'"),
        ("build_cost", "decimal(12,6) NOT NULL DEFAULT 0 COMMENT '成稿费用（元）'"),
        ("build_model", "varchar(64) DEFAULT NULL COMMENT '成稿模型'"),
        ("build_source", "varchar(16) DEFAULT NULL COMMENT '实测/估算'"),
    ],
}


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    conn = Tortoise.get_connection("default")
    for table, columns in COLUMNS.items():
        exists = await conn.execute_query_dict(f"SHOW TABLES LIKE '{table}'")
        if not exists:
            print(f"skip {table}: 表不存在")
            continue
        for name, ddl in columns:
            found = await conn.execute_query_dict(
                "SELECT COUNT(*) AS c FROM information_schema.COLUMNS "
                f"WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='{table}' AND COLUMN_NAME='{name}'"
            )
            if found and found[0]["c"]:
                continue
            await conn.execute_script(f"ALTER TABLE `{table}` ADD COLUMN `{name}` {ddl}")
            print(f"add {table}.{name}")
    rows = await conn.execute_query_dict(
        "SELECT TABLE_NAME, COUNT(*) AS c FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND COLUMN_NAME IN ('prompt_tokens','build_cost','kb_cost') "
        "GROUP BY TABLE_NAME"
    )
    print("cost columns:", {r["TABLE_NAME"]: r["c"] for r in rows})
    await Tortoise.close_connections()


if __name__ == "__main__":
    # aiomysql 在 Windows 上必须跑 Selector 事件循环
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
