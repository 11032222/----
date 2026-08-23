"""自动批量投递 API 入队与用户隔离测试。"""
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.auto_apply import (
    cancel_auto_apply_batch,
    create_auto_apply_batch,
    get_auto_apply_batch,
    preview_auto_apply,
)
from app.core.database import Base
from app.models import CandidateProfile, Job, MatchResult, Resume, User, UserJob
from app.schemas.auto_apply import AutoApplyBatchCreate, AutoApplyPreviewRequest


def test_auto_apply_api_previews_queues_and_isolates_batch_owner():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        owner = User(username="api-batch-owner", password_hash="x")
        stranger = User(username="api-batch-stranger", password_hash="x")
        session.add_all([owner, stranger])
        session.flush()
        resume = Resume(
            user_id=owner.id,
            file_name="resume.pdf",
            file_path="D:/resume.pdf",
            is_active=True,
        )
        profile = CandidateProfile(
            user_id=owner.id,
            name="接口用户",
            is_current=True,
            status="CONFIRMED",
        )
        job = Job(
            title="API 测试岗位",
            source="zhipin",
            source_job_id="api-batch-job",
            source_url="https://example.test/api-batch-job",
            status="ACTIVE",
            is_active=True,
        )
        session.add_all([resume, profile, job])
        session.flush()
        session.add(UserJob(user_id=owner.id, job_id=job.id, is_active=True))
        session.add(
            MatchResult(
                user_id=owner.id,
                profile_id=profile.id,
                job_id=job.id,
                match_score=91,
                recommend_level="A",
                hard_fail=False,
                status="SUCCESS",
            )
        )
        session.commit()

        preview = preview_auto_apply(
            AutoApplyPreviewRequest(job_ids=[job.id]),
            db=session,
            current_user=owner,
        )
        assert preview.selected_count == 1

        background = BackgroundTasks()
        result = create_auto_apply_batch(
            AutoApplyBatchCreate(job_ids=[job.id], resume_id=resume.id),
            background,
            db=session,
            current_user=owner,
        )
        assert result.total_count == 1
        assert result.items[0].job_id == job.id
        assert len(background.tasks) == 1

        try:
            get_auto_apply_batch(result.id, db=session, current_user=stranger)
        except HTTPException as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError("其他用户不应读取该自动投递批次")

        cancelled = cancel_auto_apply_batch(result.id, db=session, current_user=owner)
        assert cancelled.status == "CANCELLED"
        assert cancelled.cancelled_count == 1
    finally:
        session.close()
