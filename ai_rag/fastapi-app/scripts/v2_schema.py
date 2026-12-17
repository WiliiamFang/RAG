"""v2 建表脚本（幂等）。

只建 v2 自己的表，不动 v1 的 25 张表：
    MySQL  element_image     图片元素元数据
    PG     element_vector    图片向量（首次入库时由 graphrag.store.ensure_schema 建）

用法（在 fastapi-app 目录下）：
    .venv\\Scripts\\python.exe scripts\\v2_schema.py
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tortoise import Tortoise  # noqa: E402

from settings import TORTOISE_ORM  # noqa: E402

DDL = """
create table if not exists element_image (
    id int not null auto_increment,
    kb_id int null,
    document_id int not null,
    page_no int not null default 1,
    element_index int not null default 0,
    storage_path varchar(500) not null,
    width int not null default 0,
    height int not null default 0,
    ext varchar(10) not null default 'png',
    caption text null,
    vector_status varchar(30) not null default '未向量化',
    vector_error varchar(500) null,
    create_time datetime(6) not null,
    update_time datetime(6) not null,
    primary key (id),
    unique key uk_element_image (document_id, page_no, element_index),
    key idx_element_image_document (document_id)
) engine=InnoDB default charset=utf8mb4 comment='v2 文档图片元素'
"""


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    connection = Tortoise.get_connection("default")
    await connection.execute_script(DDL)
    print("element_image 就绪")
    await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
