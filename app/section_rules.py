"""Rules shared by section writes and edits to their parent test or series."""
from fastapi import HTTPException
from sqlalchemy import select

from app.assessment import Assessment
from app.catalog import Category, Exam, ExamSubject, Stage, Subject
from app.partner import PartnerSubject
from app.section import Section


def sections(db, test_id, *, lock=False):
    query = select(Section).where(Section.test_id == test_id, Section.deleted_at.is_(None)
                                   ).order_by(Section.display_order, Section.id)
    return list(db.scalars(query.with_for_update() if lock else query))


def validate_allocation(test, rows):
    if sum(row.expected_question_count for row in rows) > test.expected_question_count:
        raise HTTPException(422, "Section question counts exceed the test question count")
    if test.sectional_timer_enabled and any(row.duration_minutes is None for row in rows):
        raise HTTPException(422, "Provide duration_minutes for every timed section")
    if sum(row.duration_minutes or 0 for row in rows) > test.duration_minutes:
        raise HTTPException(422, "Section durations exceed the test duration")
    if not test.negative_marking_enabled and any(row.negative_marks for row in rows):
        raise HTTPException(422, "Section penalties require negative marking on the test")


def allowed_subjects(db, partner, stage_id, subject_ids):
    if not subject_ids:
        return set()
    allowed = (select(Subject.id).join(PartnerSubject, PartnerSubject.subject_id == Subject.id)
               .join(ExamSubject, ExamSubject.subject_id == Subject.id)
               .join(Stage, Stage.id == ExamSubject.stage_id)
               .join(Exam, Exam.id == Stage.exam_id)
               .join(Category, Category.id == Exam.exam_category_id)
               .where(PartnerSubject.partner_id == partner.id, Stage.id == stage_id,
                      Subject.id.in_(subject_ids),
                      *(model.live.is_(True) for model in (Subject, ExamSubject, Stage, Exam, Category)),
                      *(model.is_active.is_(True) for model in (Subject, ExamSubject, Stage, Exam, Category))))
    return set(db.scalars(allowed))


def validate_subjects(db, partner, stage_id, subject_ids):
    if allowed_subjects(db, partner, stage_id, subject_ids) != subject_ids:
        raise HTTPException(422, "Choose active subjects in your expertise mapped to the exam stage")


def validate_stage_change(db, partner, version, stage_id):
    subjects = select(Section.subject_id).join(Assessment, Assessment.id == Section.test_id).where(
        Assessment.series_version_id == version.id, Assessment.deleted_at.is_(None),
        Section.deleted_at.is_(None)).with_for_update()
    validate_subjects(db, partner, stage_id, set(db.scalars(subjects)))
