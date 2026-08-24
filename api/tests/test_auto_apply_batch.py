"""自动批量投递顺序执行、失败继续、暂停恢复和取消测试。"""
from datetime import datetime
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    Application,
    AutoApplyBatch,
    CandidateProfile,
    Job,
    MatchResult,
    Resume,
    User,
    UserJob,
)
from app.models.agent_task import AgentTask
from app.schemas.auto_apply import AutoApplyBatchCreate
from app.services import auto_apply_service


def _batch_fixture(job_count=3, *, platforms=None):
    engine = create_engine("sqlite:///:memory:")
    factory = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    session = factory()
    user = User(username="batch-user", password_hash="x")
    session.add(user)
    session.flush()
    resume = Resume(
        user_id=user.id,
        file_name="resume.pdf",
        file_path="D:/resume.pdf",
        is_active=True,
    )
    profile = CandidateProfile(
        user_id=user.id,
        name="批量用户",
        title="后端工程师",
        is_current=True,
        status="CONFIRMED",
    )
    session.add_all([resume, profile])
    session.flush()
    jobs = []
    for index in range(job_count):
        platform = (platforms or ["zhipin"] * job_count)[index]
        job = Job(
            title=f"{platform} 岗位 {index + 1}",
            source=platform,
            source_job_id=f"batch-{index + 1}",
            source_url=f"https://example.test/batch-{index + 1}",
            status="ACTIVE",
            is_active=True,
        )
        session.add(job)
        session.flush()
        session.add(UserJob(user_id=user.id, job_id=job.id, is_active=True))
        session.add(
            MatchResult(
                user_id=user.id,
                profile_id=profile.id,
                job_id=job.id,
                match_score=95 - index,
                recommend_level="A",
                hard_fail=False,
                status="SUCCESS",
            )
        )
        jobs.append(job)
    session.commit()
    batch = auto_apply_service.create_batch(
        session,
        user.id,
        AutoApplyBatchCreate(
            job_ids=[job.id for job in jobs],
            resume_id=resume.id,
            min_score=80,
            batch_size=job_count,
            interval_seconds=10,
            message_template="您好，我想申请{company_name}的{job_title}",
        ),
    )
    batch_id = batch.id
    session.close()
    return factory, batch_id


def _mark_submit_result(factory, app_id, task_id, status, error=None):
    db = factory()
    try:
        app = db.get(Application, app_id)
        task = db.get(AgentTask, task_id)
        if status == "SUCCESS":
            app.status = "SUBMITTED"
            app.sent_at = datetime.now()
            task.status = "SUCCESS"
            task.progress = 100
        elif status == "WAITING_USER":
            app.status = "WAITING_USER"
            app.waiting_reason = "请完成验证码"
            app.note = "等待人工接管：请完成验证码"
            task.status = "WAITING_USER"
            task.user_message = "请完成验证码"
        else:
            app.status = "FAILED"
            app.note = error or "模拟失败"
            task.status = "FAILED"
            task.error_message = error or "模拟失败"
        db.commit()
    finally:
        db.close()


def test_batch_submits_jobs_sequentially_and_completes():
    factory, batch_id = _batch_fixture(3)
    calls = []

    def fake_submit(app_id, task_id, message):
        calls.append((app_id, message))
        _mark_submit_result(factory, app_id, task_id, "SUCCESS")

    with patch("app.core.database.SessionLocal", factory), patch.object(
        auto_apply_service.application_agent,
        "submit_platform_application",
        side_effect=fake_submit,
    ), patch.object(auto_apply_service, "_wait_until_next", return_value=False), patch.object(
        auto_apply_service,
        "generate_contact_messages",
        side_effect=AssertionError("发送阶段不应重新调用模型生成文案"),
    ):
        auto_apply_service.run_batch(batch_id)

    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        assert batch.status == "COMPLETED"
        assert batch.processed_count == 3
        assert batch.success_count == 3
        assert [item.status for item in batch.items] == ["SUCCESS"] * 3
        assert len(calls) == 3
        assert "zhipin 岗位 1" in calls[0][1]
    finally:
        db.close()


def test_batch_continues_after_single_job_failure():
    factory, batch_id = _batch_fixture(2)
    calls = []

    def fake_submit(app_id, task_id, _message):
        calls.append(app_id)
        if len(calls) == 1:
            _mark_submit_result(factory, app_id, task_id, "FAILED", "页面结构变化")
        else:
            _mark_submit_result(factory, app_id, task_id, "SUCCESS")

    with patch("app.core.database.SessionLocal", factory), patch.object(
        auto_apply_service.application_agent,
        "submit_platform_application",
        side_effect=fake_submit,
    ), patch.object(auto_apply_service, "_wait_until_next", return_value=False):
        auto_apply_service.run_batch(batch_id)

    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        assert batch.status == "PARTIAL"
        assert batch.success_count == 1
        assert batch.failed_count == 1
        assert [item.status for item in batch.items] == ["FAILED", "SUCCESS"]
        assert len(calls) == 2
    finally:
        db.close()


def test_batch_pauses_for_user_then_resumes_remaining_jobs():
    factory, batch_id = _batch_fixture(2)
    first_run = True

    def fake_submit(app_id, task_id, _message):
        nonlocal first_run
        if first_run:
            first_run = False
            _mark_submit_result(factory, app_id, task_id, "WAITING_USER")
        else:
            _mark_submit_result(factory, app_id, task_id, "SUCCESS")

    patches = (
        patch("app.core.database.SessionLocal", factory),
        patch.object(
            auto_apply_service.application_agent,
            "submit_platform_application",
            side_effect=fake_submit,
        ),
        patch.object(auto_apply_service, "_wait_until_next", return_value=False),
    )
    with patches[0], patches[1], patches[2]:
        auto_apply_service.run_batch(batch_id)
        db = factory()
        try:
            batch = db.get(AutoApplyBatch, batch_id)
            assert batch.status == "WAITING_USER"
            assert [item.status for item in batch.items] == ["WAITING_USER", "PENDING"]
            auto_apply_service.queue_resume(db, batch)
        finally:
            db.close()
        auto_apply_service.run_batch(batch_id)

    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        assert batch.status == "COMPLETED"
        assert batch.success_count == 2
        assert [item.status for item in batch.items] == ["SUCCESS", "SUCCESS"]
    finally:
        db.close()


def test_queued_batch_can_be_cancelled_before_any_application_is_created():
    factory, batch_id = _batch_fixture(2)
    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        auto_apply_service.request_cancel(db, batch)
        assert batch.status == "CANCELLED"
        assert batch.cancelled_count == 2
        assert batch.processed_count == 2
        assert [item.status for item in batch.items] == ["CANCELLED", "CANCELLED"]
        assert db.query(Application).count() == 0
    finally:
        db.close()


def test_startup_recovery_fails_interrupted_batch_without_retrying_it():
    factory, batch_id = _batch_fixture(2)
    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        batch.status = "RUNNING"
        batch.items[0].status = "RUNNING"
        batch.items[0].started_at = datetime.now()
        db.commit()

        recovered = auto_apply_service.recover_interrupted_batches(db)

        assert recovered == 1
        assert batch.status == "FAILED"
        assert batch.items[0].status == "FAILED"
        assert batch.items[1].status == "PENDING"
        assert "不会自动重试" in batch.error_message
        assert db.query(Application).count() == 0
    finally:
        db.close()


def test_mixed_platform_batch_uses_message_only_for_zhipin():
    factory, batch_id = _batch_fixture(2, platforms=["zhaopin", "zhipin"])
    calls = []

    def fake_submit(app_id, task_id, message):
        db = factory()
        try:
            app = db.get(Application, app_id)
            calls.append((app.platform, message))
        finally:
            db.close()
        _mark_submit_result(factory, app_id, task_id, "SUCCESS")

    with patch("app.core.database.SessionLocal", factory), patch.object(
        auto_apply_service.application_agent,
        "submit_platform_application",
        side_effect=fake_submit,
    ), patch.object(auto_apply_service, "_wait_until_next", return_value=False):
        auto_apply_service.run_batch(batch_id)

    db = factory()
    try:
        batch = db.get(AutoApplyBatch, batch_id)
        assert batch.status == "COMPLETED"
        by_platform = {platform: message for platform, message in calls}
        assert by_platform["zhaopin"] is None
        assert "zhipin 岗位" in by_platform["zhipin"]
        zhaopin_item = next(
            item for item in batch.items if db.get(Job, item.job_id).source == "zhaopin"
        )
        assert zhaopin_item.contact_message is None
        assert zhaopin_item.message_source == "NOT_APPLICABLE"
    finally:
        db.close()
