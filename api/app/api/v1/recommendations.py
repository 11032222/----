"""推荐接口。"""
import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import SessionLocal, get_db
from app.core.deps import get_current_user
from app.models.job import Job
from app.models.match_result import MatchResult
from app.models.preference import Preference
from app.models.profile import CandidateProfile
from app.models.user import User
from app.models.user_job import UserJob
from app.schemas.job import JobOut, MatchOut
from app.services import recommendation_service
from app.services.job_view_service import job_to_out

router = APIRouter()
logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 20
MAX_BATCH_SIZE = 200


def _current_profile(db: Session, user_id: int) -> CandidateProfile | None:
    return (
        db.query(CandidateProfile)
        .filter(CandidateProfile.user_id == user_id, CandidateProfile.is_current.is_(True))
        .first()
    )


def _active_jobs_query(db: Session, user_id: int):
    return (
        db.query(Job)
        .join(UserJob, UserJob.job_id == Job.id)
        .filter(
            UserJob.user_id == user_id,
            UserJob.is_active.is_(True),
            Job.is_active.is_(True),
            or_(Job.status.is_(None), Job.status.notin_(["CLOSED", "EXPIRED", "OFFLINE"])),
        )
    )


def _candidate_job_ids(db: Session, user_id: int, batch_size: int) -> tuple[list[int], int]:
    query = _active_jobs_query(db, user_id)
    available_total = query.count()
    rows = (
        query.order_by(Job.publish_time.desc(), Job.id.desc())
        .with_entities(Job.id)
        .limit(batch_size)
        .all()
    )
    return [row[0] for row in rows], available_total


def _compute_stream_item(
    user_id: int,
    profile_id: int,
    job_id: int,
    refresh: bool,
    model_name: str | None,
) -> dict:
    """在独立会话中计算一个岗位，避免长连接跨线程共享数据库会话。"""
    db = SessionLocal()
    try:
        profile = db.get(CandidateProfile, profile_id)
        if profile is None or profile.user_id != user_id:
            raise LookupError("当前求职画像不存在")
        job = _active_jobs_query(db, user_id).filter(Job.id == job_id).first()
        if job is None:
            raise LookupError("岗位已不可用")
        pref = db.query(Preference).filter(Preference.user_id == user_id).first()
        result = recommendation_service.compute_match(
            db,
            user_id,
            profile,
            job,
            pref,
            force=refresh,
            model_name=model_name,
        )
        out = job_to_out(job, db, user_id, include_match=False)
        out.match = MatchOut.model_validate(result)
        return out.model_dump(mode="json")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _event(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str) + "\n"


async def _recommendation_events(
    *,
    user_id: int,
    profile_id: int,
    job_ids: Sequence[int],
    available_total: int,
    batch_size: int,
    refresh: bool,
    model_name: str | None,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    """逐岗位产出 NDJSON 事件；某个岗位失败时继续处理后续岗位。"""
    total = len(job_ids)
    yield _event(
        {
            "type": "start",
            "total": total,
            "available_total": available_total,
            "batch_size": batch_size,
            "max_batch_size": MAX_BATCH_SIZE,
            "refresh": refresh,
        }
    )

    succeeded = 0
    failed = 0
    for processed, job_id in enumerate(job_ids, start=1):
        if is_disconnected is not None and await is_disconnected():
            logger.info("用户 %s 已断开推荐流，停止剩余岗位处理", user_id)
            return
        try:
            item = await run_in_threadpool(
                _compute_stream_item,
                user_id,
                profile_id,
                job_id,
                refresh,
                model_name,
            )
            succeeded += 1
            yield _event(
                {
                    "type": "item",
                    "processed": processed,
                    "total": total,
                    "succeeded": succeeded,
                    "failed": failed,
                    "item": item,
                }
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 单岗位失败不能中断整个批次
            failed += 1
            logger.exception("推荐岗位 %s 计算失败（用户 %s）", job_id, user_id)
            yield _event(
                {
                    "type": "error",
                    "job_id": job_id,
                    "processed": processed,
                    "total": total,
                    "succeeded": succeeded,
                    "failed": failed,
                    "message": str(exc)[:500] or "岗位推荐计算失败",
                }
            )

    yield _event(
        {
            "type": "complete",
            "processed": total,
            "total": total,
            "available_total": available_total,
            "succeeded": succeeded,
            "failed": failed,
        }
    )


@router.get("", response_model=dict)
def recommendation_list(
    limit: int = Query(default=50, ge=1, le=MAX_BATCH_SIZE),
    refresh: bool = False,
    calculate: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile = _current_profile(db, current_user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="请先建立求职画像，再进行智能推荐")
    if calculate:
        pref = db.query(Preference).filter(Preference.user_id == current_user.id).first()
        jobs = (
            _active_jobs_query(db, current_user.id)
            .order_by(Job.publish_time.desc(), Job.id.desc())
            .limit(MAX_BATCH_SIZE)
            .all()
        )
        model_name = recommendation_service.active_model(current_user.id)
        for job in jobs:
            recommendation_service.compute_match(
                db,
                current_user.id,
                profile,
                job,
                pref,
                force=refresh,
                model_name=model_name,
            )

    results = (
        db.query(MatchResult)
        .join(UserJob, UserJob.job_id == MatchResult.job_id)
        .filter(
            MatchResult.user_id == current_user.id,
            MatchResult.profile_id == profile.id,
            UserJob.user_id == current_user.id,
            UserJob.is_active.is_(True),
        )
        .order_by(MatchResult.hard_fail.asc(), MatchResult.match_score.desc())
        .limit(limit)
        .all()
    )
    items = []
    for result in results:
        job = db.get(Job, result.job_id)
        if job is None or not job.is_active or job.status in ("CLOSED", "EXPIRED", "OFFLINE"):
            continue
        out = job_to_out(job, db, current_user.id, include_match=False)
        out.match = MatchOut.model_validate(result)
        items.append(out)
    return {"items": items}


@router.get("/stream")
async def recommendation_stream(
    request: Request,
    batch_size: int = Query(
        default=DEFAULT_BATCH_SIZE,
        ge=1,
        le=MAX_BATCH_SIZE,
        description="本次最多处理的岗位数",
    ),
    refresh: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile = _current_profile(db, current_user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="请先建立求职画像，再进行智能推荐")
    user_id = current_user.id
    profile_id = profile.id
    job_ids, available_total = _candidate_job_ids(db, user_id, batch_size)
    model_name = recommendation_service.active_model(user_id)
    # StreamingResponse 会持续较长时间；后续每个岗位使用独立会话，此处提前释放连接。
    db.close()
    events = _recommendation_events(
        user_id=user_id,
        profile_id=profile_id,
        job_ids=job_ids,
        available_total=available_total,
        batch_size=batch_size,
        refresh=refresh,
        model_name=model_name,
        is_disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        events,
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/jobs/{job_id}/match", response_model=JobOut)
def match_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile = _current_profile(db, current_user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="请先建立求职画像")
    job = (
        db.query(Job)
        .join(UserJob, UserJob.job_id == Job.id)
        .filter(
            Job.id == job_id,
            UserJob.user_id == current_user.id,
            UserJob.is_active.is_(True),
        )
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    pref = db.query(Preference).filter(Preference.user_id == current_user.id).first()
    result = recommendation_service.compute_match(
        db, current_user.id, profile, job, pref, force=True
    )
    out = job_to_out(job, db, current_user.id, include_match=False)
    out.match = MatchOut.model_validate(result)
    return out
