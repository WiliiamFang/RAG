"""建表：wiki_ask_run / wiki_ask_step（可重复执行）。

项目没有迁移框架，表结构以 ai_rag.sql 为准；这里用 IF NOT EXISTS 补齐
问答链路记录需要的两张表，不动已有 25 张表。
"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tortoise import Tortoise  # noqa: E402

from settings import TORTOISE_ORM  # noqa: E402

DDL = [
    """
    CREATE TABLE IF NOT EXISTS `wiki_ask_run` (
      `id` int NOT NULL AUTO_INCREMENT COMMENT '运行ID',
      `run_no` varchar(64) NOT NULL COMMENT '运行编号，列表展示用',
      `user_id` int DEFAULT NULL COMMENT '提问用户ID',
      `space_id` int DEFAULT NULL COMMENT '限定空间ID，空表示全部空间',
      `space_name` varchar(255) DEFAULT NULL COMMENT '空间名快照',
      `question` varchar(1000) NOT NULL COMMENT '用户问题',
      `status` varchar(20) NOT NULL DEFAULT '运行中' COMMENT '已完成/无命中/失败/已停止',
      `sections_count` int NOT NULL DEFAULT '0' COMMENT '引用小节数',
      `chunks` int NOT NULL DEFAULT '0' COMMENT '片段召回数',
      `context_chars` int NOT NULL DEFAULT '0' COMMENT '上下文资料字数',
      `first_token_millis` bigint DEFAULT NULL COMMENT '首字延迟（ms）',
      `answer` longtext COMMENT '答案原文',
      `citations` longtext COMMENT '引用快照 JSON',
      `error_message` varchar(500) DEFAULT NULL COMMENT '失败原因',
      `cost_millis` bigint DEFAULT NULL COMMENT '总耗时（ms）',
      `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
      PRIMARY KEY (`id`) USING BTREE,
      UNIQUE KEY `uk_wiki_ask_run_no` (`run_no`) USING BTREE,
      KEY `idx_wiki_ask_run_status` (`status`) USING BTREE,
      KEY `idx_wiki_ask_run_space` (`space_id`) USING BTREE,
      KEY `idx_wiki_ask_run_time` (`create_time`) USING BTREE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci ROW_FORMAT=DYNAMIC COMMENT='wiki 问答运行记录'
    """,
    """
    CREATE TABLE IF NOT EXISTS `wiki_ask_step` (
      `id` bigint NOT NULL AUTO_INCREMENT COMMENT '步骤ID',
      `run_id` int NOT NULL COMMENT '运行ID',
      `step_index` int NOT NULL DEFAULT '0' COMMENT '步骤序号',
      `step_name` varchar(100) DEFAULT NULL COMMENT '步骤中文名',
      `node_name` varchar(50) DEFAULT NULL COMMENT '链路节点',
      `request_params` longtext COMMENT '入参 JSON',
      `response_result` longtext COMMENT '返回 JSON',
      `step_status` varchar(20) NOT NULL DEFAULT '成功' COMMENT '成功/失败/跳过',
      `error_message` varchar(500) DEFAULT NULL COMMENT '失败原因',
      `cost_millis` bigint DEFAULT NULL COMMENT '本步耗时（ms）',
      `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
      PRIMARY KEY (`id`) USING BTREE,
      KEY `idx_wiki_ask_step_run` (`run_id`, `step_index`) USING BTREE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci ROW_FORMAT=DYNAMIC COMMENT='wiki 问答链路步骤'
    """,
]


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    conn = Tortoise.get_connection("default")
    for sql in DDL:
        await conn.execute_script(sql)
    rows = await conn.execute_query_dict("SHOW TABLES LIKE 'wiki_ask%'")
    print("tables:", [list(r.values())[0] for r in rows])
    await Tortoise.close_connections()


if __name__ == "__main__":
    # aiomysql 在 Windows 上必须跑 Selector 事件循环
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
