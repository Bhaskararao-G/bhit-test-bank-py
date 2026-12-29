"""Question selection and revision-pinned assignments for partner tests."""
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import assessment_service, question_service, series_service, storage_service
from app.assessment import Assessment
from app.assignment import Assignment
from app.catalog import Difficulty, ExamSubject, ExamTopic, Language, QuestionType, Topic
from app.database import utcnow
from app.partner import PartnerLanguage
from app.question import Question, QuestionImage, QuestionTranslation, QuestionVersion
from app.question_schemas import QuestionBody
from app.question_service import active
from app.section import Section
from app.section_rules import validate_subjects


def context(db, partner, *, section_id=None, assignment_id=None, edit=True):
    query = (assessment_service.current(partner).add_columns(Section)
             .join(Section, Section.test_id == Assessment.id).where(Section.deleted_at.is_(None)))
    if assignment_id is not None:
        query = query.join(Assignment, Assignment.section_id == Section.id).where(Assignment.id == assignment_id)
    else:
        query = query.where(Section.id == section_id)
    row = db.execute(query.with_for_update() if edit else query).one_or_none()
    if row is None:
        raise HTTPException(404, "Section or assigned question not found")
    if edit:
        series_service.require_editable(row[1])
    return row


def mappings(db, section, *, lock=False):
    query = (select(Assignment).where(Assignment.section_id == section.id)
             .order_by(Assignment.display_order, Assignment.id))
    return list(db.scalars(query.with_for_update() if lock else query))


def eligible(db, partner, version, section):
    validate_subjects(db, partner, version.stage_id, {section.subject_id})
    languages = series_service.languages(db, [version.id], lock=True)[version.id]
    available = select(Language.id).join(PartnerLanguage).where(
        PartnerLanguage.partner_id == partner.id, active(Language), Language.id.in_(languages))
    if not languages or set(db.scalars(available)) != set(languages):
        raise HTTPException(422, "Series languages must be active and approved for this partner")
    translated = (select(QuestionTranslation.version_id)
                  .where(QuestionTranslation.language_id.in_(languages))
                  .group_by(QuestionTranslation.version_id).having(func.count() == len(languages)))
    return (question_service.current(partner)
            .join(Topic, Topic.id == QuestionVersion.topic_id)
            .join(ExamTopic, ExamTopic.topic_id == Topic.id)
            .join(ExamSubject, ExamSubject.id == ExamTopic.exam_subject_id)
            .join(Difficulty, Difficulty.id == QuestionVersion.difficulty_level_id)
            .join(QuestionType, QuestionType.id == QuestionVersion.question_type_id)
            .where(Question.is_active.is_(True), QuestionVersion.exam_id == version.exam_id,
                   QuestionVersion.stage_id == version.stage_id, QuestionVersion.subject_id == section.subject_id,
                   ExamSubject.stage_id == version.stage_id, ExamSubject.subject_id == section.subject_id,
                   Topic.subject_id == section.subject_id, QuestionVersion.id.in_(translated),
                   QuestionType.code == "SINGLE_MCQ", active(QuestionType), active(Difficulty),
                   active(Topic), active(ExamTopic), active(ExamSubject)))


def describe(test, section, link, question, revision):
    marks = section.marks_per_question if link.marks is None else link.marks
    penalty = section.negative_marks if link.negative_marks is None else link.negative_marks
    return dict(id=link.id, test_id=test.id, section_id=section.id, display_order=link.display_order,
                question_id=link.question_id, question_code=question.question_code,
                question_version_id=revision.id, version=revision.version,
                marks=test.default_marks if marks is None else marks,
                negative_marks=test.default_negative_marks if penalty is None else penalty,
                inherits_marks=link.marks is None, inherits_negative_marks=link.negative_marks is None,
                question=revision.content)


def assigned_image(db, rows, image_id):
    for _, question, revision in rows:
        if image_id in QuestionBody.model_validate(revision.content).image_ids():
            image = db.scalar(select(QuestionImage).filter_by(id=image_id, partner_id=question.partner_id))
            if image:
                return storage_service.download(image)
    raise HTTPException(404, "Image not found")


def contents(db, test, section, *, image_id=None, lock=False):
    query = (select(Assignment, Question, QuestionVersion)
             .join(Question, Question.id == Assignment.question_id)
             .join(QuestionVersion, QuestionVersion.id == Assignment.question_version_id)
             .where(Assignment.section_id == section.id).order_by(Assignment.display_order))
    rows = db.execute(query.with_for_update() if lock else query).all()
    if image_id is not None:
        return assigned_image(db, rows, image_id)
    items = [describe(test, section, *row) for row in rows]
    return dict(test_id=test.id, section_id=section.id, items=items, total=len(items),
                remaining_questions=section.expected_question_count - len(items),
                total_marks=sum(item["marks"] for item in items))


def finish(db, series, test, section):
    series.updated_at = test.updated_at = section.updated_at = utcnow()
    db.flush()
    result = contents(db, test, section, lock=True)
    db.commit()
    return result


def add(db, partner, section_id, body):
    series, version, test, section = context(db, partner, section_id=section_id)
    used = select(Assignment.id).where(Assignment.test_id == test.id,
                                       Assignment.question_id.in_(body.question_ids)).limit(1)
    if db.scalar(used.with_for_update()):
        raise HTTPException(409, "A selected question is already assigned to this test")
    existing = mappings(db, section, lock=True)
    if len(existing) + len(body.question_ids) > section.expected_question_count:
        raise HTTPException(422, "Selection exceeds remaining section capacity")
    query = eligible(db, partner, version, section).where(Question.id.in_(body.question_ids))
    revisions = {q.id: v for q, v in db.execute(query.with_for_update())}
    if len(revisions) != len(body.question_ids):
        raise HTTPException(422, "Choose active questions matching the section syllabus and all series languages")
    for position, key in enumerate(body.question_ids, len(existing) + 1):
        revision = revisions[key]
        if body.expected_versions and revision.version != body.expected_versions[key]:
            raise HTTPException(409, "A question changed. Review the selection again")
        db.add(Assignment(test_id=test.id, section_id=section.id, question_id=key,
                          question_version_id=revision.id, display_order=position))
    try:
        return finish(db, series, test, section)
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.args[0] == 1062 or "UNIQUE constraint failed" in str(exc.orig):
            raise HTTPException(409, "Question already assigned to this test") from None
        raise


def propose(db, partner, section_id, body):
    _, version, test, section = context(db, partner, section_id=section_id)
    remaining = section.expected_question_count - len(mappings(db, section, lock=True))
    if sum(d.count for d in body.difficulty_distribution) > remaining:
        raise HTTPException(422, "Selection exceeds remaining section capacity")
    used = select(Assignment.question_id).where(Assignment.test_id == test.id)
    query = eligible(db, partner, version, section).where(Question.id.not_in(used))
    if body.topic_ids:
        topics = (select(Topic.id).join(ExamTopic, ExamTopic.topic_id == Topic.id)
                  .join(ExamSubject, ExamSubject.id == ExamTopic.exam_subject_id)
                  .where(Topic.id.in_(body.topic_ids), Topic.subject_id == section.subject_id,
                         ExamSubject.stage_id == version.stage_id, ExamSubject.subject_id == section.subject_id,
                         active(Topic), active(ExamTopic), active(ExamSubject)))
        if set(db.scalars(topics)) != set(body.topic_ids):
            raise HTTPException(422, "Choose active topics from the section syllabus")
        query = query.where(QuestionVersion.topic_id.in_(body.topic_ids))
    levels = {level.difficulty_level_id for level in body.difficulty_distribution}
    if set(db.scalars(select(Difficulty.id).where(Difficulty.id.in_(levels), active(Difficulty)))) != levels:
        raise HTTPException(422, "Choose active difficulty levels")
    random_order = func.random() if db.get_bind().dialect.name == "sqlite" else func.rand()
    items, shortages = [], []
    for level in body.difficulty_distribution:
        candidates = query.where(QuestionVersion.difficulty_level_id == level.difficulty_level_id)
        rows = db.execute(candidates.order_by(random_order).limit(level.count)).all()
        if len(rows) < level.count:
            shortages.append(dict(difficulty_level_id=level.difficulty_level_id,
                                  requested=level.count, available=len(rows), missing=level.count - len(rows)))
        items.extend(question_service.describe(q, v) for q, v in rows)
    selection = None if shortages else dict(question_ids=[item["id"] for item in items],
                                            expected_versions={item["id"]: item["version"] for item in items})
    return dict(section_id=section.id, remaining_questions=remaining, items=items, shortages=shortages,
                can_apply=not shortages, selection=selection)


def change(db, partner, assignment_id, body=None):
    series, _, test, section = context(db, partner, assignment_id=assignment_id)
    rows = mappings(db, section, lock=True)
    target = next(link for link in rows if link.id == assignment_id)
    if body is None:
        db.delete(target)
        rows.remove(target)
        for position, link in enumerate(rows, 1):
            link.display_order = position
    else:
        if not body.model_fields_set:
            raise HTTPException(422, "Specify marks or negative_marks")
        if body.negative_marks and not test.negative_marking_enabled:
            raise HTTPException(422, "Enable negative marking on the test first")
        for key, value in body.model_dump(exclude_unset=True).items():
            setattr(target, key, value)
    return finish(db, series, test, section)


def reorder(db, partner, section_id, ids):
    series, _, test, section = context(db, partner, section_id=section_id)
    links = {link.id: link for link in mappings(db, section, lock=True)}
    if links.keys() != set(ids):
        raise HTTPException(422, "Supply all assignment IDs for this section exactly once")
    for position, key in enumerate(ids, 1):
        links[key].display_order = position
    return finish(db, series, test, section)
