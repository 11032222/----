"""投递模型。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ApplicationCreate(BaseModel):
    job_id: int
    resume_id: int | None = None
    note: str | None = None


class PlatformSubmitRequest(BaseModel):
    """平台自动投递；resume=True 表示用户已处理 WAITING_USER 页面。"""

    resume: bool = False
    message: str | None = None


class ApplicationStatusUpdate(BaseModel):
    status: str
    comment: str | None = None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    job_id: int
    job_title: str | None = None
    company_name: str | None = None
    job_city: str | None = None
    salary_text: str | None = None
    source_url: str | None = None
    source: str | None = None
    resume_id: int | None = None
    status: str
    channel: str
    platform: str | None = None
    email_to: str | None = None
    email_message_id: str | None = None
    sent_at: datetime | None = None
    note: str | None = None
    waiting_reason: str | None = None
    error_message: str | None = None
    match_score: float | None = None
    recommend_level: str | None = None
    batch_id: int | None = None
    batch_status: str | None = None
    batch_item_status: str | None = None
    task_status: str | None = None
    created_at: datetime
    updated_at: datetime
    events: list["ApplicationEventOut"] = []


class ApplicationEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: str | None = None
    to_status: str
    operator: str
    comment: str | None = None
    created_at: datetime


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    page: int
    page_size: int
    total: int
    pages: int


class ApplicationSummaryOut(BaseModel):
    total: int
    counts: dict[str, int]
    submitted_today: int
    attention_count: int


# 面试相关 Schema 已拆分至 app/schemas/interview.py
