"""A test uses the immutable question revision selected by its author."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow
from app.partner import ID


class Assignment(Base):
    __tablename__ = "test_questions"
    __table_args__ = (
        UniqueConstraint("test_id", "question_id", name="uq_test_question"),
        Index("ix_test_question_order", "section_id", "display_order"),
    )

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id"))
    section_id: Mapped[int] = mapped_column(ForeignKey("test_sections.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    question_version_id: Mapped[int] = mapped_column(ForeignKey("question_versions.id"))
    display_order: Mapped[int]
    marks: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    negative_marks: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
