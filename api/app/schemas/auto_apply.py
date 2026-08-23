"""自动批量投递 API 模型。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


AutoApplyMessageSource = Literal["AI", "TEMPLATE", "DEFAULT"]
AutoApplyCandidateMessageSource = Literal["AI", "TEMPLATE", "DEFAULT", "NOT_APPLICABLE"]


class AutoApplyRules(BaseModel):
    job_ids: list[int] = Field(min_length=1, max_length=200)
    min_score: float = Field(default=75, ge=0, le=100)
    exclude_hard_fail: bool = True
    batch_size: int = Field(default=5, ge=1, le=20)
    interval_seconds: int = Field(default=30, ge=10, le=300)
    message_template: str | None = Field(default=None, max_length=500)

    @field_validator("job_ids")
    @classmethod
    def _unique_job_ids(cls, value: list[int]) -> list[int]:
        return list(dict.fromkeys(value))


class AutoApplyPreviewRequest(AutoApplyRules):
    pass


class AutoApplyMessageInput(BaseModel):
    job_id: int
    contact_message: str = Field(min_length=1, max_length=500)
    message_source: AutoApplyMessageSource
    message_model: str | None = Field(default=None, max_length=128)
    message_edited: bool = False
    generation_error: str | None = Field(default=None, max_length=500)

    @field_validator("contact_message")
    @classmethod
    def _strip_contact_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("沟通文案不能为空")
        return value


class AutoApplyBatchCreate(AutoApplyRules):
    resume_id: int
    messages: list[AutoApplyMessageInput] = Field(default_factory=list, max_length=20)

    @field_validator("messages")
    @classmethod
    def _unique_message_jobs(
        cls, value: list[AutoApplyMessageInput]
    ) -> list[AutoApplyMessageInput]:
        job_ids = [message.job_id for message in value]
        if len(job_ids) != len(set(job_ids)):
            raise ValueError("同一岗位不能提交多条沟通文案")
        return value


class AutoApplyCandidateOut(BaseModel):
    job_id: int
    platform: str
    title: str
    company_name: str | None = None
    match_score: float
    recommend_level: str | None = None
    contact_message: str | None = None
    message_source: AutoApplyCandidateMessageSource
    message_model: str | None = None
    message_edited: bool = False
    generation_error: str | None = None


class AutoApplyPreviewOut(BaseModel):
    requested_count: int
    eligible_count: int
    selected_count: int
    excluded_counts: dict[str, int]
    estimated_seconds: int
    items: list[AutoApplyCandidateOut]


class AutoApplyBatchItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    platform: str | None = None
    job_title: str | None = None
    company_name: str | None = None
    application_id: int | None = None
    status: str
    match_score: float | None = None
    recommend_level: str | None = None
    contact_message: str | None = None
    message_source: str | None = None
    message_model: str | None = None
    message_edited: bool = False
    message_generation_error: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AutoApplyBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    profile_id: int
    resume_id: int
    status: str
    min_score: float
    exclude_hard_fail: bool
    batch_size: int
    interval_seconds: int
    message_template: str | None = None
    total_count: int
    processed_count: int
    success_count: int
    failed_count: int
    skipped_count: int
    cancelled_count: int
    current_job_id: int | None = None
    current_job_title: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[AutoApplyBatchItemOut] = Field(default_factory=list)
