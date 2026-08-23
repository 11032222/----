"""投递接口。"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.agent_task import AgentTask
from app.models.application import Application, ApplicationEvent
from app.models.company import Company
from app.models.job import Job
from app.models.resume import Resume
from app.models.user import User
from app.models.user_job import UserJob
from app.schemas.application import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationStatusUpdate,
    PlatformSubmitRequest,
)
from app.services import application_service
from app.services.agent_service import create_task

router = APIRouter()


def _to_out(app: Application, db: Session) -> ApplicationOut:
    out = ApplicationOut.model_validate(app)
    job = db.get(Job, app.job_id) if app.job_id else None
    out.job_title = job.title if job else None
    company = db.get(Company, job.company_id) if job and job.company_id else None
    out.company_name = company.name if company else None
    out.events = (
        db.query(ApplicationEvent)
        .filter(ApplicationEvent.application_id == app.id)
        .order_by(ApplicationEvent.created_at.asc())
        .all()
    )
    return out


@router.post("", response_model=ApplicationOut)
def create_application(
    data: ApplicationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.get(Job, data.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    visible = (
        db.query(UserJob)
        .filter(
            UserJob.user_id == current_user.id,
            UserJob.job_id == data.job_id,
            UserJob.is_active.is_(True),
        )
        .first()
    )
    if visible is None:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if data.resume_id is not None:
        resume = db.get(Resume, data.resume_id)
        if resume is None or resume.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="简历不存在")
    exists = (
        db.query(Application)
        .filter(Application.user_id == current_user.id, Application.job_id == data.job_id)
        .first()
    )
    if exists:
        raise HTTPException(status_code=400, detail="该岗位已投递，可在投递看板查看")
    app = Application(
        user_id=current_user.id,
        job_id=data.job_id,
        resume_id=data.resume_id,
        note=data.note,
        status="PENDING",
        channel="EMAIL",
    )
    db.add(app)
    db.flush()
    db.add(
        ApplicationEvent(
            application_id=app.id,
            from_status=None,
            to_status="PENDING",
            operator="USER",
            comment="创建投递申请",
        )
    )
    db.commit()
    db.refresh(app)
    return _to_out(app, db)


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    status: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Application).filter(Application.user_id == current_user.id)
    if status:
        query = query.filter(Application.status == status)
    apps = query.order_by(Application.updated_at.desc()).all()
    return [_to_out(a, db) for a in apps]


@router.get("/{app_id}", response_model=ApplicationOut)
def get_application(
    app_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.get(Application, app_id)
    if app is None or app.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    return _to_out(app, db)


@router.post("/{app_id}/submit", response_model=ApplicationOut)
def submit_application(
    app_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """触发邮件投递（后台执行，前端可轮询任务/投递状态）。"""
    app = db.get(Application, app_id)
    if app is None or app.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    if app.status not in ("PENDING", "FAILED"):
        raise HTTPException(status_code=400, detail=f"当前状态 {app.status} 不可重复投递")
    task = create_task(
        db, current_user.id, "JOB_APPLY", initial_status="QUEUED", application_id=app.id
    )
    app.agent_task_id = task.id
    db.commit()
    background_tasks.add_task(application_service.submit_application_by_email, app.id, task.id)
    return _to_out(app, db)


@router.post("/{app_id}/status", response_model=ApplicationOut)
def update_status(
    app_id: int,
    data: ApplicationStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.get(Application, app_id)
    if app is None or app.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    try:
        application_service.transition(db, app, data.status, operator="USER", comment=data.comment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_out(app, db)


@router.post("/{app_id}/platform-submit", response_model=ApplicationOut)
def submit_platform_application(
    app_id: int,
    background_tasks: BackgroundTasks,
    data: PlatformSubmitRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """在已登录平台浏览器中自动投递；验证码/登录失效时可恢复。"""
    data = data or PlatformSubmitRequest()
    app = db.get(Application, app_id)
    if app is None or app.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    job = db.get(Job, app.job_id)
    visible = (
        db.query(UserJob)
        .filter(UserJob.user_id == current_user.id, UserJob.job_id == app.job_id)
        .first()
    )
    from app.services.application_agent import platform_apply_supported

    if job is None or visible is None or not platform_apply_supported(job.source):
        raise HTTPException(status_code=400, detail="当前岗位平台暂不支持自动投递")

    task = None
    if data.resume:
        task = db.get(AgentTask, app.agent_task_id) if app.agent_task_id else None
        if task is None or task.user_id != current_user.id or task.status != "WAITING_USER":
            raise HTTPException(status_code=400, detail="没有可恢复的人工接管任务")
    else:
        if app.status not in ("PENDING", "FAILED"):
            raise HTTPException(status_code=400, detail=f"当前状态 {app.status} 不可自动投递")
        task = create_task(
            db, current_user.id, "JOB_APPLY", initial_status="QUEUED",
            application_id=app.id, platform=job.source,
        )
        app.agent_task_id = task.id
        app.channel = "PLATFORM"
        app.platform = job.source
        db.commit()
    from app.services.application_agent import submit_platform_application as run_platform_submit

    background_tasks.add_task(run_platform_submit, app.id, task.id, data.message)
    return _to_out(app, db)
