"""自动批量投递批次与明细。"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


AUTO_APPLY_BATCH_STATUSES = [
    "QUEUED",
    "RUNNING",
    "WAITING_USER",
    "CANCEL_REQUESTED",
    "CANCELLED",
    "COMPLETED",
    "PARTIAL",
    "FAILED",
]

AUTO_APPLY_ITEM_STATUSES = [
    "PENDING",
    "RUNNING",
    "WAITING_USER",
    "SUCCESS",
    "FAILED",
    "SKIPPED",
    "CANCELLED",
]


class AutoApplyBatch(Base):
    __tablename__ = "auto_apply_batches"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id"), index=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", index=True)
    min_score: Mapped[float] = mapped_column(Numeric(5, 2), default=75)
    exclude_hard_fail: Mapped[bool] = mapped_column(Boolean, default=True)
    batch_size: Mapped[int] = mapped_column(Integer, default=5)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=30)
    message_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    cancelled_count: Mapped[int] = mapped_column(Integer, default=0)
    current_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id"), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["AutoApplyBatchItem"]] = relationship(
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="AutoApplyBatchItem.sort_order",
    )


class AutoApplyBatchItem(Base):
    __tablename__ = "auto_apply_batch_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "job_id", name="uq_auto_apply_batch_job"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("auto_apply_batches.id"), index=True
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    match_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    recommend_level: Mapped[str | None] = mapped_column(String(4), nullable=True)
    contact_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    message_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    message_generation_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    batch: Mapped[AutoApplyBatch] = relationship(back_populates="items")
