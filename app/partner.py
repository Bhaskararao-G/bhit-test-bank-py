"""Partner identity, catalog selections and application review records."""
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow

ID = BigInteger().with_variant(Integer, "sqlite")


class Partner(Base):
    __tablename__ = "partner_profiles"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    partner_code: Mapped[str] = mapped_column(String(32), unique=True)
    partner_type: Mapped[str] = mapped_column(String(24), index=True)
    business_name: Mapped[str | None] = mapped_column(String(160))
    display_name: Mapped[str | None] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(2000))
    website_url: Mapped[str | None] = mapped_column(String(1024))
    address_line1: Mapped[str | None] = mapped_column(String(255))
    address_line2: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str | None] = mapped_column(String(100))
    district: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(100), default="India")
    pincode: Mapped[str | None] = mapped_column(String(16))
    experience_years: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(24), index=True, default="draft")
    rejection_reason: Mapped[str | None] = mapped_column(String(1000))
    submitted_at: Mapped[datetime | None]
    approved_at: Mapped[datetime | None]
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Selection:
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"), primary_key=True)


class PartnerCategory(Selection, Base):
    __tablename__ = "partner_exam_categories"
    category_id: Mapped[int] = mapped_column(ForeignKey("exam_categories.id"), primary_key=True)


class PartnerExam(Selection, Base):
    __tablename__ = "partner_exams"
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), primary_key=True)


class PartnerSubject(Selection, Base):
    __tablename__ = "partner_subjects"
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), primary_key=True)


class PartnerLanguage(Selection, Base):
    __tablename__ = "partner_languages"
    language_id: Mapped[int] = mapped_column(ForeignKey("languages.id"), primary_key=True)


class Document(Base):
    __tablename__ = "partner_documents"
    __table_args__ = (UniqueConstraint("partner_id", "document_type"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"))
    document_type: Mapped[str] = mapped_column(String(40))
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(32))
    verification_status: Mapped[str] = mapped_column(String(20), default="pending")
    rejection_reason: Mapped[str | None] = mapped_column(String(1000))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Review(Base):
    __tablename__ = "partner_approval_history"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner_profiles.id"), index=True)
    previous_status: Mapped[str | None] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24))
    remarks: Mapped[str | None] = mapped_column(String(1000))
    action_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
