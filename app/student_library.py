"""Public discovery and enrolled access. Never serialize partner question data here."""
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import series_service, submission_service
from app.assessment import Assessment
from app.catalog import Exam, Stage
from app.database import User, utcnow
from app.partner import Partner
from app.series import Series, SeriesLanguage, SeriesReview, SeriesVersion
from app.student import Attempt, Enrollment


def iso(value):
    return value.replace(tzinfo=timezone.utc) if value else None


def visibility(db, partner, sid, publish):
    row = db.execute(series_service.current(partner).where(Series.id == sid).with_for_update()).one_or_none()
    if not row:
        raise HTTPException(404, "Series not found")
    series, version = row
    if publish:
        if version.status not in ("approved", "unpublished"):
            raise HTTPException(409, "Only approved or unpublished series can be published")
        if version.access_type != "free":
            raise HTTPException(409, "Only free series can be published at this time")
        report = submission_service.report(db, partner, series, version, lock=True)
        if report["errors"]:
            raise HTTPException(422, report["errors"][0]["message"])
    elif version.status != "published":
        raise HTTPException(409, "Only published series can be unpublished")
    status = "published" if publish else "unpublished"
    db.add(SeriesReview(version_id=version.id, action="publish" if publish else "unpublish",
                        action_by=partner.user_id, old_status=version.status, new_status=status))
    series.updated_at = utcnow()
    version.status = status
    db.commit()
    return dict(series_id=sid, version=version.version, status=status)


def catalog():
    return (series_service.current_versions().add_columns(Partner, User.name, Exam, Stage)
            .join(Partner, Partner.id == Series.partner_id).join(User, User.id == Partner.user_id)
            .join(Exam, Exam.id == SeriesVersion.exam_id).join(Stage, Stage.id == SeriesVersion.stage_id)
            .where(SeriesVersion.status == "published", SeriesVersion.access_type == "free",
                   Partner.status == "approved", User.is_active.is_(True), User.role == "partner",
                   Exam.live.is_(True), Exam.is_active.is_(True), Stage.live.is_(True), Stage.is_active.is_(True)))


def published(db, sid, lock=False):
    query = catalog().where(Series.id == sid)
    row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if not row:
        raise HTTPException(404, "Published series not found")
    return row


def card(series, version, partner, name, exam, stage, ids):
    return dict(id=series.id, version=version.version, title=version.title, description=version.description,
                partner_id=partner.id, partner_name=partner.display_name or partner.business_name or name,
                category_id=exam.exam_category_id, exam_id=exam.id, exam=exam.name_en,
                stage_id=stage.id, stage=stage.name_en, language_ids=ids, total_tests=version.total_tests,
                total_questions=version.total_questions, validity_days=version.validity_days,
                access_type=version.access_type, has_thumbnail=bool(version.thumbnail_key))


def browse(db, filters, partner_id=None):
    stmt = catalog()
    if partner_id:
        stmt = stmt.where(Partner.id == partner_id)
    if filters.q:
        stmt = stmt.where(SeriesVersion.title.icontains(filters.q, autoescape=True))
    if filters.category_id:
        stmt = stmt.where(Exam.exam_category_id == filters.category_id)
    if filters.exam_id:
        stmt = stmt.where(Exam.id == filters.exam_id)
    if filters.language_id:
        stmt = stmt.where(SeriesVersion.id.in_(select(SeriesLanguage.version_id)
                          .where(SeriesLanguage.language_id == filters.language_id)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Series.updated_at.desc(), Series.id.desc())
                      .offset((filters.page - 1) * filters.page_size).limit(filters.page_size)).all()
    ids = series_service.languages(db, [row[1].id for row in rows])
    return dict(items=[card(*row, ids[row[1].id]) for row in rows], total=total,
                page=filters.page, page_size=filters.page_size)


def enroll(db, uid, sid):
    version = published(db, sid, lock=True)[1]
    now = utcnow()
    try:
        expires = now + timedelta(days=version.validity_days)
    except OverflowError:
        expires = datetime.max
    item = Enrollment(student_id=uid, version_id=version.id, enrolled_at=now, expires_at=expires)
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Already enrolled in this series") from None
    return dict(id=item.id, series_id=sid, expires_at=iso(expires))


def owned(uid):
    return (select(Enrollment, SeriesVersion).join(SeriesVersion, SeriesVersion.id == Enrollment.version_id)
            .where(Enrollment.student_id == uid))


def library(db, uid, eid=None):
    query = (owned(uid).add_columns(Series, Partner, User.name, Exam, Stage)
             .join(Series, Series.id == SeriesVersion.series_id)
             .join(Partner, Partner.id == Series.partner_id).join(User, User.id == Partner.user_id)
             .join(Exam, Exam.id == SeriesVersion.exam_id).join(Stage, Stage.id == SeriesVersion.stage_id))
    if eid:
        query = query.where(Enrollment.id == eid)
    rows = db.execute(query.order_by(Enrollment.id.desc())).all()
    ids = series_service.languages(db, [row[1].id for row in rows])
    now = utcnow()
    return [dict(card(series, v, p, name, exam, stage, ids[v.id]), enrollment_id=e.id,
                 enrolled_at=iso(e.enrolled_at), expires_at=iso(e.expires_at), expired=e.expires_at <= now,
                 published=v.status == "published") for e, v, series, p, name, exam, stage in rows]


def test_info(test):
    return dict(id=test.id, title=test.title, test_type=test.test_type, start_at=iso(test.start_at),
                end_at=iso(test.end_at), duration_minutes=test.duration_minutes,
                expected_question_count=test.expected_question_count, max_attempts=test.max_attempts,
                sectional_timer_enabled=test.sectional_timer_enabled, negative_marking_enabled=test.negative_marking_enabled,
                default_marks=test.default_marks, default_negative_marks=test.default_negative_marks,
                result_visibility=test.result_visibility, answer_review_visibility=test.answer_review_visibility)


def tests(db, uid, *, sid=None, tid=None, upcoming=False):
    stmt = (owned(uid).add_columns(Assessment).join(Assessment, Assessment.series_version_id == SeriesVersion.id)
            .where(Assessment.deleted_at.is_(None)))
    now = utcnow()
    if sid:
        stmt = stmt.where(SeriesVersion.series_id == sid)
    if tid:
        stmt = stmt.where(Assessment.id == tid)
    if upcoming:
        stmt = stmt.where(Assessment.start_at > now, Assessment.start_at < Enrollment.expires_at).order_by(Assessment.start_at)
    rows = db.execute(stmt.order_by(Assessment.display_order, Assessment.id)).all()
    if (sid or tid) and not rows:
        raise HTTPException(404, "Enrolled test or series not found")
    latest = {}
    for a in db.scalars(select(Attempt).where(Attempt.test_id.in_([r[2].id for r in rows]),
                        Attempt.enrollment_id.in_([r[0].id for r in rows])).order_by(Attempt.number)):
        latest[a.test_id] = a
    items = []
    for e, v, t in rows:
        a = latest.get(t.id)
        used = a.number if a else 0
        if now >= e.expires_at or (t.end_at and now >= t.end_at):
            status = "expired"
        elif t.start_at and now < t.start_at:
            status = "upcoming"
        elif a and not a.submitted_at and now < a.deadline:
            status = "in_progress"
        elif used >= t.max_attempts:
            status = "exhausted"
        else:
            status = "ready"
        items.append(dict(test_info(t), series_id=v.series_id, series_title=v.title,
                          instructions=t.instructions, status=status, attempts_used=used,
                          last_attempt_id=a.id if a else None, expires_at=iso(e.expires_at)))
    return items
