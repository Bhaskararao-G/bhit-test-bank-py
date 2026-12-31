"""Enrollment and attempt records pin the immutable approved series and its assignments."""
from datetime import datetime
from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.assessment import SCHEDULE_TIME
from app.database import Base
from app.partner import ID


class Enrollment(Base):
    __tablename__ = "student_enrollments"
    __table_args__ = (UniqueConstraint("student_id", "version_id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    version_id: Mapped[int] = mapped_column(ForeignKey("test_series_versions.id"))
    enrolled_at: Mapped[datetime] = mapped_column(SCHEDULE_TIME)
    expires_at: Mapped[datetime] = mapped_column(SCHEDULE_TIME)


class Attempt(Base):
    __tablename__ = "test_attempts"
    __table_args__ = (UniqueConstraint("enrollment_id", "test_id", "number"),
                      Index("ix_attempt_due", "submitted_at", "deadline"))

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("student_enrollments.id"))
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id"))
    number: Mapped[int]
    started_at: Mapped[datetime] = mapped_column(SCHEDULE_TIME)
    deadline: Mapped[datetime] = mapped_column(SCHEDULE_TIME)
    submitted_at: Mapped[datetime | None] = mapped_column(SCHEDULE_TIME)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Response(Base):
    __tablename__ = "attempt_answers"
    __table_args__ = (UniqueConstraint("attempt_id", "position"),)

    attempt_id: Mapped[int] = mapped_column(ForeignKey("test_attempts.id"), primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("test_questions.id"), primary_key=True)
    position: Mapped[int]
    option_order: Mapped[str] = mapped_column(String(26))
    selected: Mapped[str | None] = mapped_column(String(1))
    flagged: Mapped[bool] = mapped_column(default=False)
