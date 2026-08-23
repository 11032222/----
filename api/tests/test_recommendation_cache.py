"""推荐计算缓存检查。"""

from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import CandidateProfile, Job, User
from app.services import recommendation_service


def test_match_result_reused_until_input_changes_or_forced():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        user = User(username="cache-test", password_hash="x")
        session.add(user)
        session.flush()
        profile = CandidateProfile(
            user_id=user.id,
            name="测试用户",
            title="后端工程师",
            education_level="本科",
            years_of_experience=3,
        )
        job = Job(
            title="后端工程师",
            source="mock",
            source_job_id="cache-job-1",
            experience="3-5年",
            education="本科",
            status="ACTIVE",
            is_active=True,
        )
        session.add_all([profile, job])
        session.commit()

        calls = []

        def fake_enhance(*_args, **_kwargs):
            calls.append(1)
            return {
                "recommend_reason": "缓存测试理由",
                "strengths": "匹配",
                "weaknesses": "",
            }

        with patch.object(recommendation_service, "active_model", return_value="test-model"), \
             patch("app.agents.matching_agent.matching_agent.enhance", side_effect=fake_enhance):
            first = recommendation_service.compute_match(session, user.id, profile, job)
            second = recommendation_service.compute_match(session, user.id, profile, job)
            assert first.id == second.id
            assert len(calls) == 1

            profile.title = "高级后端工程师"
            session.commit()
            recommendation_service.compute_match(session, user.id, profile, job)
            assert len(calls) == 2

            recommendation_service.compute_match(session, user.id, profile, job, force=True)
            assert len(calls) == 3
    finally:
        session.close()
