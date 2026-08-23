"""岗位 API 输出组装，集中处理用户态字段和文本规范化。"""
import json

from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.company import Company
from app.models.favorite import Favorite
from app.models.job import Job
from app.models.match_result import MatchResult
from app.schemas.job import JobOut, MatchOut
from app.services.job_text import format_job_text


def job_to_out(
    job: Job,
    db: Session,
    user_id: int,
    include_match: bool = True,
    profile_id: int | None = None,
) -> JobOut:
    out = JobOut.model_validate(job)
    if job.company_id:
        company = db.get(Company, job.company_id)
        out.company_name = company.name if company else None
        if company and not out.industry:
            out.industry = company.industry
    try:
        out.tags = json.loads(job.tags or "[]")
    except (json.JSONDecodeError, TypeError):
        out.tags = []
    out.description = format_job_text(job.description) or job.description
    out.is_favorite = (
        db.query(Favorite)
        .filter(Favorite.user_id == user_id, Favorite.job_id == job.id)
        .first()
        is not None
    )
    out.is_applied = (
        db.query(Application)
        .filter(Application.user_id == user_id, Application.job_id == job.id)
        .first()
        is not None
    )
    if include_match and profile_id:
        match = (
            db.query(MatchResult)
            .filter(MatchResult.profile_id == profile_id, MatchResult.job_id == job.id)
            .first()
        )
        if match:
            out.match = MatchOut.model_validate(match)
    return out
