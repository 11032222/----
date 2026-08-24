"""投递看板分页、筛选与统计接口测试。"""
from datetime import datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.applications import application_summary, list_applications
from app.core.database import Base
from app.models import Application, ApplicationEvent, Company, Job, User, UserJob
from app.services import application_service


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_application_board_pages_filters_and_summarizes_by_owner():
    db = _database()
    try:
        user = User(username="board-user", password_hash="x")
        other = User(username="board-other", password_hash="x")
        company_a = Company(name="看板科技")
        company_b = Company(name="其他公司")
        db.add_all([user, other, company_a, company_b])
        db.flush()

        jobs = [
            Job(title="后端工程师", company_id=company_a.id, source="zhipin", source_job_id="b1"),
            Job(title="前端工程师", company_id=company_a.id, source="zhaopin", source_job_id="b2"),
            Job(title="数据工程师", company_id=company_b.id, source="zhipin", source_job_id="b3"),
        ]
        db.add_all(jobs)
        db.flush()
        db.add_all([UserJob(user_id=user.id, job_id=job.id) for job in jobs])
        db.add(UserJob(user_id=other.id, job_id=jobs[0].id))
        db.add_all(
            [
                Application(
                    user_id=user.id,
                    job_id=jobs[0].id,
                    status="SUBMITTED",
                    channel="PLATFORM",
                    platform="zhipin",
                    sent_at=datetime.now(),
                ),
                Application(
                    user_id=user.id,
                    job_id=jobs[1].id,
                    status="WAITING_USER",
                    channel="PLATFORM",
                    platform="zhaopin",
                    waiting_reason="需要选择智联在线简历",
                ),
                Application(
                    user_id=user.id,
                    job_id=jobs[2].id,
                    status="FAILED",
                    channel="EMAIL",
                    error_message="SMTP 不可用",
                ),
                Application(
                    user_id=other.id,
                    job_id=jobs[0].id,
                    status="OFFER",
                    channel="EMAIL",
                ),
            ]
        )
        db.commit()

        page = list_applications(
            page=1,
            page_size=1,
            db=db,
            current_user=user,
        )
        assert page.total == 3
        assert page.pages == 3
        assert len(page.items) == 1
        assert page.items[0].events == []

        platform_page = list_applications(
            platform="zhipin",
            page=1,
            page_size=20,
            db=db,
            current_user=user,
        )
        assert platform_page.total == 1
        assert platform_page.items[0].job_title == "后端工程师"

        filtered = list_applications(
            status="WAITING_USER",
            q="前端",
            page=1,
            page_size=20,
            db=db,
            current_user=user,
        )
        assert filtered.total == 1
        assert filtered.items[0].waiting_reason == "需要选择智联在线简历"

        summary = application_summary(db=db, current_user=user)
        assert summary.total == 3
        assert summary.counts["SUBMITTED"] == 1
        assert summary.counts["WAITING_USER"] == 1
        assert summary.counts["FAILED"] == 1
        assert summary.submitted_today == 1
        assert summary.attention_count == 2
    finally:
        db.close()


def test_application_board_rejects_unknown_status():
    db = _database()
    try:
        user = User(username="board-status-user", password_hash="x")
        db.add(user)
        db.commit()
        with pytest.raises(HTTPException) as exc_info:
            list_applications(status="NOT_A_STATUS", db=db, current_user=user)
        assert exc_info.value.status_code == 400
    finally:
        db.close()


def test_waiting_user_can_resume_to_submitting_and_records_event():
    db = _database()
    try:
        user = User(username="board-resume-user", password_hash="x")
        job = Job(title="恢复岗位", source="zhipin", source_job_id="resume-job")
        db.add_all([user, job])
        db.flush()
        app = Application(
            user_id=user.id,
            job_id=job.id,
            status="WAITING_USER",
            waiting_reason="请完成验证码",
        )
        db.add(app)
        db.commit()

        application_service.transition(
            db,
            app,
            "SUBMITTING",
            operator="USER",
            comment="已完成浏览器验证，继续投递",
        )
        assert app.status == "SUBMITTING"
        assert app.waiting_reason is None
        event = (
            db.query(ApplicationEvent)
            .filter(ApplicationEvent.application_id == app.id)
            .order_by(ApplicationEvent.id.desc())
            .first()
        )
        assert event.to_status == "SUBMITTING"
    finally:
        db.close()
