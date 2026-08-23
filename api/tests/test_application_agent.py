"""Application Agent 的模拟浏览器检查，不访问真实招聘平台。"""

import asyncio
import json
from unittest.mock import patch

from fastapi import BackgroundTasks
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.applications import submit_platform_application
from app.core.database import Base
from app.models import Application, Job, User, UserJob
from app.models.agent_task import AgentTask
from app.schemas.application import PlatformSubmitRequest
from app.services import application_agent


class _FakeSocket:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class _FakeCDP:
    state = "success"
    closed_target = False
    socket = _FakeSocket()

    @classmethod
    async def connect(cls, _port):
        item = cls()
        item.ws = cls.socket
        return item

    async def create_page(self):
        return "target", "session"

    async def send(self, *_args, **_kwargs):
        return {"result": {}}

    async def wait_eval(self, *_args, **_kwargs):
        return True

    async def eval_js(self, script, _sid):
        if "const action" in script:
            if self.state == "waiting":
                return json.dumps({"state": "WAITING_USER", "reason": "请完成验证码"})
            return json.dumps({"state": "CLICKED"})
        return json.dumps({"state": "SUBMITTED"})

    async def close_page(self, _target):
        type(self).closed_target = True


class _FakeZhaopinCDP(_FakeCDP):
    states = []

    async def eval_js(self, script, _sid):
        if "const action = actions.find" in script:
            return json.dumps({"state": self.states.pop(0)})
        return json.dumps({"state": self.states.pop(0)})


def test_simulated_platform_submit_success():
    import app.collectors.zhipin_cdp as cdp_module

    _FakeCDP.state = "success"
    _FakeCDP.closed_target = False
    with patch.object(cdp_module, "CDP", _FakeCDP), patch.object(cdp_module, "get_debug_port", lambda: 9222):
        asyncio.run(application_agent._submit_zhipin_page("https://example.test/job", "您好"))
    assert _FakeCDP.closed_target is True


def test_simulated_platform_submit_waits_for_user():
    import app.collectors.zhipin_cdp as cdp_module

    _FakeCDP.state = "waiting"
    with patch.object(cdp_module, "CDP", _FakeCDP), patch.object(cdp_module, "get_debug_port", lambda: 9222):
        try:
            asyncio.run(application_agent._submit_zhipin_page("https://example.test/job", "您好"))
        except application_agent.UserInterventionRequired:
            pass
        else:
            raise AssertionError("expected WAITING_USER")


def test_platform_submit_endpoint_queues_task():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        user = User(username="apply-test", password_hash="x")
        session.add(user)
        session.commit()
        job = Job(
            title="Backend Engineer", source="zhipin", source_job_id="job-1",
            source_url="https://www.zhipin.com/job_detail/job-1.html",
        )
        session.add(job)
        session.commit()
        session.add(UserJob(user_id=user.id, job_id=job.id))
        session.commit()
        item = Application(user_id=user.id, job_id=job.id, status="PENDING")
        session.add(item)
        session.commit()
        background = BackgroundTasks()
        result = submit_platform_application(
            item.id, background, PlatformSubmitRequest(message="您好"), session, user
        )
        session.refresh(item)
        assert item.channel == "PLATFORM"
        assert item.platform == "zhipin"
        assert item.agent_task_id is not None
        assert result.id == item.id
        assert len(background.tasks) == 1
    finally:
        session.close()


def test_simulated_zhaopin_submit_success_with_default_resume_confirmation():
    import app.collectors.zhipin_cdp as cdp_module

    _FakeZhaopinCDP.states = ["CLICKED", "CONFIRM_CLICKED", "SUBMITTED"]
    _FakeZhaopinCDP.closed_target = False
    with patch.object(cdp_module, "CDP", _FakeZhaopinCDP), patch.object(
        cdp_module, "get_debug_port", lambda: 9222
    ), patch.object(application_agent.asyncio, "sleep", return_value=None):
        asyncio.run(application_agent._submit_zhaopin_page("https://example.test/job"))
    assert _FakeZhaopinCDP.closed_target is True


def test_simulated_zhaopin_submit_pauses_when_resume_selection_is_required():
    import app.collectors.zhipin_cdp as cdp_module

    _FakeZhaopinCDP.states = ["CLICKED", "WAITING_USER"]
    _FakeZhaopinCDP.socket = _FakeSocket()
    with patch.object(cdp_module, "CDP", _FakeZhaopinCDP), patch.object(
        cdp_module, "get_debug_port", lambda: 9222
    ), patch.object(application_agent.asyncio, "sleep", return_value=None):
        try:
            asyncio.run(application_agent._submit_zhaopin_page("https://example.test/job"))
        except application_agent.UserInterventionRequired:
            pass
        else:
            raise AssertionError("expected WAITING_USER")
    assert _FakeZhaopinCDP.socket.closed is True


def test_zhaopin_platform_submit_endpoint_queues_task():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        user = User(username="zhaopin-apply-test", password_hash="x")
        session.add(user)
        session.flush()
        job = Job(
            title="Java 开发",
            source="zhaopin",
            source_job_id="CC-test",
            source_url="https://www.zhaopin.com/jobdetail/CC-test.htm",
        )
        session.add(job)
        session.flush()
        session.add(UserJob(user_id=user.id, job_id=job.id))
        item = Application(user_id=user.id, job_id=job.id, status="PENDING")
        session.add(item)
        session.commit()

        background = BackgroundTasks()
        result = submit_platform_application(
            item.id, background, PlatformSubmitRequest(), session, user
        )
        session.refresh(item)
        assert item.platform == "zhaopin"
        assert item.agent_task_id is not None
        assert result.id == item.id
        assert len(background.tasks) == 1
    finally:
        session.close()


def test_zhaopin_background_agent_dispatches_and_marks_submitted():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    try:
        user = User(username="zhaopin-agent-test", password_hash="x")
        session.add(user)
        session.flush()
        job = Job(
            title="后端开发",
            source="zhaopin",
            source_job_id="CC-agent",
            source_url="https://www.zhaopin.com/jobdetail/CC-agent.htm",
        )
        session.add(job)
        session.flush()
        task = AgentTask(user_id=user.id, task_type="JOB_APPLY", status="QUEUED")
        session.add(task)
        session.flush()
        item = Application(
            user_id=user.id,
            job_id=job.id,
            status="PENDING",
            agent_task_id=task.id,
        )
        session.add(item)
        session.commit()
        item_id, task_id = item.id, task.id
    finally:
        session.close()

    dispatched = []

    def fake_run_async(coro):
        dispatched.append(coro.cr_code.co_name)
        coro.close()

    with patch("app.core.database.SessionLocal", factory), patch.object(
        application_agent, "_run_async", side_effect=fake_run_async
    ):
        application_agent.submit_platform_application(item_id, task_id, "不应发送的文案")

    session = factory()
    try:
        item = session.get(Application, item_id)
        task = session.get(AgentTask, task_id)
        assert dispatched == ["_submit_zhaopin_page"]
        assert item.status == "SUBMITTED"
        assert item.platform == "zhaopin"
        assert item.note == "智联招聘已投递在线简历"
        assert task.status == "SUCCESS"
    finally:
        session.close()
