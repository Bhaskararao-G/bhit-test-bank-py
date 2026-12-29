"""Partner-owned section operations. All mutations hold the parent test lock."""
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app import assessment_service, series_service
from app.assessment import Assessment
from app.assignment import Assignment
from app.database import utcnow
from app.section import Section
from app.section_rules import sections, validate_allocation, validate_subjects


def allocation_stats(db, test_id):
    query = (select(Assignment.section_id, func.count(), func.count(Assignment.marks),
                    func.sum(Assignment.marks))
             .where(Assignment.test_id == test_id).group_by(Assignment.section_id))
    return {key: (n, overrides, total or 0) for key, n, overrides, total in db.execute(query)}


def describe(test, item, stats):
    marks = test.default_marks if item.marks_per_question is None else item.marks_per_question
    penalty = test.default_negative_marks if item.negative_marks is None else item.negative_marks
    count, overrides, points = stats.get(item.id, (0, 0, 0))
    return dict(id=item.id, test_id=item.test_id, title=item.title, subject_id=item.subject_id,
                display_order=item.display_order, expected_question_count=item.expected_question_count,
                duration_minutes=item.duration_minutes, marks_per_question=marks, negative_marks=penalty,
                inherits_marks=item.marks_per_question is None, inherits_negative_marks=item.negative_marks is None,
                assigned_questions=count, remaining_questions=item.expected_question_count - count,
                assigned_marks=points + marks * (count - overrides),
                total_marks=points + marks * (item.expected_question_count - overrides))


def listing(db, test, rows):
    stats = allocation_stats(db, test.id)
    items = [describe(test, row, stats) for row in rows]
    minutes = sum(row.duration_minutes or 0 for row in rows)
    questions = sum(row.expected_question_count for row in rows)
    return dict(test_id=test.id, items=items, total=len(rows), total_questions=questions,
                assigned_questions=sum(item["assigned_questions"] for item in items),
                assigned_marks=sum(item["assigned_marks"] for item in items),
                total_marks=sum(item["total_marks"] for item in items),
                remaining_questions=test.expected_question_count - questions,
                sectional_timer_enabled=test.sectional_timer_enabled, total_minutes=minutes,
                remaining_minutes=test.duration_minutes - minutes if test.sectional_timer_enabled else None)


def list_sections(db, partner, test_id):
    _, _, test = assessment_service.fetch(db, partner, test_id)
    return listing(db, test, sections(db, test.id))


def editable_section(db, partner, section_id):
    query = (assessment_service.current(partner).add_columns(Section)
             .join(Section, Section.test_id == Assessment.id)
             .where(Section.id == section_id, Section.deleted_at.is_(None)))
    result = db.execute(query.with_for_update()).one_or_none()
    if result is None:
        raise HTTPException(404, "Section not found")
    series, version, test, item = result
    series_service.require_editable(version)
    rows = sections(db, test.id, lock=True)
    return series, version, test, rows, item


def commit_order(db, series, test, rows):
    for position, row in enumerate(rows, 1):
        row.display_order = position
    series.updated_at = test.updated_at = utcnow()
    db.commit()


def save(db, partner, body, *, test_id=None, section_id=None):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Specify at least one field")
    if section_id is None:
        series, version, test = assessment_service.fetch(db, partner, test_id, edit=True)
        rows = sections(db, test.id, lock=True)
        item = Section(test_id=test.id)
    else:
        series, version, test, rows, item = editable_section(db, partner, section_id)
        rows.remove(item)
        assigned = list(db.scalars(select(Assignment.id).where(
            Assignment.section_id == section_id).with_for_update()))
        if assigned and changes.get("subject_id", item.subject_id) != item.subject_id:
            raise HTTPException(409, "Remove assigned questions before changing the subject")
        if changes.get("expected_question_count", item.expected_question_count) < len(assigned):
            raise HTTPException(409, "Section capacity cannot be less than the assigned question count")

    position = changes.pop("display_order", item.display_order)
    if position is None:
        position = len(rows) + 1
    if position > len(rows) + 1:
        raise HTTPException(422, "Display order exceeds the number of sections")
    for key, value in changes.items():
        setattr(item, key, value)
    rows.insert(position - 1, item)
    validate_allocation(test, rows)
    with db.no_autoflush:
        validate_subjects(db, partner, version.stage_id, {item.subject_id})
    db.add(item)
    commit_order(db, series, test, rows)
    return describe(test, item, allocation_stats(db, test.id))


def remove(db, partner, section_id):
    series, _, test, rows, item = editable_section(db, partner, section_id)
    rows.remove(item)
    db.execute(delete(Assignment).where(Assignment.section_id == section_id))
    item.deleted_at = utcnow()
    commit_order(db, series, test, rows)
    return {"id": section_id}


def reorder(db, partner, test_id, section_ids):
    series, _, test = assessment_service.fetch(db, partner, test_id, edit=True)
    by_id = {row.id: row for row in sections(db, test.id, lock=True)}
    if set(section_ids) != by_id.keys():
        raise HTTPException(422, "Supply all current section IDs belonging to this test")
    rows = [by_id[key] for key in section_ids]
    commit_order(db, series, test, rows)
    return listing(db, test, rows)
