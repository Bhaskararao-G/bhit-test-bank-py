"""Ordered subject sections of an individual test."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow
from app.partner import ID


class Section(Base):
    __tablename__ = "test_sections"
    __table_args__ = (Index("ix_sections_test_order", "test_id", "deleted_at", "display_order", "id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id"))
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    title: Mapped[str] = mapped_column(String(160))
    expected_question_count: Mapped[int]
    duration_minutes: Mapped[int | None]
    marks_per_question: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    negative_marks: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    display_order: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None]
