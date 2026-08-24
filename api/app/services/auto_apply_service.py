"""推荐结果驱动的自动批量投递服务。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
import logging
import re
import time

from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.application import Application, ApplicationEvent
from app.models.auto_apply import AutoApplyBatch, AutoApplyBatchItem
from app.models.company import Company
from app.models.job import Job
from app.models.match_result import MatchResult
from app.models.profile import CandidateProfile
from app.models.resume import Resume
from app.models.user_job import UserJob
from app.schemas.auto_apply import (
    AutoApplyBatchCreate,
    AutoApplyBatchItemOut,
    AutoApplyBatchOut,
    AutoApplyCandidateOut,
    AutoApplyPreviewOut,
    AutoApplyRules,
)
from app.services import agent_service, application_agent, application_service

ACTIVE_BATCH_STATUSES = {"QUEUED", "RUNNING", "WAITING_USER", "CANCEL_REQUESTED"}
TERMINAL_ITEM_STATUSES = {"SUCCESS", "FAILED", "SKIPPED", "CANCELLED"}
logger = logging.getLogger(__name__)


@dataclass
class EligibleCandidate:
    job: Job
    match: MatchResult
    company_name: str | None


@dataclass
class GeneratedContactMessage:
    content: str | None
    source: str
    model_name: str | None = None
    generation_error: str | None = None


def current_profile(db: Session, user_id: int) -> CandidateProfile | None:
    return (
        db.query(CandidateProfile)
        .filter(CandidateProfile.user_id == user_id, CandidateProfile.is_current.is_(True))
        .first()
    )


def validate_resume(db: Session, user_id: int, resume_id: int) -> Resume:
    resume = db.get(Resume, resume_id)
    if resume is None or resume.user_id != user_id:
        raise ValueError("所选简历不存在")
    return resume


def evaluate_candidates(
    db: Session,
    user_id: int,
    profile_id: int,
    rules: AutoApplyRules,
) -> tuple[list[EligibleCandidate], Counter]:
    """按用户可见范围和投递安全规则筛选，并返回按匹配分排序的候选。"""
    job_ids = rules.job_ids
    owned_rows = (
        db.query(Job, UserJob)
        .join(UserJob, UserJob.job_id == Job.id)
        .filter(UserJob.user_id == user_id, Job.id.in_(job_ids))
        .all()
    )
    owned = {job.id: (job, relation) for job, relation in owned_rows}
    matches = {
        match.job_id: match
        for match in (
            db.query(MatchResult)
            .filter(
                MatchResult.user_id == user_id,
                MatchResult.profile_id == profile_id,
                MatchResult.job_id.in_(job_ids),
            )
            .all()
        )
    }
    applied_job_ids = {
        row[0]
        for row in (
            db.query(Application.job_id)
            .filter(Application.user_id == user_id, Application.job_id.in_(job_ids))
            .all()
        )
    }
    company_ids = {
        job.company_id
        for job, _relation in owned.values()
        if job.company_id is not None
    }
    companies = {
        company.id: company.name
        for company in db.query(Company).filter(Company.id.in_(company_ids)).all()
    } if company_ids else {}

    excluded: Counter = Counter()
    eligible: list[EligibleCandidate] = []
    for job_id in job_ids:
        owned_row = owned.get(job_id)
        if owned_row is None:
            excluded["unavailable"] += 1
            continue
        job, relation = owned_row
        if (
            not relation.is_active
            or not job.is_active
            or job.status in ("CLOSED", "EXPIRED", "OFFLINE")
        ):
            excluded["unavailable"] += 1
            continue
        if job_id in applied_job_ids:
            excluded["already_applied"] += 1
            continue
        if not application_agent.platform_apply_supported(job.source):
            excluded["unsupported_platform"] += 1
            continue
        if not job.source_url:
            excluded["missing_source_url"] += 1
            continue
        match = matches.get(job_id)
        if match is None or match.status != "SUCCESS" or match.match_score is None:
            excluded["no_match"] += 1
            continue
        if rules.exclude_hard_fail and match.hard_fail:
            excluded["hard_fail"] += 1
            continue
        if float(match.match_score) < rules.min_score:
            excluded["below_score"] += 1
            continue
        eligible.append(
            EligibleCandidate(
                job=job,
                match=match,
                company_name=companies.get(job.company_id),
            )
        )

    eligible.sort(
        key=lambda candidate: (
            -float(candidate.match.match_score or 0),
            -candidate.job.id,
        )
    )
    return eligible, excluded


def _clean_model_message(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    message = value.strip()
    message = re.sub(r"^```(?:text|markdown)?\s*|\s*```$", "", message, flags=re.I)
    message = re.sub(r"^(?:沟通文案|首条消息|消息|文案)\s*[:：]\s*", "", message)
    message = message.strip().strip('"\'“”')
    message = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "", message)
    message = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "", message)
    message = re.sub(r"\s+", " ", message).strip()
    return message[:500] or None


def _fallback_contact_message(
    template: str | None,
    profile: CandidateProfile,
    candidate: EligibleCandidate,
) -> GeneratedContactMessage:
    rendered = _render_message(
        template,
        profile,
        candidate.job,
        candidate.company_name,
    )
    if rendered:
        return GeneratedContactMessage(content=rendered, source="TEMPLATE")
    return GeneratedContactMessage(
        content=application_agent.build_contact_message(None, candidate.job, profile),
        source="DEFAULT",
    )


def generate_contact_messages(
    user_id: int,
    profile: CandidateProfile,
    candidates: list[EligibleCandidate],
    template: str | None,
) -> dict[int, GeneratedContactMessage]:
    """一次模型调用生成逐岗位文案；任一缺失项均使用可审查的确定性文案降级。"""
    fallbacks = {
        candidate.job.id: _fallback_contact_message(template, profile, candidate)
        for candidate in candidates
    }
    if not candidates:
        return fallbacks

    from app.agents.llm import llm_service

    try:
        model_name = llm_service.active_model(user_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取自动投递文案模型失败(user_id=%s): %s", user_id, exc)
        model_name = None
    if not model_name:
        for message in fallbacks.values():
            message.generation_error = "未配置可用模型，已使用降级文案；请到模型服务添加并启用配置"
        return fallbacks

    profile_payload = {
        "name": profile.name,
        "target_title": profile.title,
        "city": profile.city,
        "years_of_experience": profile.years_of_experience,
        "education": profile.education_level,
        "major": profile.major,
        "skills": [skill.name for skill in (profile.skills or []) if skill.name][:20],
        "summary": (profile.summary or "")[:500],
    }
    jobs_payload = []
    for candidate in candidates:
        fallback = fallbacks[candidate.job.id].content
        jobs_payload.append(
            {
                "job_id": candidate.job.id,
                "title": candidate.job.title,
                "company": candidate.company_name,
                "city": candidate.job.city,
                "experience": candidate.job.experience,
                "education": candidate.job.education,
                "tags": (candidate.job.tags or "")[:300],
                "requirements": (
                    candidate.job.requirements
                    or candidate.job.responsibilities
                    or candidate.job.description
                    or ""
                )[:900],
                "reference_message": fallback,
            }
        )
    prompt = (
        "你是求职沟通文案助手。请根据候选人真实信息和每个岗位要求，分别生成 BOSS 直聘首条沟通消息。\n"
        "要求：每条 60-180 个中文字符；自然、具体、礼貌；优先突出与岗位最相关的 1-2 项技能或经历；"
        "不得编造候选人未提供的经历、成果、公司或年限；不得包含电话、邮箱等敏感信息；"
        "不要使用 Markdown、标题或占位符。reference_message 仅用于语气参考。\n"
        "只返回 JSON 对象，格式为 {\"messages\":[{\"job_id\":1,\"content\":\"...\"}]}。\n"
        f"候选人：{json.dumps(profile_payload, ensure_ascii=False)}\n"
        f"岗位：{json.dumps(jobs_payload, ensure_ascii=False)}"
    )
    result = llm_service.chat_json(
        [{"role": "user", "content": prompt}],
        temperature=0.35,
        user_id=user_id,
    )
    if not isinstance(result, dict) or not isinstance(result.get("messages"), list):
        for message in fallbacks.values():
            message.generation_error = "模型生成失败，已使用降级文案；请到模型服务测试连接后重试"
        return fallbacks

    generated: dict[int, str] = {}
    valid_job_ids = set(fallbacks)
    for item in result["messages"]:
        if not isinstance(item, dict):
            continue
        try:
            job_id = int(item.get("job_id"))
        except (TypeError, ValueError):
            continue
        if job_id not in valid_job_ids or job_id in generated:
            continue
        content = _clean_model_message(item.get("content"))
        if content:
            generated[job_id] = content

    messages: dict[int, GeneratedContactMessage] = {}
    for job_id, fallback in fallbacks.items():
        content = generated.get(job_id)
        if content:
            messages[job_id] = GeneratedContactMessage(
                content=content,
                source="AI",
                model_name=model_name,
            )
        else:
            fallback.generation_error = "模型遗漏了该岗位，已使用降级文案"
            messages[job_id] = fallback
    return messages


def preview_batch(
    db: Session,
    user_id: int,
    rules: AutoApplyRules,
) -> AutoApplyPreviewOut:
    profile = current_profile(db, user_id)
    if profile is None:
        raise ValueError("请先建立当前求职画像")
    eligible, excluded = evaluate_candidates(db, user_id, profile.id, rules)
    selected = eligible[: rules.batch_size]
    message_candidates = [
        candidate
        for candidate in selected
        if application_agent.platform_sends_contact_message(candidate.job.source)
    ]
    messages = generate_contact_messages(
        user_id, profile, message_candidates, rules.message_template
    )
    return AutoApplyPreviewOut(
        requested_count=len(rules.job_ids),
        eligible_count=len(eligible),
        selected_count=len(selected),
        excluded_counts=dict(excluded),
        estimated_seconds=max(0, len(selected) - 1) * rules.interval_seconds,
        items=[
            AutoApplyCandidateOut(
                job_id=candidate.job.id,
                platform=candidate.job.source,
                title=candidate.job.title,
                company_name=candidate.company_name,
                match_score=float(candidate.match.match_score),
                recommend_level=candidate.match.recommend_level,
                contact_message=(
                    messages[candidate.job.id].content
                    if candidate.job.id in messages
                    else None
                ),
                message_source=(
                    messages[candidate.job.id].source
                    if candidate.job.id in messages
                    else "NOT_APPLICABLE"
                ),
                message_model=(
                    messages[candidate.job.id].model_name
                    if candidate.job.id in messages
                    else None
                ),
                generation_error=(
                    messages[candidate.job.id].generation_error
                    if candidate.job.id in messages
                    else None
                ),
            )
            for candidate in selected
        ],
    )


def create_batch(
    db: Session,
    user_id: int,
    data: AutoApplyBatchCreate,
) -> AutoApplyBatch:
    profile = current_profile(db, user_id)
    if profile is None:
        raise ValueError("请先建立当前求职画像")
    validate_resume(db, user_id, data.resume_id)
    active = (
        db.query(AutoApplyBatch)
        .filter(
            AutoApplyBatch.user_id == user_id,
            AutoApplyBatch.status.in_(ACTIVE_BATCH_STATUSES),
        )
        .first()
    )
    if active:
        raise ValueError(f"已有进行中的自动投递批次（#{active.id}）")

    eligible, _excluded = evaluate_candidates(db, user_id, profile.id, data)
    selected = eligible[: data.batch_size]
    if not selected:
        raise ValueError("没有符合当前规则且未投递过的支持平台岗位")

    provided_messages = {message.job_id: message for message in data.messages}
    message_job_ids = {
        candidate.job.id
        for candidate in selected
        if application_agent.platform_sends_contact_message(candidate.job.source)
    }
    if provided_messages and set(provided_messages) != message_job_ids:
        raise ValueError("预览岗位或沟通文案已发生变化，请重新预览后再开始")

    batch = AutoApplyBatch(
        user_id=user_id,
        profile_id=profile.id,
        resume_id=data.resume_id,
        status="QUEUED",
        min_score=data.min_score,
        exclude_hard_fail=data.exclude_hard_fail,
        batch_size=data.batch_size,
        interval_seconds=data.interval_seconds,
        message_template=(data.message_template or "").strip() or None,
        total_count=len(selected),
    )
    db.add(batch)
    db.flush()
    for index, candidate in enumerate(selected):
        provided = provided_messages.get(candidate.job.id)
        requires_message = application_agent.platform_sends_contact_message(
            candidate.job.source
        )
        if not requires_message:
            contact_message = None
            message_source = "NOT_APPLICABLE"
            message_model = None
            message_edited = False
            generation_error = None
        elif provided:
            contact_message = provided.contact_message
            message_source = provided.message_source
            message_model = provided.message_model
            message_edited = provided.message_edited
            generation_error = provided.generation_error
        else:
            fallback = _fallback_contact_message(data.message_template, profile, candidate)
            contact_message = fallback.content
            message_source = fallback.source
            message_model = None
            message_edited = False
            generation_error = "未提交预览文案，已使用降级文案"
        db.add(
            AutoApplyBatchItem(
                batch_id=batch.id,
                job_id=candidate.job.id,
                status="PENDING",
                match_score=candidate.match.match_score,
                recommend_level=candidate.match.recommend_level,
                contact_message=contact_message,
                message_source=message_source,
                message_model=message_model,
                message_edited=message_edited,
                message_generation_error=generation_error,
                sort_order=index,
            )
        )
    db.commit()
    db.refresh(batch)
    return batch


def batch_to_out(db: Session, batch: AutoApplyBatch) -> AutoApplyBatchOut:
    job_ids = [item.job_id for item in batch.items]
    jobs = {
        job.id: job
        for job in db.query(Job).filter(Job.id.in_(job_ids)).all()
    } if job_ids else {}
    company_ids = {job.company_id for job in jobs.values() if job.company_id}
    companies = {
        company.id: company.name
        for company in db.query(Company).filter(Company.id.in_(company_ids)).all()
    } if company_ids else {}

    out = AutoApplyBatchOut.model_validate(batch)
    out.current_job_title = (
        jobs[batch.current_job_id].title
        if batch.current_job_id in jobs
        else None
    )
    out.items = []
    for item in batch.items:
        item_out = AutoApplyBatchItemOut.model_validate(item)
        job = jobs.get(item.job_id)
        item_out.platform = job.source if job else None
        item_out.job_title = job.title if job else None
        item_out.company_name = companies.get(job.company_id) if job else None
        out.items.append(item_out)
    return out


def get_owned_batch(
    db: Session, batch_id: int, user_id: int
) -> AutoApplyBatch | None:
    return (
        db.query(AutoApplyBatch)
        .filter(AutoApplyBatch.id == batch_id, AutoApplyBatch.user_id == user_id)
        .first()
    )


def latest_batch(db: Session, user_id: int) -> AutoApplyBatch | None:
    return (
        db.query(AutoApplyBatch)
        .filter(AutoApplyBatch.user_id == user_id)
        .order_by(AutoApplyBatch.id.desc())
        .first()
    )


def _sync_counts(batch: AutoApplyBatch) -> None:
    statuses = [item.status for item in batch.items]
    batch.success_count = statuses.count("SUCCESS")
    batch.failed_count = statuses.count("FAILED")
    batch.skipped_count = statuses.count("SKIPPED")
    batch.cancelled_count = statuses.count("CANCELLED")
    batch.processed_count = sum(status in TERMINAL_ITEM_STATUSES for status in statuses)


def _render_message(
    template: str | None,
    profile: CandidateProfile | None,
    job: Job,
    company_name: str | None,
) -> str | None:
    if not template:
        return None
    values = {
        "{candidate_name}": (profile.name if profile else None) or "求职者",
        "{job_title}": job.title or "该岗位",
        "{company_name}": company_name or "贵公司",
    }
    message = template
    for token, value in values.items():
        message = message.replace(token, value)
    return message.strip()[:500] or None


def _prepare_application(
    db: Session,
    batch: AutoApplyBatch,
    item: AutoApplyBatchItem,
) -> tuple[int, int, str | None] | None:
    existing = (
        db.query(Application)
        .filter(
            Application.user_id == batch.user_id,
            Application.job_id == item.job_id,
        )
        .first()
    )
    if existing and item.application_id is None:
        item.status = "SKIPPED"
        item.error_message = "该岗位已有投递记录，已跳过"
        item.finished_at = datetime.now()
        _sync_counts(batch)
        db.commit()
        return None

    job = db.get(Job, item.job_id)
    if (
        job is None
        or not application_agent.platform_apply_supported(job.source)
        or not job.source_url
    ):
        item.status = "SKIPPED"
        item.error_message = "岗位已不可用或不再支持自动投递"
        item.finished_at = datetime.now()
        _sync_counts(batch)
        db.commit()
        return None

    app = existing
    if app is None:
        app = Application(
            user_id=batch.user_id,
            job_id=item.job_id,
            resume_id=batch.resume_id,
            status="PENDING",
            channel="PLATFORM",
            platform=job.source,
            note=f"自动投递批次 #{batch.id}",
        )
        db.add(app)
        db.flush()
        db.add(
            ApplicationEvent(
                application_id=app.id,
                from_status=None,
                to_status="PENDING",
                operator="AGENT",
                comment=f"由自动投递批次 #{batch.id} 创建",
            )
        )
        db.commit()
    task = db.get(AgentTask, app.agent_task_id) if app.agent_task_id else None
    if task is None:
        task = agent_service.create_task(
            db,
            batch.user_id,
            "JOB_APPLY",
            initial_status="QUEUED",
            application_id=app.id,
            platform=job.source,
            auto_apply_batch_id=batch.id,
            auto_apply_item_id=item.id,
        )
        app.agent_task_id = task.id
    item.application_id = app.id
    item.status = "RUNNING"
    item.error_message = None
    item.started_at = item.started_at or datetime.now()
    message = (item.contact_message or "").strip()[:500] or None
    if application_agent.platform_sends_contact_message(job.source) and not message:
        # 兼容升级前已创建但尚未执行的批次；这里只做确定性降级，绝不在发送阶段调用模型。
        profile = db.get(CandidateProfile, batch.profile_id)
        company = db.get(Company, job.company_id) if job.company_id else None
        message = _render_message(
            batch.message_template,
            profile,
            job,
            company.name if company else None,
        ) or application_agent.build_contact_message(None, job, profile)
        item.contact_message = message
        item.message_source = "TEMPLATE" if batch.message_template else "DEFAULT"
        item.message_edited = False
        item.message_generation_error = "历史批次未保存预览文案，发送前已使用降级文案"
    elif not application_agent.platform_sends_contact_message(job.source):
        item.contact_message = None
        item.message_source = "NOT_APPLICABLE"
        item.message_model = None
        item.message_edited = False
        item.message_generation_error = None
    db.commit()
    return app.id, task.id, message


def _record_application_result(batch_id: int, item_id: int) -> str:
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        item = db.get(AutoApplyBatchItem, item_id)
        if batch is None or item is None:
            return "FAILED"
        app = db.get(Application, item.application_id) if item.application_id else None
        task = db.get(AgentTask, app.agent_task_id) if app and app.agent_task_id else None
        if task and task.status == "WAITING_USER":
            item.status = "WAITING_USER"
            item.error_message = (
                task.user_message
                or task.error_message
                or (app.note if app else None)
                or "需要人工处理浏览器"
            )
            if batch.status == "CANCEL_REQUESTED":
                _cancel_batch_now(db, batch)
                return "CANCELLED"
            batch.status = "WAITING_USER"
            batch.error_message = item.error_message
            db.commit()
            return "WAITING_USER"
        if task and task.status == "SUCCESS" and app and app.status == "SUBMITTED":
            item.status = "SUCCESS"
            item.error_message = None
        else:
            item.status = "FAILED"
            item.error_message = (
                (task.error_message if task else None)
                or (app.note if app else None)
                or "平台投递未成功"
            )[:500]
        item.finished_at = datetime.now()
        batch.error_message = item.error_message if item.status == "FAILED" else None
        _sync_counts(batch)
        db.commit()
        return item.status
    finally:
        db.close()


def _finish_batch(db: Session, batch: AutoApplyBatch) -> None:
    _sync_counts(batch)
    if batch.success_count == batch.total_count:
        batch.status = "COMPLETED"
        batch.error_message = None
    elif batch.success_count > 0:
        batch.status = "PARTIAL"
        batch.error_message = "部分岗位投递失败或被跳过"
    else:
        batch.status = "FAILED"
        batch.error_message = batch.error_message or "本批岗位均未投递成功"
    batch.current_job_id = None
    batch.finished_at = datetime.now()
    db.commit()


def _cancel_batch_now(db: Session, batch: AutoApplyBatch) -> None:
    for item in batch.items:
        if item.status not in TERMINAL_ITEM_STATUSES:
            if item.status == "WAITING_USER" and item.application_id:
                app = db.get(Application, item.application_id)
                if app and app.status in {"SUBMITTING", "WAITING_USER"}:
                    if app.status == "WAITING_USER":
                        app.waiting_reason = None
                    application_service.transition(
                        db,
                        app,
                        "FAILED",
                        operator="USER",
                        comment="用户取消自动投递批次",
                    )
                task = db.get(AgentTask, app.agent_task_id) if app and app.agent_task_id else None
                if task and task.status == "WAITING_USER":
                    agent_service.set_status(db, task, "FAILED", error="用户取消自动投递批次")
            item.status = "CANCELLED"
            item.error_message = "用户取消批次"
            item.finished_at = datetime.now()
    _sync_counts(batch)
    batch.status = "CANCELLED"
    batch.current_job_id = None
    batch.error_message = "用户已停止自动投递"
    batch.finished_at = datetime.now()
    db.commit()


def request_cancel(db: Session, batch: AutoApplyBatch) -> AutoApplyBatch:
    if batch.status not in ACTIVE_BATCH_STATUSES:
        raise ValueError("当前批次已经结束，无法停止")
    if batch.status in {"QUEUED", "WAITING_USER"}:
        _cancel_batch_now(db, batch)
    else:
        batch.status = "CANCEL_REQUESTED"
        batch.error_message = "正在等待当前岗位处理结束后停止"
        db.commit()
    db.refresh(batch)
    return batch


def queue_resume(db: Session, batch: AutoApplyBatch) -> AutoApplyBatch:
    if batch.status != "WAITING_USER":
        raise ValueError("当前批次不需要人工恢复")
    waiting = next((item for item in batch.items if item.status == "WAITING_USER"), None)
    if waiting is None or waiting.application_id is None:
        raise ValueError("没有可恢复的投递岗位")
    app = db.get(Application, waiting.application_id)
    task = db.get(AgentTask, app.agent_task_id) if app and app.agent_task_id else None
    if task is None or task.status != "WAITING_USER":
        raise ValueError("对应的投递任务已不可恢复")
    batch.status = "QUEUED"
    batch.error_message = None
    db.commit()
    db.refresh(batch)
    return batch


def _wait_until_next(batch_id: int, seconds: int) -> bool:
    """等待下一岗位；返回 True 表示期间收到取消请求。"""
    from app.core.database import SessionLocal

    for _ in range(seconds):
        time.sleep(1)
        db = SessionLocal()
        try:
            batch = db.get(AutoApplyBatch, batch_id)
            if batch is None or batch.status == "CANCEL_REQUESTED":
                return True
        finally:
            db.close()
    return False


def recover_interrupted_batches(db: Session) -> int:
    """启动时终结进程重启打断的批次，避免永久占用“进行中”状态。

    WAITING_USER 可以安全等待用户继续，因此不在恢复范围内。对 RUNNING 项不自动
    重试，防止平台已发送而本地尚未来得及记账时产生重复沟通。
    """
    batches = (
        db.query(AutoApplyBatch)
        .filter(AutoApplyBatch.status.in_(["QUEUED", "RUNNING", "CANCEL_REQUESTED"]))
        .all()
    )
    for batch in batches:
        for item in batch.items:
            if item.status == "RUNNING":
                item.status = "FAILED"
                item.error_message = "服务重启导致执行中断，请到平台人工核验后再处理"
                item.finished_at = datetime.now()
                app = db.get(Application, item.application_id) if item.application_id else None
                if app and app.status == "SUBMITTING":
                    app.status = "FAILED"
                    app.error_message = "服务重启导致自动投递中断，请人工核验平台是否已发送"
                    app.note = "自动投递因服务重启中断，请人工核验平台是否已发送"
                    db.add(
                        ApplicationEvent(
                            application_id=app.id,
                            from_status="SUBMITTING",
                            to_status="FAILED",
                            operator="SYSTEM",
                            comment="服务重启中断，未自动重试以避免重复投递",
                        )
                    )
                task = db.get(AgentTask, app.agent_task_id) if app and app.agent_task_id else None
                if task and task.status in {"QUEUED", "RUNNING"}:
                    task.status = "FAILED"
                    task.error_message = "服务重启导致自动投递中断"
                    task.finished_at = datetime.now()
        _sync_counts(batch)
        batch.status = "FAILED"
        batch.current_job_id = None
        batch.error_message = "服务重启导致批次中断；可能已发送的岗位不会自动重试"
        batch.finished_at = datetime.now()
    if batches:
        db.commit()
        logger.warning("已终结 %s 个因服务重启中断的自动投递批次", len(batches))
    return len(batches)


def run_batch(batch_id: int) -> None:
    """顺序执行一个批次。该函数由 FastAPI BackgroundTasks 在线程池中运行。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        claimed = (
            db.query(AutoApplyBatch)
            .filter(AutoApplyBatch.id == batch_id, AutoApplyBatch.status == "QUEUED")
            .update({AutoApplyBatch.status: "RUNNING"}, synchronize_session=False)
        )
        db.commit()
        if claimed != 1:
            return
        batch = db.get(AutoApplyBatch, batch_id)
        batch.started_at = batch.started_at or datetime.now()
        batch.finished_at = None
        db.commit()
    finally:
        db.close()

    try:
        while True:
            db = SessionLocal()
            try:
                batch = db.get(AutoApplyBatch, batch_id)
                if batch is None:
                    return
                if batch.status == "CANCEL_REQUESTED":
                    _cancel_batch_now(db, batch)
                    return
                item = next(
                    (row for row in batch.items if row.status == "WAITING_USER"),
                    None,
                ) or next(
                    (row for row in batch.items if row.status == "PENDING"),
                    None,
                )
                if item is None:
                    _finish_batch(db, batch)
                    return
                batch.current_job_id = item.job_id
                batch.status = "RUNNING"
                prepared = _prepare_application(db, batch, item)
                item_id = item.id
                interval_seconds = batch.interval_seconds
            finally:
                db.close()

            if prepared is None:
                continue
            app_id, task_id, message = prepared
            application_agent.submit_platform_application(app_id, task_id, message)
            result = _record_application_result(batch_id, item_id)
            if result in {"WAITING_USER", "CANCELLED"}:
                return

            db = SessionLocal()
            try:
                batch = db.get(AutoApplyBatch, batch_id)
                has_next = batch and any(
                    item.status == "PENDING" for item in batch.items
                )
            finally:
                db.close()
            if has_next and _wait_until_next(batch_id, interval_seconds):
                continue
    except Exception as exc:  # noqa: BLE001
        logger.exception("自动投递批次执行异常 batch_id=%s", batch_id)
        db = SessionLocal()
        try:
            batch = db.get(AutoApplyBatch, batch_id)
            if batch:
                running = next(
                    (item for item in batch.items if item.status == "RUNNING"), None
                )
                if running:
                    running.status = "FAILED"
                    running.error_message = str(exc)[:500]
                    running.finished_at = datetime.now()
                _sync_counts(batch)
                batch.status = "FAILED"
                batch.error_message = str(exc)[:500]
                batch.current_job_id = None
                batch.finished_at = datetime.now()
                db.commit()
        finally:
            db.close()
