"""Partner test series and their editable draft revisions."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow
from app.partner import ID


class Series(Base):
    __tablename__ = "test_series"
    __table_args__ = (Index("ix_series_owner", "partner_id", "archived_at", "id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"))
    series_code: Mapped[str] = mapped_column(String(40), unique=True)
    version: Mapped[int] = mapped_column(default=1)
    archived_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SeriesVersion(Base):
    __tablename__ = "test_series_versions"
    __table_args__ = (UniqueConstraint("series_id", "version"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("test_series.id"))
    version: Mapped[int]
    status: Mapped[str] = mapped_column(String(24), default="draft")
    submitted_at: Mapped[datetime | None]
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"))
    stage_id: Mapped[int] = mapped_column(ForeignKey("exam_stages.id"))
    access_type: Mapped[str] = mapped_column(String(8))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    validity_days: Mapped[int]
    thumbnail_key: Mapped[str | None] = mapped_column(String(100))
    # Reserved for the test builder. Partners cannot set totals through the series API.
    total_tests: Mapped[int] = mapped_column(default=0)
    total_questions: Mapped[int] = mapped_column(default=0)


class SeriesLanguage(Base):
    __tablename__ = "test_series_languages"
    version_id: Mapped[int] = mapped_column(ForeignKey("test_series_versions.id"), primary_key=True)
    language_id: Mapped[int] = mapped_column(ForeignKey("languages.id"), primary_key=True)


class SeriesReview(Base):
    """Append-only status changes. Only partner-visible feedback belongs in reason."""
    __tablename__ = "test_series_reviews"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("test_series_versions.id"), index=True)
    action: Mapped[str] = mapped_column(String(24))
    old_status: Mapped[str] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24))
    action_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
