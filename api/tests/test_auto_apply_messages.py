"""自动投递 AI 沟通文案的生成、降级和持久化测试。"""
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import CandidateProfile, Job, MatchResult, Resume, User, UserJob
from app.schemas.auto_apply import AutoApplyBatchCreate, AutoApplyPreviewRequest
from app.services import auto_apply_service


def _fixture():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    user = User(username="message-user", password_hash="x")
    db.add(user)
    db.flush()
    resume = Resume(
        user_id=user.id,
        file_name="resume.pdf",
        file_path="D:/resume.pdf",
        is_active=True,
    )
    profile = CandidateProfile(
        user_id=user.id,
        name="小周",
        title="Python 后端工程师",
        years_of_experience=3,
        summary="熟悉 FastAPI、MySQL 和异步任务开发",
        is_current=True,
        status="CONFIRMED",
    )
    db.add_all([resume, profile])
    db.flush()
    jobs = []
    for index, score in enumerate((96, 91), start=1):
        job = Job(
            title=f"后端工程师 {index}",
            source="zhipin",
            source_job_id=f"message-{index}",
            source_url=f"https://example.test/message-{index}",
            requirements="熟悉 Python、FastAPI 与 MySQL",
            status="ACTIVE",
            is_active=True,
        )
        db.add(job)
        db.flush()
        db.add(UserJob(user_id=user.id, job_id=job.id, is_active=True))
        db.add(
            MatchResult(
                user_id=user.id,
                profile_id=profile.id,
                job_id=job.id,
                match_score=score,
                recommend_level="A",
                hard_fail=False,
                status="SUCCESS",
            )
        )
        jobs.append(job)
    db.commit()
    return db, user, resume, jobs


def test_preview_generates_ai_message_and_falls_back_only_for_missing_job():
    db, user, _resume, jobs = _fixture()
    try:
        model_result = {
            "messages": [
                {
                    "job_id": jobs[0].id,
                    "content": "您好，我有三年 Python 后端经验，熟悉 FastAPI 与 MySQL，希望进一步了解该岗位的业务方向。电话 13812345678，邮箱 test@example.com",
                }
            ]
        }
        with patch("app.agents.llm.llm_service.active_model", return_value="mock-model"), patch(
            "app.agents.llm.llm_service.chat_json", return_value=model_result
        ) as chat:
            preview = auto_apply_service.preview_batch(
                db,
                user.id,
                AutoApplyPreviewRequest(
                    job_ids=[job.id for job in jobs],
                    batch_size=2,
                    message_template="您好，我想申请{job_title}",
                ),
            )

        assert chat.call_count == 1
        assert preview.items[0].message_source == "AI"
        assert preview.items[0].message_model == "mock-model"
        assert "FastAPI" in preview.items[0].contact_message
        assert "13812345678" not in preview.items[0].contact_message
        assert "test@example.com" not in preview.items[0].contact_message
        assert preview.items[1].message_source == "TEMPLATE"
        assert preview.items[1].contact_message == "您好，我想申请后端工程师 2"
        assert "模型遗漏" in preview.items[1].generation_error
    finally:
        db.close()


def test_model_failure_falls_back_without_blocking_preview():
    db, user, _resume, jobs = _fixture()
    try:
        with patch("app.agents.llm.llm_service.active_model", return_value="mock-model"), patch(
            "app.agents.llm.llm_service.chat_json", return_value=None
        ):
            preview = auto_apply_service.preview_batch(
                db,
                user.id,
                AutoApplyPreviewRequest(job_ids=[jobs[0].id], batch_size=1),
            )

        item = preview.items[0]
        assert item.message_source == "DEFAULT"
        assert "小周" in item.contact_message
        assert "模型生成失败" in item.generation_error
    finally:
        db.close()


def test_reviewed_message_is_persisted_and_stale_preview_is_rejected():
    db, user, resume, jobs = _fixture()
    try:
        stale = AutoApplyBatchCreate(
            job_ids=[job.id for job in jobs],
            resume_id=resume.id,
            batch_size=2,
            messages=[
                {
                    "job_id": jobs[0].id,
                    "contact_message": "只包含一个岗位的旧预览",
                    "message_source": "AI",
                }
            ],
        )
        try:
            auto_apply_service.create_batch(db, user.id, stale)
        except ValueError as exc:
            assert "重新预览" in str(exc)
        else:
            raise AssertionError("缺少岗位文案的旧预览不应创建批次")

        reviewed = [
            {
                "job_id": job.id,
                "contact_message": f"这是用户确认后的岗位 {job.id} 沟通文案",
                "message_source": "AI",
                "message_model": "mock-model",
                "message_edited": index == 0,
            }
            for index, job in enumerate(jobs)
        ]
        batch = auto_apply_service.create_batch(
            db,
            user.id,
            AutoApplyBatchCreate(
                job_ids=[job.id for job in jobs],
                resume_id=resume.id,
                batch_size=2,
                messages=reviewed,
            ),
        )

        assert [item.contact_message for item in batch.items] == [
            message["contact_message"] for message in reviewed
        ]
        assert batch.items[0].message_edited is True
        assert batch.items[0].message_model == "mock-model"
    finally:
        db.close()
