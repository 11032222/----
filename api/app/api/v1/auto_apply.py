"""推荐结果驱动的自动批量投递接口。"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.auto_apply import (
    AutoApplyBatchCreate,
    AutoApplyBatchOut,
    AutoApplyPreviewOut,
    AutoApplyPreviewRequest,
)
from app.services import auto_apply_service

router = APIRouter()


def _bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.post("/preview", response_model=AutoApplyPreviewOut)
def preview_auto_apply(
    data: AutoApplyPreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return auto_apply_service.preview_batch(db, current_user.id, data)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.post("/batches", response_model=AutoApplyBatchOut)
def create_auto_apply_batch(
    data: AutoApplyBatchCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        batch = auto_apply_service.create_batch(db, current_user.id, data)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    result = auto_apply_service.batch_to_out(db, batch)
    background_tasks.add_task(auto_apply_service.run_batch, batch.id)
    return result


@router.get("/batches/latest", response_model=AutoApplyBatchOut | None)
def get_latest_auto_apply_batch(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = auto_apply_service.latest_batch(db, current_user.id)
    return auto_apply_service.batch_to_out(db, batch) if batch else None


@router.get("/batches/{batch_id}", response_model=AutoApplyBatchOut)
def get_auto_apply_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = auto_apply_service.get_owned_batch(db, batch_id, current_user.id)
    if batch is None:
        raise HTTPException(status_code=404, detail="自动投递批次不存在")
    return auto_apply_service.batch_to_out(db, batch)


@router.post("/batches/{batch_id}/cancel", response_model=AutoApplyBatchOut)
def cancel_auto_apply_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = auto_apply_service.get_owned_batch(db, batch_id, current_user.id)
    if batch is None:
        raise HTTPException(status_code=404, detail="自动投递批次不存在")
    try:
        auto_apply_service.request_cancel(db, batch)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    return auto_apply_service.batch_to_out(db, batch)


@router.post("/batches/{batch_id}/resume", response_model=AutoApplyBatchOut)
def resume_auto_apply_batch(
    batch_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = auto_apply_service.get_owned_batch(db, batch_id, current_user.id)
    if batch is None:
        raise HTTPException(status_code=404, detail="自动投递批次不存在")
    try:
        auto_apply_service.queue_resume(db, batch)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    result = auto_apply_service.batch_to_out(db, batch)
    background_tasks.add_task(auto_apply_service.run_batch, batch.id)
    return result
