"""岗位采集导入服务：多平台 Adapter → 公司/岗位落库 → 跨源去重。"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.collectors.registry import get_adapter
from app.models.company import Company
from app.models.job import Job
from app.models.job_source import JobSource
from app.models.preference import Preference
from app.models.profile import CandidateProfile
from app.models.user_job import UserJob
from app.services.recommendation_service import compute_match
from app.services.job_text import format_job_text

logger = logging.getLogger(__name__)


def _norm_text(value: str | None) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"[\s\-_/（）()【】\[\]·•\.]+", "", text)
    for suffix in ("股份有限公司", "有限责任公司", "科技有限公司", "有限公司", "集团", "控股"):
        text = text.replace(suffix, "")
    return text


def _salary_bucket(value) -> str:
    """把月薪（元）规整为整数 K（如 20000 → '20K'），用于跨平台薪资归一化。"""
    if not value:
        return "?"
    try:
        k = int(float(value) / 1000.0)
    except (TypeError, ValueError):
        return "?"
    return f"{k}K"


def _norm_salary(job: dict) -> str:
    """归一化薪资：优先用解析后的 min/max，缺失时回退解析 salary_text。"""
    lo = job.get("salary_min")
    hi = job.get("salary_max")
    if lo is None and hi is None:
        text = (job.get("salary_text") or "").strip()
        if not text:
            return "?"
        unit = 10000 if ("万" in text and "元" not in text) else 1
        nums = [float(n) for n in re.findall(r"[\d.]+", text)]
        if not nums:
            return "?"
        lo = nums[0] * unit
        hi = nums[1] * unit if len(nums) >= 2 else lo
    return f"{_salary_bucket(lo)}-{_salary_bucket(hi)}"


def _norm_experience(value: str | None) -> str:
    """归一化经验年限区间：'3-5年' → 3-5；'3年以上' → 3-；'经验不限' → any。"""
    text = (value or "").strip().lower()
    if not text or "不限" in text or "应届" in text and "年" not in text:
        return "any"
    years = [float(n) for n in re.findall(r"[\d.]+", text)]
    if not years:
        return "unknown"
    lo = int(years[0])
    hi = int(years[-1]) if len(years) > 1 else lo
    return f"{lo}-{hi}"


def _dedup_hash(job: dict) -> str:
    """跨平台去重键：公司 + 职位 + 城市 + 归一化薪资 + 经验区间。

    薪资/经验都做格式归一化，因此 '20-30K' 与 '2-3万/月'、'3-5年' 与
    '3到5年' 会被识别为同一岗位；不同薪资区间的同职位保留为不同岗位。
    """
    raw = "|".join([
        _norm_text(job.get("company_name")),
        _norm_text(job.get("title")),
        _norm_text(job.get("city")),
        _norm_salary(job),
        _norm_experience(job.get("experience")),
    ])
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _json_list(value) -> list:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def resolve_search_query(db: Session, user_id: int, data) -> dict:
    """关键词/城市/薪资：请求显式值优先，否则由 Job Search Agent 补全。"""
    from app.agents.job_search_agent import job_search_agent

    keyword = (getattr(data, "keyword", None) or "").strip()
    city = (getattr(data, "city", None) or "").strip()
    salary_min = getattr(data, "salary_min", None)
    salary_max = getattr(data, "salary_max", None)
    use_profile = bool(getattr(data, "use_profile", True))

    pref = db.query(Preference).filter(Preference.user_id == user_id).first()
    profile = (
        db.query(CandidateProfile)
        .filter(CandidateProfile.user_id == user_id, CandidateProfile.is_current.is_(True))
        .first()
    )

    if use_profile:
        if not keyword:
            positions = _json_list(pref.target_positions if pref else None)
            keywords = _json_list(pref.keywords if pref else None)
            # Join ALL target positions as search keyword (platforms treat space as OR)
            if positions:
                keyword = " ".join(positions)
            elif profile and profile.title:
                keyword = profile.title
            elif keywords:
                keyword = " ".join(keywords[:3])
            elif profile and profile.skills:
                keyword = profile.skills[0].name
        if not city:
            cities = _json_list(pref.cities if pref else None)
            city = (cities[0] if cities else "") or (profile.city if profile else "")
        if salary_min is None and pref:
            salary_min = pref.salary_min
        if salary_max is None and pref:
            salary_max = pref.salary_max

    profile_data = {
        "title": profile.title if profile else None,
        "city": profile.city if profile else None,
        "skills": [{"name": skill.name} for skill in (profile.skills if profile else [])],
    }
    preference_data = {
        "target_positions": pref.target_positions if pref else None,
        "keywords": pref.keywords if pref else None,
        "cities": pref.cities if pref else None,
        "salary_min": pref.salary_min if pref else None,
        "salary_max": pref.salary_max if pref else None,
    }
    plan = job_search_agent.plan(
        profile_data if use_profile else {},
        preference_data if use_profile else {},
        keyword=keyword or None,
        city=city or None,
        salary_min=salary_min,
        salary_max=salary_max,
        pages=getattr(data, "pages", 1),
    )
    return {
        **plan.as_dict(),
        "from_profile": use_profile,
    }


def _salary_overlap(job: dict, salary_min: int | None, salary_max: int | None) -> bool:
    if salary_min is None and salary_max is None:
        return True
    jmin = job.get("salary_min")
    jmax = job.get("salary_max")
    if jmin is None and jmax is None:
        return True
    if salary_min is not None and jmax is not None and jmax < salary_min:
        return False
    if salary_max is not None and jmin is not None and jmin > salary_max:
        return False
    return True


def _job_type_match(job: dict, pref_job_types: list | None) -> bool:
    if not pref_job_types:
        return True
    jt = (job.get("job_type") or "").strip()
    if not jt:
        return True
    return jt in pref_job_types


def _apply_company_info(company: Company, info: dict | None) -> None:
    if not info:
        return
    if info.get("industry") and not company.industry:
        company.industry = info["industry"]
    if info.get("scale") and not company.scale:
        company.scale = info["scale"]
    if info.get("company_type") and not company.company_type:
        company.company_type = info["company_type"]
    if info.get("address") and not company.address:
        company.address = info["address"]
    if info.get("registered_capital") and not company.registered_capital:
        company.registered_capital = info["registered_capital"]
    if info.get("social_insurance_count") and not company.social_insurance_count:
        company.social_insurance_count = info["social_insurance_count"]
    if info.get("website") and not company.website:
        company.website = info["website"]
    if info.get("logo_url") and not company.logo_url:
        company.logo_url = info["logo_url"]
    desc = info.get("description")
    if desc and (not company.description or "是一家" in (company.description or "") and len(company.description) < 40):
        company.description = desc[:800]


def _get_or_create_company(db: Session, name: str, info: dict | None) -> Company | None:
    if not name:
        return None
    company = db.query(Company).filter(Company.name == name).first()
    if company:
        _apply_company_info(company, info)
        return company
    info = info or {}
    company = Company(
        name=name,
        industry=info.get("industry"),
        company_type=info.get("company_type"),
        scale=info.get("scale"),
        address=info.get("address"),
        registered_capital=info.get("registered_capital"),
        social_insurance_count=info.get("social_insurance_count"),
        website=info.get("website"),
        description=info.get("description"),
        logo_url=info.get("logo_url"),
        profile_status="NOT_ANALYZED",
    )
    db.add(company)
    db.flush()
    return company


def _fill_job_row(row: Job, job: dict, company: Company | None) -> None:
    desc = format_job_text(job.get("description"))
    status = (job.get("status") or "ACTIVE").upper()
    if status not in ("ACTIVE", "CLOSED", "EXPIRED"):
        status = "ACTIVE"
    row.title = job["title"]
    row.company_id = company.id if company else None
    row.city = job.get("city")
    row.district = job.get("district")
    row.salary_min = job.get("salary_min")
    row.salary_max = job.get("salary_max")
    row.salary_text = job.get("salary_text")
    row.education = job.get("education")
    row.experience = job.get("experience")
    row.job_type = job.get("job_type")
    row.industry = job.get("industry")
    row.tags = _json_dumps(job.get("tags", [])) or row.tags
    if desc:
        row.description = desc
    row.publish_time = job.get("publish_time") or row.publish_time
    row.source_url = job.get("source_url")
    row.status = status
    row.is_active = status == "ACTIVE"
    row.raw_data = _json_dumps(job)
    row.updated_at = datetime.now()


def _upsert_user_job(db: Session, user_id: int, job: Job, source: JobSource) -> UserJob:
    """建立/刷新当前用户的岗位可见关系；岗位正文仍由 Job 主表复用。"""
    relation = (
        db.query(UserJob)
        .filter(UserJob.user_id == user_id, UserJob.job_id == job.id)
        .first()
    )
    if relation is None:
        relation = UserJob(user_id=user_id, job_id=job.id)
        db.add(relation)
    relation.job_source_id = source.id
    relation.is_active = bool(job.is_active)
    relation.status = job.status or ("ACTIVE" if job.is_active else "CLOSED")
    relation.last_seen_at = datetime.now()
    return relation


def _infer_closed_jobs(db: Session, source: JobSource, seen_source_ids: set[str]) -> int:
    """推断已下线岗位。

    范围：与当前采集任务同平台、同关键词、同城市的所有历史采集任务关联的 ACTIVE 岗位中，
    source_job_id 不在本次结果集里的，标记为 CLOSED。只推断有 job_source_id 的岗位，
    避免误伤用不同条件采集的岗位。
    """
    related_source_ids = [
        s.id
        for s in db.query(JobSource)
        .filter(
            JobSource.platform == source.platform,
            JobSource.keyword == source.keyword,
            JobSource.city == source.city,
        )
        .all()
    ]
    if not related_source_ids:
        return 0
    candidates = (
        db.query(UserJob)
        .join(Job, UserJob.job_id == Job.id)
        .filter(
            UserJob.user_id == source.user_id,
            UserJob.job_source_id.in_(related_source_ids),
            UserJob.is_active.is_(True),
            Job.source_job_id.notin_(list(seen_source_ids)),
        )
        .all()
    )
    count = 0
    for relation in candidates:
        relation.status = "CLOSED"
        relation.is_active = False
        relation.updated_at = datetime.now()
        count += 1
    if count:
        logger.info("BOSS/%s 推断下线 %s 条（关键词=%s 城市=%s）", source.platform, count, source.keyword, source.city)
    return count


def import_jobs_from_platform(job_source_id: int, task_id: int | None = None) -> dict:
    """执行一次采集导入（后台任务调用，独立 DB 会话）。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        from app.services import agent_service

        task = agent_service.get_task(db, task_id)
        if task:
            agent_service.set_status(db, task, "RUNNING", progress=5, message="开始采集岗位")
        result = _import(db, job_source_id)
        if task:
            task = agent_service.get_task(db, task.id)
            if task:
                if result.get("error"):
                    agent_service.set_status(
                        db, task, "FAILED", progress=100, error=result["error"]
                    )
                else:
                    agent_service.set_status(
                        db, task, "SUCCESS", progress=100, message="岗位采集完成"
                    )
        return result
    finally:
        db.close()


def _import(db: Session, job_source_id: int) -> dict:
    source = db.get(JobSource, job_source_id)
    if source is None:
        return {"error": "采集任务不存在"}
    source.status = "RUNNING"
    source.started_at = datetime.now()
    source.error_message = None
    db.commit()
    pref = db.query(Preference).filter(Preference.user_id == source.user_id).first()

    stats = {
        "total_found": 0,
        "imported": 0,
        "updated": 0,
        "closed": 0,
        "duplicated": 0,
        "skipped": 0,
        "filtered": 0,
    }
    try:
        adapter = get_adapter(source.platform)
        raw_jobs = adapter.search_jobs(
            keyword=source.keyword or "Java",
            city=source.city or "北京",
            page=1,
            page_size=30,
            pages=source.pages or 1,
            salary_min=source.salary_min,
            salary_max=source.salary_max,
        )
        stats["total_found"] = len(raw_jobs)

        # 本次采集到的 source_job_id 集合，用于推断已下线岗位
        seen_source_ids: set[str] = set()
        seen_job_ids: set[int] = set()
        existing_hashes = set()
        pref_job_types = _json_list(pref.job_types) if pref else []
        for job in raw_jobs:
            if not _salary_overlap(job, source.salary_min, source.salary_max):
                stats["filtered"] += 1
                continue
            if not _job_type_match(job, pref_job_types):
                stats["filtered"] += 1
                continue

            seen_source_ids.add(job["source_job_id"])
            company = _get_or_create_company(db, job["company_name"], job.get("company_info"))
            h = _dedup_hash(job)
            exists = (
                db.query(Job)
                .filter(
                    Job.source == job["source"],
                    Job.source_job_id == job["source_job_id"],
                )
                .first()
            )
            if exists:
                _fill_job_row(exists, job, company)
                exists.dedup_hash = h
                exists.job_source_id = source.id
                _upsert_user_job(db, source.user_id, exists, source)
                db.flush()
                seen_job_ids.add(exists.id)
                if exists.status == "CLOSED":
                    stats["closed"] += 1
                else:
                    stats["updated"] += 1
                continue

            dup = db.query(Job).filter(Job.dedup_hash == h).first()
            if dup is not None or h in existing_hashes:
                # 跨平台重复：仍覆盖更新已有记录的详情（若新数据更完整）
                if dup is not None and (job.get("description") or job.get("requirements")):
                    if not dup.description or len(dup.description or "") < len(job.get("description") or ""):
                        _fill_job_row(dup, job, company)
                        stats["updated"] += 1
                    else:
                        stats["duplicated"] += 1
                else:
                    stats["duplicated"] += 1
                if dup is not None:
                    _upsert_user_job(db, source.user_id, dup, source)
                    db.flush()
                    seen_job_ids.add(dup.id)
                existing_hashes.add(h)
                continue
            existing_hashes.add(h)

            new_job = Job(
                source=job["source"],
                source_job_id=job["source_job_id"],
                dedup_hash=h,
                job_source_id=source.id,
                is_duplicate=False,
            )
            _fill_job_row(new_job, job, company)
            db.add(new_job)
            db.flush()
            _upsert_user_job(db, source.user_id, new_job, source)
            seen_job_ids.add(new_job.id)
            if new_job.status == "CLOSED":
                stats["closed"] += 1
            else:
                stats["imported"] += 1

        db.commit()
        # 推断下线：同平台 + 同关键词 + 同城市的历史岗位，本次未再出现的标记 CLOSED
        if seen_source_ids and stats["imported"] + stats["updated"] > 0:
            stats["inferred_closed"] = _infer_closed_jobs(
                db, source, seen_source_ids
            )
        else:
            stats["inferred_closed"] = 0
        db.commit()
        source.total_found = stats["total_found"]
        source.imported_count = stats["imported"]
        source.status = "SUCCESS"
        source.finished_at = datetime.now()
        db.commit()

        # 自动匹配：对新导入的岗位跑规则引擎评分（不调 LLM，避免批量 API 开销）
        matched = _auto_match_imported(db, source.user_id, seen_job_ids)
        if matched:
            logger.info("自动匹配完成 %s: %s 条", source.platform, matched)

        logger.info("采集导入完成 %s: %s", source.platform, stats)
        return stats
    except Exception as exc:  # noqa: BLE001
        logger.exception("采集导入失败 job_source_id=%s", job_source_id)
        db.rollback()
        source = db.get(JobSource, job_source_id)
        if source:
            source.status = "FAILED"
            source.finished_at = datetime.now()
            source.error_message = str(exc)[:500]
            db.commit()
        stats["error"] = str(exc)
        return stats


def _auto_match_imported(db: Session, user_id: int, seen_job_ids: set[int]) -> int:
    """对本次导入的岗位自动跑规则引擎匹配（不调 LLM）。"""
    profile = (
        db.query(CandidateProfile)
        .filter(CandidateProfile.user_id == user_id, CandidateProfile.is_current.is_(True))
        .first()
    )
    if profile is None:
        return 0
    pref = db.query(Preference).filter(Preference.user_id == user_id).first()
    jobs = (
        db.query(Job)
        .join(UserJob, UserJob.job_id == Job.id)
        .filter(
            UserJob.user_id == user_id,
            UserJob.is_active.is_(True),
            Job.id.in_(list(seen_job_ids)),
            Job.is_active.is_(True),
        )
        .all()
    )
    count = 0
    for job in jobs:
        try:
            compute_match(db, user_id, profile, job, pref, skip_llm=True)
            count += 1
        except Exception:  # noqa: BLE001
            logger.warning("自动匹配失败 job_id=%s", job.id)
    return count


def _json_dumps(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return None
