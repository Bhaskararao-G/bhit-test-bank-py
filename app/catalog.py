"""Shared exam catalog and stage-specific syllabus mappings."""
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow


class Record:
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    display_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None]
    # NULL on deletion allows a replacement under the same unique key.
    live: Mapped[bool | None] = mapped_column(default=True)


class Named(Record):
    code: Mapped[str] = mapped_column(String(64))
    name_en: Mapped[str] = mapped_column(String(160))
    name_te: Mapped[str | None] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(2000))


class Listing(Named):
    slug: Mapped[str] = mapped_column(String(160))
    image_url: Mapped[str | None] = mapped_column(String(1024))


class Category(Listing, Base):
    __tablename__ = "exam_categories"
    __table_args__ = (UniqueConstraint("code", "live"), UniqueConstraint("slug", "live"))


class Exam(Listing, Base):
    __tablename__ = "exams"
    __table_args__ = (UniqueConstraint("code", "live"), UniqueConstraint("slug", "live"))
    exam_category_id: Mapped[int] = mapped_column(ForeignKey("exam_categories.id"), index=True)
    conducting_body: Mapped[str | None] = mapped_column(String(160))


class Stage(Named, Base):
    __tablename__ = "exam_stages"
    __table_args__ = (UniqueConstraint("exam_id", "code", "live"),)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"))


class Subject(Named, Base):
    __tablename__ = "subjects"
    __table_args__ = (UniqueConstraint("code", "live"),)


class Topic(Named, Base):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("subject_id", "code", "live"),)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id"), index=True)


class ExamSubject(Record, Base):
    __tablename__ = "exam_subjects"
    __table_args__ = (UniqueConstraint("stage_id", "subject_id", "live"),)
    stage_id: Mapped[int] = mapped_column(ForeignKey("exam_stages.id"))
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)


class ExamTopic(Record, Base):
    __tablename__ = "exam_topics"
    __table_args__ = (UniqueConstraint("exam_subject_id", "topic_id", "live"),)
    exam_subject_id: Mapped[int] = mapped_column(ForeignKey("exam_subjects.id"))
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id"), index=True)


class Language(Named, Base):
    __tablename__ = "languages"
    __table_args__ = (UniqueConstraint("code", "live"),)


class Difficulty(Named, Base):
    __tablename__ = "difficulty_levels"
    __table_args__ = (UniqueConstraint("code", "live"),)


class QuestionType(Named, Base):
    __tablename__ = "question_types"
    __table_args__ = (UniqueConstraint("code", "live"),)


class Tag(Named, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("code", "live"),)


MODELS = (Category, Exam, Stage, Subject, Topic, ExamSubject, ExamTopic,
          Language, Difficulty, QuestionType, Tag)

# Parent links are also used to protect referenced records on deletion.
PARENTS = {
    Exam: {"exam_category_id": Category},
    Stage: {"exam_id": Exam},
    Topic: {"subject_id": Subject, "parent_id": Topic},
    ExamSubject: {"stage_id": Stage, "subject_id": Subject},
    ExamTopic: {"exam_subject_id": ExamSubject, "topic_id": Topic},
}
