"""v2 路由入口。

只在 ENABLE_GRAPHRAG=true 时由 main.py 挂载，关闭时这些路径返回 404，
v1 的接口表保持不变。路由一律以 /graph、/research 开头，避免和现有
/knowledge*、/chat*、/wiki* 撞在一起。
"""

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from common.auth import require_admin
from common.exception_handler import CustomException
from common.result import Result
from graphrag import element_service
from graphrag.config import GRAPHRAG_ENABLED, GRAPHRAG_STAGES, GRAPHRAG_VERSION
from models import User

graphrag_router = APIRouter(prefix="/graph", tags=["graphrag-v2"])

# 单张待检索图片的上限，避免有人拿大图把内存打满
MAX_SEARCH_IMAGE = 10 * 1024 * 1024


class TextSearchPayload(BaseModel):
    query: str
    document_id: int | None = None
    limit: int = 8


@graphrag_router.get("/health")
async def health():
    """健康检查：确认开关状态与三个子系统的就绪情况。

    前端启动时也调这个接口，enabled=false 就不显示 v2 菜单，
    这样同一份前端包可以同时服务 v1 和 v2 两套后端。
    """
    return Result.success(
        {
            "module": "graphrag",
            "version": GRAPHRAG_VERSION,
            "enabled": GRAPHRAG_ENABLED,
            "stages": GRAPHRAG_STAGES,
        }
    )


@graphrag_router.post("/element/ingest/{document_id}")
async def ingest(document_id: int, _: User = Depends(require_admin)):
    """抽取一篇 PDF 里的图片并入库、向量化。重复调用是幂等的。"""
    return Result.success(await element_service.ingest(document_id))


@graphrag_router.get("/element/list")
async def element_list(
    document_id: int | None = None,
    page_num: int = 1,
    page_size: int = 20,
    _: User = Depends(require_admin),
):
    total, rows = await element_service.list_elements(document_id, page_num, page_size)
    return Result.success({"total": total, "list": rows})


@graphrag_router.post("/element/search_text")
async def search_text(payload: TextSearchPayload, _: User = Depends(require_admin)):
    """文字找图：用多模态模型把文本编码到同一空间再检索。"""
    rows = await element_service.search_text(payload.query, payload.document_id, payload.limit)
    return Result.success(rows)


@graphrag_router.post("/element/search_image")
async def search_image(
    file: UploadFile = File(...),
    document_id: int | None = Form(None),
    limit: int = Form(8),
    _: User = Depends(require_admin),
):
    """以图搜图：把上传的图片编码后检索最相似的元素。"""
    data = await file.read()
    if len(data) > MAX_SEARCH_IMAGE:
        raise CustomException("图片不能超过 10MB")
    mime = file.content_type or "image/png"
    rows = await element_service.search_image(data, mime, document_id, limit)
    return Result.success(rows)


@graphrag_router.get("/element/file/{element_id}")
async def element_file(element_id: int, request: Request, token: str | None = None):
    """按元素 ID 取原图。

    <img> 标签带不了自定义请求头，所以这里额外接受 ?token= 作为兜底；
    只要两者之一是有效管理员令牌就放行，路径本身还做了越界校验。
    """
    await require_admin(request.headers.get("token") or token)
    path, mime = await element_service.element_file(element_id)
    return FileResponse(path, media_type=mime)
