"""自动批量投递规则、去重和批次创建测试。"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import (
    Application,
    CandidateProfile,
    Job,
    MatchResult,
    Resume,
    User,
    UserJob,
)
from app.schemas.auto_apply import AutoApplyBatchCreate, AutoApplyPreviewRequest
from app.services import auto_apply_service


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _base_user(session):
    user = User(username="auto-apply-user", password_hash="x")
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
        resume_id=None,
        name="测试用户",
        title="后端工程师",
        is_current=True,
        status="CONFIRMED",
    )
    session.add_all([resume, profile])
    session.commit()
    return user, profile, resume


def _job_with_match(
    session,
    user,
    profile,
    index,
    score,
    *,
    source="zhipin",
    hard_fail=False,
    owned=True,
):
    job = Job(
        title=f"岗位 {index}",
        source=source,
        source_job_id=f"auto-{index}",
        source_url=f"https://example.test/{index}",
        status="ACTIVE",
        is_active=True,
    )
    session.add(job)
    session.flush()
    if owned:
        session.add(UserJob(user_id=user.id, job_id=job.id, is_active=True))
    session.add(
        MatchResult(
            user_id=user.id,
            profile_id=profile.id,
            job_id=job.id,
            match_score=score,
            recommend_level="A",
            hard_fail=hard_fail,
            status="SUCCESS",
        )
    )
    session.commit()
    return job


def test_preview_filters_by_score_platform_hard_fail_ownership_and_duplicate():
    session = _database()
    try:
        user, profile, _resume = _base_user(session)
        eligible = _job_with_match(session, user, profile, 1, 92)
        low_score = _job_with_match(session, user, profile, 2, 70)
        hard_fail = _job_with_match(session, user, profile, 3, 96, hard_fail=True)
        zhaopin = _job_with_match(
            session, user, profile, 4, 99, source="zhaopin"
        )
        unsupported = _job_with_match(
            session, user, profile, 7, 99, source="liepin"
        )
        duplicate = _job_with_match(session, user, profile, 5, 98)
        unavailable = _job_with_match(
            session, user, profile, 6, 97, owned=False
        )
        session.add(
            Application(user_id=user.id, job_id=duplicate.id, status="SUBMITTED")
        )
        session.commit()

        preview = auto_apply_service.preview_batch(
            session,
            user.id,
            AutoApplyPreviewRequest(
                job_ids=[
                    eligible.id,
                    low_score.id,
                    hard_fail.id,
                    zhaopin.id,
                    unsupported.id,
                    duplicate.id,
                    unavailable.id,
                ],
                min_score=80,
                exclude_hard_fail=True,
                batch_size=5,
                interval_seconds=30,
            ),
        )

        assert preview.requested_count == 7
        assert preview.eligible_count == 2
        assert preview.selected_count == 2
        assert [item.job_id for item in preview.items] == [zhaopin.id, eligible.id]
        assert preview.items[0].platform == "zhaopin"
        assert preview.items[0].message_source == "NOT_APPLICABLE"
        assert preview.items[0].contact_message is None
        assert preview.excluded_counts == {
            "below_score": 1,
            "hard_fail": 1,
            "unsupported_platform": 1,
            "already_applied": 1,
            "unavailable": 1,
        }
    finally:
        session.close()


def test_create_batch_applies_score_order_batch_limit_and_blocks_overlap():
    session = _database()
    try:
        user, profile, resume = _base_user(session)
        middle = _job_with_match(session, user, profile, 10, 88)
        highest = _job_with_match(session, user, profile, 11, 97)
        lowest = _job_with_match(session, user, profile, 12, 82)
        data = AutoApplyBatchCreate(
            job_ids=[middle.id, highest.id, lowest.id],
            resume_id=resume.id,
            min_score=80,
            batch_size=2,
            interval_seconds=20,
        )

        batch = auto_apply_service.create_batch(session, user.id, data)

        assert batch.status == "QUEUED"
        assert batch.total_count == 2
        assert [item.job_id for item in batch.items] == [highest.id, middle.id]
        assert [float(item.match_score) for item in batch.items] == [97, 88]

        try:
            auto_apply_service.create_batch(session, user.id, data)
        except ValueError as exc:
            assert "已有进行中的" in str(exc)
        else:
            raise AssertionError("同一用户不应同时创建两个自动投递批次")
    finally:
        session.close()
