"""Ownership, catalog validation and draft management for partner test series."""
from collections import defaultdict
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import and_, delete, func, or_, select

from app.assessment import Assessment
from app.assignment import Assignment
from app.catalog import Category, Exam, Language, Stage
from app.database import utcnow
from app.partner import PartnerCategory, PartnerExam, PartnerLanguage
from app.question import QuestionTranslation
from app.section_rules import validate_stage_change
from app.series import Series, SeriesLanguage, SeriesVersion
from app.series_schemas import SeriesBody


def validate_links(db, partner, body):
    syllabus = (select(Stage.id).select_from(Stage)
                .join(Exam, Exam.id == Stage.exam_id)
                .join(Category, Category.id == Exam.exam_category_id)
                .join(PartnerCategory, PartnerCategory.category_id == Category.id)
                .join(PartnerExam, PartnerExam.exam_id == Exam.id)
                .where(PartnerExam.partner_id == partner.id, PartnerCategory.partner_id == partner.id,
                       Stage.id == body.stage_id, Exam.id == body.exam_id,
                       Stage.live.is_(True), Stage.is_active.is_(True),
                       Exam.live.is_(True), Exam.is_active.is_(True),
                       Category.live.is_(True), Category.is_active.is_(True)))
    if not db.scalar(syllabus):
        raise HTTPException(422, "Choose an active exam and matching stage in your approved expertise")
    allowed = select(Language.id).join(PartnerLanguage).where(
        PartnerLanguage.partner_id == partner.id, Language.live.is_(True),
        Language.is_active.is_(True), Language.id.in_(body.language_ids))
    if set(db.scalars(allowed)) != set(body.language_ids):
        raise HTTPException(422, "Choose active languages in your approved expertise")


def current_versions():
    return select(Series, SeriesVersion).join(SeriesVersion, and_(
        SeriesVersion.series_id == Series.id, SeriesVersion.version == Series.version
    )).where(Series.archived_at.is_(None))


def current(partner):
    return current_versions().where(Series.partner_id == partner.id)


def require_editable(version):
    if version.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only draft and rejected series can be changed")


def fetch(db, partner, series_id, *, edit=False):
    query = current(partner).where(Series.id == series_id)
    row = db.execute(query.with_for_update() if edit else query).one_or_none()
    if row is None:
        raise HTTPException(404, "Test series not found")
    if edit:
        require_editable(row[1])
    return row


def languages(db, version_ids, *, lock=False):
    result = defaultdict(list)
    query = select(SeriesLanguage.version_id, SeriesLanguage.language_id).where(
        SeriesLanguage.version_id.in_(version_ids)).order_by(SeriesLanguage.language_id)
    for version_id, language_id in db.execute(query.with_for_update() if lock else query):
        result[version_id].append(language_id)
    return result


def fields(version, language_ids):
    return {name: getattr(version, name) for name in SeriesBody.model_fields
            if name != "language_ids"} | {"language_ids": language_ids}


def describe(series, version, language_ids):
    thumbnail = f"/api/v1/partner/test-series/{series.id}?thumbnail=true" if version.thumbnail_key else None
    return dict(id=series.id, series_code=series.series_code, partner_id=series.partner_id,
                version=version.version, status=version.status, submitted_at=version.submitted_at,
                thumbnail_url=thumbnail,
                total_tests=version.total_tests, total_questions=version.total_questions,
                created_at=series.created_at, updated_at=series.updated_at,
                **fields(version, language_ids))


def list_series(db, partner, filters):
    return list_versions(db, current(partner), filters)


def list_versions(db, query, filters):
    for name in ("exam_id", "stage_id", "access_type", "status"):
        value = getattr(filters, name)
        if value is not None:
            query = query.where(getattr(SeriesVersion, name) == value)
    if filters.q:
        query = query.where(or_(SeriesVersion.title.icontains(filters.q, autoescape=True),
                                Series.series_code.icontains(filters.q, autoescape=True)))
    if filters.language_id:
        query = query.where(select(SeriesLanguage.version_id).where(
            SeriesLanguage.version_id == SeriesVersion.id,
            SeriesLanguage.language_id == filters.language_id).exists())
    total = db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    rows = db.execute(query.order_by(Series.id.desc()).limit(filters.page_size).offset(
        (filters.page - 1) * filters.page_size)).all()
    ids = languages(db, [version.id for _, version in rows]) if rows else {}
    items = [describe(series, version, ids[version.id]) for series, version in rows]
    return dict(items=items, total=total, page=filters.page, page_size=filters.page_size)


def save(db, partner, body, series_id=None):
    if series_id is None:
        series = Series(partner_id=partner.id, series_code="TS" + uuid4().hex.upper(), version=1)
        version = SeriesVersion(version=1)
        previous = []
    else:
        series, version = fetch(db, partner, series_id, edit=True)
        changes = body.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(422, "Specify at least one field")
        previous = languages(db, [version.id], lock=True)[version.id]
        try:
            body = SeriesBody.model_validate(fields(version, previous) | changes)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_input=False)[0]["msg"]) from None

    if series_id is not None and version.access_type == "paid" and body.access_type == "free":
        preview = select(Assessment.id).where(
            Assessment.series_version_id == version.id, Assessment.deleted_at.is_(None),
            Assessment.is_free_preview.is_(True)).limit(1).with_for_update()
        if db.scalar(preview):
            raise HTTPException(409, "Disable free previews before switching to a free series")
    validate_links(db, partner, body)
    if series_id is not None and body.stage_id != version.stage_id:
        validate_stage_change(db, partner, version, body.stage_id)
    if series_id is not None:
        assigned = (select(Assignment.question_version_id)
                    .join(Assessment, Assignment.test_id == Assessment.id)
                    .where(Assessment.series_version_id == version.id, Assessment.deleted_at.is_(None)))
        if body.stage_id != version.stage_id and db.scalar(assigned.limit(1).with_for_update()):
            raise HTTPException(409, "Remove assigned questions before switching stages")
        if set(body.language_ids) - set(previous):
            translated = (select(QuestionTranslation.version_id)
                          .where(QuestionTranslation.language_id.in_(body.language_ids))
                          .group_by(QuestionTranslation.version_id)
                          .having(func.count() == len(body.language_ids)))
            missing = assigned.where(Assignment.question_version_id.not_in(translated))
            if db.scalar(missing.limit(1).with_for_update()):
                raise HTTPException(409, "Assigned questions lack a selected language")
    series.updated_at = utcnow()
    if series_id is None:
        db.add(series)
        db.flush()
        version.series_id = series.id
        db.add(version)
    for field, value in body.model_dump(exclude={"language_ids"}).items():
        setattr(version, field, value)
    db.flush()
    selected = sorted(body.language_ids)
    if previous != selected:
        if previous:
            db.execute(delete(SeriesLanguage).where(SeriesLanguage.version_id == version.id))
        db.add_all(SeriesLanguage(version_id=version.id, language_id=i) for i in selected)
    db.commit()
    return describe(series, version, selected)
