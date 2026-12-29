"""Partner-owned questions and immutable content revisions."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow
from app.partner import ID


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        Index("ix_questions_owner", "partner_id", "deleted_at", "id"),
        UniqueConstraint("partner_id", "fingerprint"),
    )

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"))
    question_code: Mapped[str] = mapped_column(String(40), unique=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(default=1)
    is_active: Mapped[bool] = mapped_column(default=True)
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class QuestionVersion(Base):
    __tablename__ = "question_versions"
    __table_args__ = (UniqueConstraint("question_id", "version"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    version: Mapped[int]
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"))
    stage_id: Mapped[int] = mapped_column(ForeignKey("exam_stages.id"))
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"))
    difficulty_level_id: Mapped[int] = mapped_column(ForeignKey("difficulty_levels.id"))
    question_type_id: Mapped[int] = mapped_column(ForeignKey("question_types.id"))
    # Kept together so a future test can pin one immutable revision, including its answer.
    content: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class QuestionTranslation(Base):
    __tablename__ = "question_translations"
    version_id: Mapped[int] = mapped_column(ForeignKey("question_versions.id"), primary_key=True)
    language_id: Mapped[int] = mapped_column(ForeignKey("languages.id"), primary_key=True)
    question_text: Mapped[str | None] = mapped_column(Text)


class QuestionTag(Base):
    __tablename__ = "question_tags"
    version_id: Mapped[int] = mapped_column(ForeignKey("question_versions.id"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id"), primary_key=True)


class QuestionImage(Base):
    __tablename__ = "question_images"
    id: Mapped[int] = mapped_column(ID, primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"), index=True)
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    content_type: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    document_type = "question_image"
