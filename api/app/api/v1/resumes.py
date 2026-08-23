"""简历接口。"""
import shutil
import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.resume import Resume
from app.models.user import User
from app.schemas.resume import ResumeOut

router = APIRouter()
logger = logging.getLogger(__name__)

ALLOWED_TYPES = {".pdf", ".doc", ".docx", ".txt", ".png", ".jpg", ".jpeg"}


@router.post("", response_model=ResumeOut)
async def upload_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: {suffix}")
    user_dir = Path(settings.UPLOAD_DIR) / str(current_user.id)
    user_dir.mkdir(parents=True, exist_ok=True)

    import uuid

    stored_name = f"{uuid.uuid4().hex}{suffix}"
    dest = user_dir / stored_name
    with dest.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    resume = Resume(
        user_id=current_user.id,
        file_name=file.filename or stored_name,
        file_path=str(dest),
        file_type=suffix.lstrip("."),
        file_size=dest.stat().st_size,
        parse_status="PENDING",
    )
    db.add(resume)
    db.commit()
    db.refresh(resume)
    return resume


@router.get("", response_model=list[ResumeOut])
def list_resumes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(Resume)
        .filter(Resume.user_id == current_user.id)
        .order_by(Resume.created_at.desc())
        .all()
    )


@router.get("/{resume_id}", response_model=ResumeOut)
def get_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resume = db.get(Resume, resume_id)
    if resume is None or resume.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    return resume


@router.post("/{resume_id}/parse")
def parse_resume(
    resume_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """触发简历解析（后台异步）：提取文本 → Resume Agent → 生成结构化画像。"""
    from app.services.agent_service import create_task
    from app.services.resume_parse_service import run_resume_parse

    resume = db.get(Resume, resume_id)
    if resume is None or resume.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status == "PARSING":
        raise HTTPException(status_code=400, detail="简历正在解析中")
    task = create_task(
        db, current_user.id, "RESUME_PARSE", initial_status="QUEUED", resume_id=resume.id
    )
    resume.parse_status = "PARSING"
    db.commit()
    background_tasks.add_task(run_resume_parse, resume.id, task.id)
    return {"message": "简历解析任务已启动", "task_id": task.id, "parse_status": "PARSING"}


@router.post("/{resume_id}/activate", response_model=ResumeOut)
def activate_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """设置当前生效的简历（同时切换关联画像为 current）。"""
    resume = db.get(Resume, resume_id)
    if resume is None or resume.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status != "SUCCESS":
        raise HTTPException(status_code=400, detail="简历尚未解析成功，无法设为当前")
    # 取消其他简历的 active
    db.query(Resume).filter(Resume.user_id == current_user.id).update(
        {"is_active": False}, synchronize_session=False
    )
    resume.is_active = True
    # 切换关联画像为 current
    from app.models.profile import CandidateProfile

    profile = (
        db.query(CandidateProfile)
        .filter(CandidateProfile.resume_id == resume_id)
        .order_by(CandidateProfile.created_at.desc())
        .first()
    )
    if profile:
        db.query(CandidateProfile).filter(
            CandidateProfile.user_id == current_user.id
        ).update({"is_current": False}, synchronize_session=False)
        profile.is_current = True
        profile.status = "CONFIRMED"
    db.commit()
    db.refresh(resume)
    return resume


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resume = db.get(Resume, resume_id)
    if resume is None or resume.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status == "PARSING":
        raise HTTPException(status_code=409, detail="简历正在解析中，请解析完成后再删除")

    # 简历是画像/投递的来源记录，删除文件时保留这些业务历史，先解除外键引用。
    from app.models.application import Application
    from app.models.profile import CandidateProfile

    db.query(CandidateProfile).filter(CandidateProfile.resume_id == resume.id).update(
        {"resume_id": None}, synchronize_session=False
    )
    db.query(Application).filter(
        Application.user_id == current_user.id,
        Application.resume_id == resume.id,
    ).update({"resume_id": None}, synchronize_session=False)
    was_active = bool(resume.is_active)
    file_path = Path(resume.file_path)
    db.delete(resume)
    if was_active:
        replacement = (
            db.query(Resume)
            .filter(
                Resume.user_id == current_user.id,
                Resume.id != resume_id,
                Resume.parse_status == "SUCCESS",
            )
            .order_by(Resume.created_at.desc(), Resume.id.desc())
            .first()
        )
        if replacement:
            db.query(Resume).filter(Resume.user_id == current_user.id).update(
                {"is_active": False}, synchronize_session=False
            )
            replacement.is_active = True
    db.commit()
    try:
        file_path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("删除简历文件失败 path=%s: %s", file_path, exc)
    return {"message": "已删除"}
