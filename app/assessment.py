"""Individual tests belong to a specific test series revision."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow
from app.partner import ID


SCHEDULE_TIME = DateTime().with_variant(DATETIME(fsp=6), "mysql")


class Assessment(Base):
    __tablename__ = "tests"
    __table_args__ = (Index("ix_tests_series_order", "series_version_id", "deleted_at", "display_order", "id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    series_version_id: Mapped[int] = mapped_column(ForeignKey("test_series_versions.id"))
    title: Mapped[str] = mapped_column(String(160))
    instructions: Mapped[str | None] = mapped_column(Text)
    test_type: Mapped[str] = mapped_column(String(16))
    start_at: Mapped[datetime | None] = mapped_column(SCHEDULE_TIME)
    end_at: Mapped[datetime | None] = mapped_column(SCHEDULE_TIME)
    duration_minutes: Mapped[int]
    expected_question_count: Mapped[int]
    default_marks: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    negative_marking_enabled: Mapped[bool]
    default_negative_marks: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    max_attempts: Mapped[int]
    sectional_timer_enabled: Mapped[bool]
    shuffle_questions: Mapped[bool]
    shuffle_options: Mapped[bool]
    result_visibility: Mapped[str] = mapped_column(String(24))
    answer_review_visibility: Mapped[str] = mapped_column(String(24))
    is_free_preview: Mapped[bool]
    display_order: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None]
