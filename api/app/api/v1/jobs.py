"""岗位接口。"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.application import Application
from app.models.company import Company
from app.models.favorite import Favorite
from app.models.job import Job
from app.models.user import User
from app.models.user_job import UserJob
from app.services.agent_service import create_task
from app.schemas.job import JobImportRequest, JobOut
from app.services.job_view_service import job_to_out

router = APIRouter()


def _get_user_job(
    db: Session, user_id: int, job_id: int, *, active_only: bool = True
) -> tuple[Job, UserJob] | None:
    query = (
        db.query(Job, UserJob)
        .join(UserJob, UserJob.job_id == Job.id)
        .filter(UserJob.user_id == user_id, UserJob.job_id == job_id)
    )
    if active_only:
        query = query.filter(UserJob.is_active.is_(True), Job.is_active.is_(True))
    return query.first()


@router.get("", response_model=dict)
def list_jobs(
    keyword: str | None = Query(default=None, description="关键词：匹配职位名/公司名"),
    city: str | None = None,
    salary_min: int | None = None,
    salary_max: int | None = None,
    education: str | None = None,
    experience: str | None = None,
    job_type: str | None = None,
    source: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Job).join(UserJob, UserJob.job_id == Job.id).filter(
        Job.is_active.is_(True),
        or_(Job.status.is_(None), Job.status.notin_(["CLOSED", "EXPIRED", "OFFLINE"])),
        UserJob.user_id == current_user.id,
        UserJob.is_active.is_(True),
    )
    if keyword:
        like = f"%{keyword}%"
        query = query.join(Company, Job.company_id == Company.id, isouter=True).filter(
            or_(Job.title.like(like), Company.name.like(like))
        )
    if city:
        query = query.filter(Job.city.like(f"%{city}%"))
    if salary_min is not None:
        query = query.filter(Job.salary_max >= salary_min)
    if salary_max is not None:
        query = query.filter(Job.salary_min <= salary_max)
    if education:
        query = query.filter(Job.education == education)
    if experience:
        query = query.filter(Job.experience.like(f"%{experience}%"))
    if job_type:
        query = query.filter(Job.job_type == job_type)
    if source:
        query = query.filter(Job.source == source)

    total = query.count()
    jobs = (
        query.order_by(Job.publish_time.desc(), Job.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    # 当前画像，用于附带匹配结果
    from app.models.profile import CandidateProfile

    profile = (
        db.query(CandidateProfile)
        .filter(
            CandidateProfile.user_id == current_user.id,
            CandidateProfile.is_current.is_(True),
        )
        .first()
    )
    items = [
        job_to_out(j, db, current_user.id, profile_id=profile.id if profile else None)
        for j in jobs
    ]
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/{job_id}/favorite")
def add_favorite(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if _get_user_job(db, current_user.id, job_id) is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    exists = (
        db.query(Favorite)
        .filter(Favorite.user_id == current_user.id, Favorite.job_id == job_id)
        .first()
    )
    if exists:
        return {"message": "已收藏"}
    db.add(Favorite(user_id=current_user.id, job_id=job_id))
    db.commit()
    return {"message": "收藏成功"}


@router.delete("/{job_id}/favorite")
def remove_favorite(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    fav = (
        db.query(Favorite)
        .filter(Favorite.user_id == current_user.id, Favorite.job_id == job_id)
        .first()
    )
    if fav:
        db.delete(fav)
        db.commit()
    return {"message": "已取消收藏"}


@router.delete("/{job_id}")
def delete_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """从当前用户岗位池移除，不影响其他用户或岗位主数据。"""
    if _get_user_job(db, current_user.id, job_id, active_only=False) is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    relations = (
        db.query(UserJob)
        .filter(UserJob.user_id == current_user.id, UserJob.job_id == job_id)
        .all()
    )
    for relation in relations:
        relation.is_active = False
        relation.status = "CLOSED"
    db.commit()
    return {"message": "已从当前用户岗位池移除"}


@router.delete("")
def clear_jobs(
    source: str | None = Query(default=None, description="按平台清除：zhaopin/zhipin/mock"),
    status: str | None = Query(default=None, description="按状态清除：CLOSED/EXPIRED/ACTIVE"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """批量清除岗位。不传筛选条件时清除全部非活跃岗位（CLOSED/EXPIRED）。

    有关联投递或收藏的岗位会被跳过，避免误删用户在意的记录。
    """
    query = (
        db.query(UserJob)
        .join(Job, UserJob.job_id == Job.id)
        .filter(UserJob.user_id == current_user.id, UserJob.is_active.is_(True))
    )
    if source:
        query = query.filter(Job.source == source)
    if status:
        query = query.filter(UserJob.status == status)
    elif not source:
        # 无任何条件时只清已下线的，避免误删活跃岗位
        query = query.filter(UserJob.status.in_(["CLOSED", "EXPIRED"]))
    relations = query.all()
    count = 0
    skipped = 0
    for relation in relations:
        has_application = (
            db.query(Application)
            .filter(Application.user_id == current_user.id, Application.job_id == relation.job_id)
            .first()
        )
        has_favorite = (
            db.query(Favorite)
            .filter(Favorite.user_id == current_user.id, Favorite.job_id == relation.job_id)
            .first()
        )
        if has_application or has_favorite:
            skipped += 1
            continue
        relation.is_active = False
        relation.status = "CLOSED"
        count += 1
    db.commit()
    msg = f"已清除 {count} 条岗位"
    if skipped:
        msg += f"（跳过 {skipped} 条有关联投递/收藏的岗位）"
    return {"message": msg, "count": count, "skipped": skipped}


@router.get("/collectors")
def list_collectors():
    """采集器状态：哪些平台可用、BOSS 调试 Chrome 是否在线。"""
    from app.collectors.registry import PLATFORM_LABELS, supported_platforms
    from app.collectors.zhipin import zhipin_ready
    from app.collectors.zhaopin import zhaopin_ready

    items = []
    for pid in supported_platforms():
        if pid == "zhipin":
            items.append(zhipin_ready())
        elif pid == "zhaopin":
            items.append(zhaopin_ready())
        else:
            items.append({"id": pid, "name": PLATFORM_LABELS.get(pid, pid), "ready": True, "hint": None})
    return {"items": items}


@router.post("/collectors/zhipin/launch")
def launch_zhipin_chrome(current_user: User = Depends(get_current_user)):
    """启动独立调试 Chrome（9222），打开 BOSS 登录页。"""
    from app.collectors.zhipin_cdp import launch_debug_chrome

    try:
        return launch_debug_chrome()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/collectors/zhaopin/launch")
def launch_zhaopin_login(current_user: User = Depends(get_current_user)):
    """在已运行的调试 Chrome 中打开智联招聘登录页。"""
    from app.collectors.zhaopin import navigate_zhaopin_login

    try:
        return navigate_zhaopin_login()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/import")
def import_jobs(
    data: JobImportRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """触发多平台采集（后台异步，前端轮询 /jobs/sources）。

    关键词/城市/薪资可手填；use_profile=true 时用画像与求职偏好补全。
    """
    from app.collectors.registry import PLATFORM_LABELS, supported_platforms
    from app.models.job_source import JobSource
    from app.services.job_import_service import import_jobs_from_platform, resolve_search_query

    available = supported_platforms()
    requested: list[str] = []
    if data.platforms:
        requested.extend(data.platforms)
    if data.platform:
        requested.append(data.platform)
    requested = [p.lower() for p in requested if p]
    if "all" in requested:
        requested = [p for p in available if p != "mock"]
    # 去重且保序
    seen: set[str] = set()
    platforms = []
    for p in requested:
        if p not in seen:
            seen.add(p)
            platforms.append(p)
    if not platforms:
        platforms = ["zhaopin"]

    unknown = [p for p in platforms if p not in available]
    if unknown:
        raise HTTPException(status_code=400, detail=f"不支持的平台 {unknown}，可用: {available}")

    query = resolve_search_query(db, current_user.id, data)
    tasks = []
    labels = []
    source_ids: list[int] = []
    for platform in platforms:
        source = JobSource(
            user_id=current_user.id,
            platform=platform,
            keyword=query["keyword"],
            city=query["city"],
            salary_min=query["salary_min"],
            salary_max=query["salary_max"],
            pages=query["pages"],
            status="QUEUED",
        )
        db.add(source)
        db.commit()
        db.refresh(source)
        task = create_task(
            db, current_user.id, "JOB_SEARCH",
            initial_status="QUEUED",
            job_source_id=source.id, platform=platform,
        )
        source.agent_task_id = task.id
        db.commit()
        source_ids.append(source.id)
        tasks.append({
            "platform": platform,
            "job_source_id": source.id,
            "agent_task_id": task.id,
            "status": "QUEUED",
        })
        labels.append(PLATFORM_LABELS.get(platform, platform))

    task_ids = [item["agent_task_id"] for item in tasks]

    def _run_imports(ids: list[int], ids_tasks: list[int]) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from app.services.job_import_service import import_jobs_from_platform

        workers = max(1, min(len(ids), 3))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(import_jobs_from_platform, ids, ids_tasks))

    background_tasks.add_task(_run_imports, source_ids, task_ids)

    salary_hint = ""
    if query["salary_min"] or query["salary_max"]:
        salary_hint = f" / {query['salary_min'] or '?'}~{query['salary_max'] or '?'}元"
    return {
        "message": f"已启动 {' + '.join(labels)} 采集（{query['keyword']} / {query['city']}{salary_hint}）",
        "query": query,
        "search_plan": {
            "keywords": query.get("keywords", []),
            "cities": query.get("cities", []),
            "source": query.get("source", "RULE"),
        },
        "tasks": tasks,
        "status": "QUEUED",
    }


@router.get("/sources")
def list_job_sources(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.job_source import JobSource

    return (
        db.query(JobSource)
        .filter(JobSource.user_id == current_user.id)
        .order_by(JobSource.created_at.desc())
        .limit(20)
        .all()
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    owned = _get_user_job(db, current_user.id, job_id)
    if owned is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    job, _ = owned
    from app.models.profile import CandidateProfile

    profile = (
        db.query(CandidateProfile)
        .filter(
            CandidateProfile.user_id == current_user.id,
            CandidateProfile.is_current.is_(True),
        )
        .first()
    )
    return job_to_out(
        job, db, current_user.id, profile_id=profile.id if profile else None
    )
