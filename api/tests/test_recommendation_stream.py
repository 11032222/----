"""智能推荐流式事件测试。"""
import asyncio
import json
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import recommendations
from app.core.database import Base
from app.models import CandidateProfile, Job, User
from app.models.user_job import UserJob


def _payload(raw: str) -> dict:
    return json.loads(raw)


def test_stream_emits_each_item_as_soon_as_it_finishes_and_keeps_going_after_error():
    calls: list[int] = []

    def fake_compute(_user_id, _profile_id, job_id, _refresh, _model_name):
        calls.append(job_id)
        if job_id == 2:
            raise RuntimeError("模拟单岗位失败")
        return {"id": job_id, "title": f"岗位 {job_id}"}

    async def verify():
        events = recommendations._recommendation_events(
            user_id=7,
            profile_id=9,
            job_ids=[1, 2, 3],
            available_total=8,
            batch_size=3,
            refresh=False,
            model_name="test-model",
        )

        start = _payload(await anext(events))
        assert start == {
            "type": "start",
            "total": 3,
            "available_total": 8,
            "batch_size": 3,
            "max_batch_size": 200,
            "refresh": False,
        }
        assert calls == []

        first = _payload(await anext(events))
        assert first["type"] == "item"
        assert first["item"]["id"] == 1
        assert first["processed"] == 1
        assert calls == [1]

        failed = _payload(await anext(events))
        assert failed["type"] == "error"
        assert failed["job_id"] == 2
        assert failed["processed"] == 2

        third = _payload(await anext(events))
        assert third["type"] == "item"
        assert third["item"]["id"] == 3
        assert third["processed"] == 3

        complete = _payload(await anext(events))
        assert complete["type"] == "complete"
        assert complete["succeeded"] == 2
        assert complete["failed"] == 1
        assert calls == [1, 2, 3]

    with patch.object(recommendations, "_compute_stream_item", side_effect=fake_compute):
        asyncio.run(verify())


def test_candidate_batch_size_limits_work_without_hiding_available_total():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        user = User(username="stream-test", password_hash="x")
        session.add(user)
        session.flush()
        jobs = [
            Job(title=f"岗位 {index}", source="mock", source_job_id=f"stream-{index}")
            for index in range(3)
        ]
        session.add_all(jobs)
        session.flush()
        session.add_all([UserJob(user_id=user.id, job_id=job.id) for job in jobs])
        session.commit()

        job_ids, available_total = recommendations._candidate_job_ids(session, user.id, 2)

        assert len(job_ids) == 2
        assert job_ids == [jobs[2].id, jobs[1].id]
        assert available_total == 3
        assert recommendations.DEFAULT_BATCH_SIZE == 20
        assert recommendations.MAX_BATCH_SIZE == 200
    finally:
        session.close()


def test_stream_item_uses_cached_match_and_returns_complete_job_payload():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    try:
        user = User(username="stream-cache-test", password_hash="x")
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
            source_job_id="stream-cache-job",
            experience="3-5年",
            education="本科",
        )
        session.add_all([profile, job])
        session.flush()
        session.add(UserJob(user_id=user.id, job_id=job.id))
        session.commit()
        user_id, profile_id, job_id = user.id, profile.id, job.id
    finally:
        session.close()

    calls: list[int] = []

    def fake_enhance(*_args, **_kwargs):
        calls.append(1)
        return {
            "recommend_reason": "流式缓存测试",
            "strengths": "岗位匹配",
            "weaknesses": "",
        }

    with patch.object(recommendations, "SessionLocal", factory), patch(
        "app.agents.matching_agent.matching_agent.enhance", side_effect=fake_enhance
    ):
        first = recommendations._compute_stream_item(
            user_id, profile_id, job_id, False, "test-model"
        )
        second = recommendations._compute_stream_item(
            user_id, profile_id, job_id, False, "test-model"
        )

    assert first["id"] == job_id
    assert first["match"]["recommend_reason"] == "流式缓存测试"
    assert second["match"]["id"] == first["match"]["id"]
    assert len(calls) == 1
