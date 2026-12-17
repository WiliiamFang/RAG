"""v2 多模态元素表。

与 v1 的表零耦合：只通过 document_id / kb_id 引用 knowledge_document，
不改动 knowledge_chunk 等结构。图片文件落在 files/graphrag/ 下，
向量单独写 PG 的 element_vector 表（见 graphrag/store.py）。
"""

from tortoise import fields
from tortoise.models import Model


class ElementImage(Model):
    """文档里抽出来的图片元素。

    一条记录对应 PDF 某页上的一张图。page_no 从 1 开始，element_index 是
    本页内的序号，二者加 document_id 唯一，重复解析同一篇文档只会更新不会翻倍。
    """

    id = fields.IntField(primary_key=True)
    kb_id = fields.IntField(null=True)
    document_id = fields.IntField(db_index=True)
    page_no = fields.IntField(default=1)
    element_index = fields.IntField(default=0)
    # 相对 files/ 的路径，例如 graphrag/12/p3_0.png
    storage_path = fields.CharField(max_length=500)
    width = fields.IntField(default=0)
    height = fields.IntField(default=0)
    ext = fields.CharField(max_length=10, default="png")
    # 图片描述（P1 用多模态模型自动生成，管理员可改），也是纯文本兜底检索的依据
    caption = fields.TextField(null=True)
    # 未向量化 / 已完成 / 失败
    vector_status = fields.CharField(max_length=30, default="未向量化")
    vector_error = fields.CharField(max_length=500, null=True)
    create_time = fields.DatetimeField(auto_now_add=True)
    update_time = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "element_image"
        unique_together = ("document_id", "page_no", "element_index")
