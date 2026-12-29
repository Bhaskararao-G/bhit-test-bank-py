"""Manage individual tests within the current revision of a partner's series."""
from datetime import timezone

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app import series_service
from app.assessment import Assessment
from app.assignment import Assignment
from app.assessment_schemas import AssessmentBody
from app.database import utcnow
from app.section_rules import sections, validate_allocation
from app.series import SeriesVersion


def fields(item):
    values = {key: getattr(item, key) for key in AssessmentBody.model_fields}
    for key in ("start_at", "end_at"):
        if values[key] is not None:
            values[key] = values[key].replace(tzinfo=timezone.utc)
    return values


def describe(series, item):
    return dict(id=item.id, series_id=series.id, series_version=series.version,
                created_at=item.created_at, updated_at=item.updated_at, **fields(item))


def current(partner):
    return (series_service.current(partner).add_columns(Assessment)
            .join(Assessment, Assessment.series_version_id == SeriesVersion.id)
            .where(Assessment.deleted_at.is_(None)))


def fetch(db, partner, test_id, *, edit=False):
    query = current(partner).where(Assessment.id == test_id)
    row = db.execute(query.with_for_update() if edit else query).one_or_none()
    if row is None:
        raise HTTPException(404, "Test not found")
    if edit:
        series_service.require_editable(row[1])
    return row


def list_tests(db, partner, series_id, filters):
    series, version = series_service.fetch(db, partner, series_id)
    query = select(Assessment).where(Assessment.series_version_id == version.id,
                                     Assessment.deleted_at.is_(None))
    if filters.q:
        query = query.where(Assessment.title.icontains(filters.q, autoescape=True))
    if filters.test_type:
        query = query.where(Assessment.test_type == filters.test_type)
    if filters.is_free_preview is not None:
        query = query.where(Assessment.is_free_preview.is_(filters.is_free_preview))
    count = db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    page = query.order_by(Assessment.display_order, Assessment.id).limit(filters.page_size).offset(
        (filters.page - 1) * filters.page_size)
    return dict(items=[describe(series, item) for item in db.scalars(page)],
                total=count, page=filters.page, page_size=filters.page_size)


def update_counts(series, version, tests, questions):
    # The caller holds a write lock on the series version through commit.
    if version.total_questions + questions > 2147483647:
        raise HTTPException(422, "Series question count exceeds the supported range")
    version.total_tests += tests
    version.total_questions += questions
    series.updated_at = utcnow()


def save(db, partner, body, *, series_id=None, test_id=None):
    if test_id is None:
        series, version = series_service.fetch(db, partner, series_id, edit=True)
        item = Assessment(series_version_id=version.id)
        previous_count = 0
    else:
        series, version, item = fetch(db, partner, test_id, edit=True)
        previous_count = item.expected_question_count
        changes = body.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(422, "Specify at least one field")
        try:
            body = AssessmentBody.model_validate(fields(item) | changes)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_input=False)[0]["msg"]) from None

    if test_id is not None:
        validate_allocation(body, sections(db, item.id, lock=True))
        if not body.negative_marking_enabled:
            penalty = select(Assignment.id).where(
                Assignment.test_id == test_id, Assignment.negative_marks > 0).limit(1)
            if db.scalar(penalty.with_for_update()):
                raise HTTPException(409, "Clear question penalties before disabling negative marking")
    if body.is_free_preview and version.access_type != "paid":
        raise HTTPException(422, "Free previews apply only to paid series")
    if body.end_at and body.end_at.replace(tzinfo=None) <= utcnow():
        raise HTTPException(422, "The scheduled closing time must be in the future")
    values = body.model_dump()
    for key in ("start_at", "end_at"):
        if values[key] is not None:
            values[key] = values[key].replace(tzinfo=None)
    update_counts(series, version, int(test_id is None), body.expected_question_count - previous_count)
    for key, value in values.items():
        setattr(item, key, value)
    db.add(item)
    db.commit()
    return describe(series, item)


def remove(db, partner, test_id):
    series, version, item = fetch(db, partner, test_id, edit=True)
    update_counts(series, version, -1, -item.expected_question_count)
    item.deleted_at = utcnow()
    db.commit()
    return {"id": test_id}
