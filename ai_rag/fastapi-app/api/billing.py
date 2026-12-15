"""计费中心接口：总览、按知识库、趋势、总账流水。"""

from fastapi import APIRouter, Depends

from common.auth import require_admin
from common.result import Result
from models import User
from service import billing_service

router = APIRouter(prefix="/billing", dependencies=[Depends(require_admin)])


@router.get("/summary")
async def summary():
    return Result.success(await billing_service.summary())


@router.get("/by-kb")
async def by_kb():
    return Result.success(await billing_service.by_kb())


@router.get("/trend")
async def trend(days: int = 14):
    return Result.success(await billing_service.trend(days))


@router.get("/ledger")
async def ledger(page_num: int = 1, page_size: int = 10, kind: str = "", kb_id: str = ""):
    # kb_id 用 str 接：前端“全部”会传空串，用 int 会被 FastAPI 判成 422
    kb = int(kb_id) if kb_id not in ("", "null", "undefined") else None
    return Result.success(
        await billing_service.ledger(page_num=page_num, page_size=page_size, kind=kind, kb_id=kb)
    )
