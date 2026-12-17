"""v2 多模态元素：抽取、入库、检索。

流程（P1）：
    上传的 PDF → pymupdf 按页抽图 → 落盘 files/graphrag/{document_id}/
    → element_image 记元数据 → 多模态模型把图片编码成向量 → element_vector

检索：
    文字找图：文本 → 同一个多模态模型 → 向量 → 余弦最近邻
    以图搜图：图片 bytes → 向量 → 余弦最近邻

模型没配置时不会让整条链路失败：图片照样抽出来、元数据照样入库，
只是 vector_status 停在「未向量化」，管理台能看到元素并去补模型配置。
"""

import asyncio
import os
import uuid

import pymupdf as fitz

from ai import model_factory
from common.exception_handler import CustomException
from models import AiModelConfig, ElementImage, KnowledgeDocument
from service.file_service import UPLOAD_DIR
from graphrag import store

# 一次送给多模态模型的图片数量，太多会撑爆请求体
EMBED_BATCH = 8


def _element_dir(document_id: int) -> str:
    path = os.path.join(UPLOAD_DIR, "graphrag", str(document_id))
    os.makedirs(path, exist_ok=True)
    return path


def element_url(element: ElementImage) -> str:
    """前端取图地址，走鉴权路由而不是直接暴露 files 目录。"""
    return f"/graph/element/file/{element.id}"


def element_dict(element: ElementImage) -> dict:
    return {
        "id": element.id,
        "document_id": element.document_id,
        "kb_id": element.kb_id,
        "page_no": element.page_no,
        "element_index": element.element_index,
        "width": element.width,
        "height": element.height,
        "ext": element.ext,
        "caption": element.caption,
        "vector_status": element.vector_status,
        "vector_error": element.vector_error,
        "url": element_url(element),
    }


def _extract_images(file_path: str, document_id: int, kb_id: int | None) -> list[dict]:
    """同步抽图：pymupdf 是 CPU 操作，调用方用 to_thread 包起来。"""
    target_dir = _element_dir(document_id)
    items: list[dict] = []
    with fitz.open(file_path) as pdf:
        for page_index, page in enumerate(pdf, start=1):
            seen: set[int] = set()
            for element_index, info in enumerate(page.get_images(full=True)):
                xref = info[0]
                # 同一张图可能被页面多次引用，只取一次
                if xref in seen:
                    continue
                seen.add(xref)
                image = pdf.extract_image(xref)
                data = image.get("image") or b""
                if len(data) < 1024:
                    # 小于 1KB 的基本是图标/线条，收进来只会污染检索
                    continue
                ext = (image.get("ext") or "png").lower()
                if ext not in {"png", "jpeg", "jpg", "gif", "bmp", "webp"}:
                    ext = "png"
                name = f"p{page_index}_{element_index}.{ext}"
                path = os.path.join(target_dir, name)
                with open(path, "wb") as handle:
                    handle.write(data)
                rects = page.get_image_rects(xref)
                rect = rects[0] if rects else None
                items.append(
                    {
                        "page_no": page_index,
                        "element_index": element_index,
                        "storage_path": os.path.join("graphrag", str(document_id), name).replace("\\", "/"),
                        "width": int(rect.width) if rect else int(image.get("width") or 0),
                        "height": int(rect.height) if rect else int(image.get("height") or 0),
                        "ext": ext,
                        "data": data,
                    }
                )
    return items


async def _load_document(document_id: int) -> KnowledgeDocument:
    document = await KnowledgeDocument.get_or_none(id=document_id)
    if document is None:
        raise CustomException("文档不存在")
    if not document.file_name:
        raise CustomException("文档还没有上传文件")
    if (document.file_type or "").lower() != "pdf":
        raise CustomException("P1 只支持从 PDF 抽图，其他格式请等后续版本")
    return document


async def _multimodal_config() -> AiModelConfig | None:
    return await AiModelConfig.get_or_none(model_type=model_factory.MULTIMODAL, enabled="是")


async def ingest(document_id: int) -> dict:
    """解析一篇文档里的图片并入库，能向量化就顺手向量化。"""
    document = await _load_document(document_id)
    file_path = os.path.join(UPLOAD_DIR, document.file_name)
    if not os.path.exists(file_path):
        raise CustomException("原始文件不在磁盘上，请重新上传")

    items = await asyncio.to_thread(_extract_images, file_path, document_id, document.kb_id)
    elements: list[ElementImage] = []
    for item in items:
        element, _ = await ElementImage.get_or_create(
            document_id=document_id,
            page_no=item["page_no"],
            element_index=item["element_index"],
            defaults={
                "kb_id": document.kb_id,
                "storage_path": item["storage_path"],
                "width": item["width"],
                "height": item["height"],
                "ext": item["ext"],
            },
        )
        # 已存在的元素位置/尺寸可能变（重新上传了同名文档），顺手更新
        element.kb_id = document.kb_id
        element.storage_path = item["storage_path"]
        element.width = item["width"]
        element.height = item["height"]
        element.ext = item["ext"]
        await element.save()
        elements.append(element)

    config = await _multimodal_config()
    if config is None:
        return {
            "document_id": document_id,
            "elements": len(elements),
            "vectorized": 0,
            "vector_dimension": 0,
            "message": "图片已抽出并入库；尚未配置启用的多模态嵌入模型，暂不向量化",
        }

    dimension = await store.ensure_schema()
    embedder = model_factory.build_multimodal_embedder(config)
    vectorized = 0
    for start in range(0, len(elements), EMBED_BATCH):
        batch = elements[start : start + EMBED_BATCH]
        payloads = []
        for element in batch:
            path = os.path.join(UPLOAD_DIR, element.storage_path)
            with open(path, "rb") as handle:
                payloads.append(handle.read())
        try:
            vectors = await embedder.embed_images(payloads)
        except CustomException as exc:
            # 一批失败不影响其他批：把失败原因写回元素，管理台能看到具体错因
            for element in batch:
                element.vector_status = "失败"
                element.vector_error = str(exc)[:500]
                await element.save()
            continue
        rows = [
            {
                "element_id": element.id,
                "document_id": element.document_id,
                "kb_id": element.kb_id,
                "page_no": element.page_no,
                "embedding": vector,
            }
            for element, vector in zip(batch, vectors)
        ]
        await store.upsert(rows)
        for element, vector in zip(batch, vectors):
            if dimension and len(vector) != dimension:
                element.vector_status = "失败"
                element.vector_error = f"模型输出 {len(vector)} 维，表是 {dimension} 维"
            else:
                element.vector_status = "已完成"
                element.vector_error = None
            await element.save()
            if element.vector_status == "已完成":
                vectorized += 1

    return {
        "document_id": document_id,
        "elements": len(elements),
        "vectorized": vectorized,
        "vector_dimension": dimension,
        "message": "完成",
    }


async def list_elements(document_id: int | None = None, page_num: int = 1, page_size: int = 20):
    query = ElementImage.all()
    if document_id:
        query = query.filter(document_id=document_id)
    total = await query.count()
    rows = (
        await query.order_by("document_id", "page_no", "element_index")
        .offset((page_num - 1) * page_size)
        .limit(page_size)
    )
    return total, [element_dict(row) for row in rows]


def _abs_path(element: ElementImage) -> str:
    path = os.path.join(UPLOAD_DIR, element.storage_path)
    root = os.path.abspath(UPLOAD_DIR)
    if not os.path.abspath(path).startswith(root):
        raise CustomException("非法的文件路径")
    if not os.path.exists(path):
        raise CustomException("图片文件不存在，请重新解析文档")
    return path


async def element_file(element_id: int) -> tuple[str, str]:
    element = await ElementImage.get_or_none(id=element_id)
    if element is None:
        raise CustomException("元素不存在")
    mime = "image/jpeg" if element.ext in {"jpg", "jpeg"} else f"image/{element.ext}"
    return _abs_path(element), mime


async def _enrich(hits: list[dict]) -> list[dict]:
    if not hits:
        return []
    ids = [hit["element_id"] for hit in hits]
    rows = await ElementImage.filter(id__in=ids)
    mapping = {row.id: row for row in rows}
    results = []
    for hit in hits:
        element = mapping.get(hit["element_id"])
        if element is None:
            # 元素被删了但向量还没清，直接跳过，不让脏数据进结果
            continue
        item = element_dict(element)
        item["score"] = round(hit["score"], 4)
        results.append(item)
    return results


async def search_text(query: str, document_id: int | None = None, limit: int = 8) -> list[dict]:
    if not (query or "").strip():
        raise CustomException("请输入要搜索的文字")
    config = await _multimodal_config()
    if config is None:
        raise CustomException("还没有启用的多模态嵌入模型，请先到 AI 模型配置里添加并启用")
    embedder = model_factory.build_multimodal_embedder(config)
    vector = (await embedder.embed_texts([query.strip()]))[0]
    await store.ensure_schema()
    hits = await store.search(vector, limit=limit, document_id=document_id)
    return await _enrich(hits)


async def search_image(data: bytes, mime: str = "image/png", document_id: int | None = None, limit: int = 8) -> list[dict]:
    if not data:
        raise CustomException("请上传要搜索的图片")
    config = await _multimodal_config()
    if config is None:
        raise CustomException("还没有启用的多模态嵌入模型，请先到 AI 模型配置里添加并启用")
    embedder = model_factory.build_multimodal_embedder(config)
    vector = (await embedder.embed_images([data], mime=mime))[0]
    await store.ensure_schema()
    hits = await store.search(vector, limit=limit, document_id=document_id)
    return await _enrich(hits)


def preview_name(ext: str) -> str:
    """给下载接口用的文件名，避免前端拿到一串 uuid。"""
    return f"element-{uuid.uuid4().hex[:8]}.{ext}"
