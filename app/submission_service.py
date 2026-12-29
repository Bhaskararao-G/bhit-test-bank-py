"""Read and validate the current series revision using its assigned question snapshots."""
from collections import defaultdict

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app import assessment_service, assignment_service, section_service, series_service
from app.assessment import Assessment
from app.assessment_schemas import AssessmentBody
from app.assignment import Assignment
from app.catalog import Difficulty, ExamSubject, ExamTopic, QuestionType, Topic
from app.database import utcnow
from app.question import Question, QuestionVersion
from app.question_schemas import QuestionBody
from app.question_service import active
from app.section import Section
from app.section_rules import allowed_subjects, validate_allocation
from app.section_schemas import SectionBody
from app.series import SeriesReview, SeriesVersion
from app.series_schemas import SeriesBody

ACTIONS = {"draft": "submit", "rejected": "resubmit"}


def load_content(db, partner, version, lock):
    """Load each level once. A submit reads the locked rows after acquiring the partner lock."""
    def read(query):
        return db.execute(query.with_for_update() if lock else query)

    test_query = select(Assessment).where(Assessment.series_version_id == version.id,
                                          Assessment.deleted_at.is_(None))
    tests = read(test_query.order_by(Assessment.display_order, Assessment.id)).scalars().all()
    sections = defaultdict(list)
    assignments = defaultdict(list)
    if tests:
        section_query = select(Section).where(Section.test_id.in_([t.id for t in tests]),
                                              Section.deleted_at.is_(None))
        rows = read(section_query.order_by(Section.display_order, Section.id)).scalars().all()
        for section in rows:
            sections[section.test_id].append(section)
        if rows:
            query = (select(Assignment, Question, QuestionVersion)
                     .join(Question, Question.id == Assignment.question_id)
                     .join(QuestionVersion, QuestionVersion.id == Assignment.question_version_id)
                     .where(Assignment.section_id.in_([s.id for s in rows]),
                            Question.partner_id == partner.id, QuestionVersion.question_id == Question.id)
                     .order_by(Assignment.display_order, Assignment.id))
            for row in read(query):
                assignments[row[0].section_id].append(row)
    return tests, sections, assignments


def catalog(db, partner, version, sections):
    subject_ids = {s.subject_id for group in sections.values() for s in group}
    subjects = allowed_subjects(db, partner, version.stage_id, subject_ids)
    topics = (select(Topic.subject_id, Topic.id).join(ExamTopic, ExamTopic.topic_id == Topic.id)
              .join(ExamSubject, ExamSubject.id == ExamTopic.exam_subject_id)
              .where(ExamSubject.stage_id == version.stage_id, ExamSubject.subject_id == Topic.subject_id,
                     Topic.subject_id.in_(subjects), active(Topic), active(ExamSubject), active(ExamTopic)))
    difficulties = select(Difficulty.id).where(active(Difficulty))
    types = select(QuestionType.id).where(active(QuestionType), QuestionType.code == "SINGLE_MCQ")
    return subjects, set(db.execute(topics).tuples()), set(db.scalars(difficulties)), set(db.scalars(types))


def question_error(test, section, row, version, languages, lookup):
    link, question, revision = row
    _, topics, difficulties, types = lookup
    if link.test_id != test.id or revision.exam_id != version.exam_id or revision.stage_id != version.stage_id:
        return "Question does not belong to this test's exam and stage"
    if revision.subject_id != section.subject_id or (section.subject_id, revision.topic_id) not in topics:
        return "Question is outside the active section syllabus"
    if revision.difficulty_level_id not in difficulties or revision.question_type_id not in types:
        return "Question difficulty or type is unavailable"
    if not question.is_active or question.deleted_at is not None:
        return "Replace the inactive or deleted bank question before submitting"
    if link.marks is not None and link.marks <= 0:
        return "Question marks must be positive"
    if link.negative_marks and (link.negative_marks < 0 or not test.negative_marking_enabled):
        return "Invalid negative marks for this test"
    try:
        content = QuestionBody.model_validate(revision.content)
    except ValidationError:
        return "The assigned question revision has invalid content or answer options"
    if not languages.issubset(t.language_id for t in content.translations):
        return "Question is missing a required translation"
    return None


def check_test(test, sections, assignments, version, languages, lookup, now):
    errors = []

    def issue(message, section=None, link=None):
        error = dict(test_id=test.id, message=message)
        if section is not None:
            error["section_id"] = section.id
        if link is not None:
            error.update(question_id=link.question_id, assignment_id=link.id)
        errors.append(error)

    try:
        AssessmentBody.model_validate(assessment_service.fields(test))
    except ValidationError as exc:
        issue(exc.errors(include_input=False)[0]["msg"])
    if test.end_at and test.end_at <= now:
        issue("The scheduled test has already closed")
    if test.is_free_preview and version.access_type != "paid":
        issue("Only a paid series can contain a free preview")
    if not sections:
        issue("Add at least one section")
        return errors
    try:
        validate_allocation(test, sections)
    except HTTPException as exc:
        issue(exc.detail)
    count = sum(s.expected_question_count for s in sections)
    if count < test.expected_question_count:
        issue(f"Allocated {count} of {test.expected_question_count} questions to sections")
    minutes = sum(s.duration_minutes or 0 for s in sections)
    if test.sectional_timer_enabled and minutes < test.duration_minutes:
        issue(f"Allocated {minutes} of {test.duration_minutes} minutes to timed sections")
    seen = set()
    for section in sections:
        try:
            SectionBody.model_validate(section, from_attributes=True)
        except ValidationError as exc:
            issue(exc.errors(include_input=False)[0]["msg"], section)
        if section.subject_id not in lookup[0]:
            issue("Subject is outside the active syllabus or approved expertise", section)
        rows = assignments[section.id]
        if len(rows) != section.expected_question_count:
            issue(f"Expected {section.expected_question_count} questions, found {len(rows)}", section)
        for row in rows:
            link = row[0]
            if link.question_id in seen:
                issue("Duplicate question in this test", section, link)
            seen.add(link.question_id)
            error = question_error(test, section, row, version, languages, lookup)
            if error:
                issue(error, section, link)
    return errors


def report(db, partner, series, version, *, lock=False):
    ids = series_service.languages(db, [version.id], lock=lock)[version.id]
    errors = []
    try:
        body = SeriesBody.model_validate(series_service.fields(version, ids))
        series_service.validate_links(db, partner, body)
    except ValidationError as exc:
        errors.append(dict(message=exc.errors(include_input=False)[0]["msg"]))
    except HTTPException as exc:
        errors.append(dict(message=exc.detail))

    tests, sections, assignments = load_content(db, partner, version, lock)
    if not tests:
        errors.append(dict(message="Add at least one test"))
    lookup = catalog(db, partner, version, sections)
    valid = 0
    now = utcnow()
    for test in tests:
        issues = check_test(test, sections[test.id], assignments, version, set(ids), lookup, now)
        errors.extend(issues)
        if not issues:
            valid += 1
    action = ACTIONS.get(version.status)
    return dict(series_id=series.id, version=version.version, status=version.status,
                can_submit=action is not None and not errors, action=action,
                total_tests=len(tests), valid_tests=valid, invalid_tests=len(tests) - valid,
                errors=errors)


def preview(db, partner, series_id):
    series, version = series_service.fetch(db, partner, series_id)
    return preview_version(db, partner, series, version)


def preview_version(db, partner, series, version):
    ids = series_service.languages(db, [version.id])[version.id]
    result = series_service.describe(series, version, ids)
    tests, sections, assignments = load_content(db, partner, version, False)
    result["tests"] = []
    for test in tests:
        item = assessment_service.describe(series, test)
        item.update(sections=[], assigned_questions=0, assigned_marks=0)
        for section in sections[test.id]:
            rows = assignments[section.id]
            overrides = [link.marks for link, _, _ in rows if link.marks is not None]
            stats = {section.id: (len(rows), len(overrides), sum(overrides))}
            detail = section_service.describe(test, section, stats)
            detail["questions"] = [assignment_service.describe(test, section, *row) for row in rows]
            item["sections"].append(detail)
            item["assigned_questions"] += len(rows)
            item["assigned_marks"] += detail["assigned_marks"]
        result["tests"].append(item)
    return result


def submit(db, partner, series_id, action):
    series, version = series_service.fetch(db, partner, series_id, edit=True)
    if ACTIONS.get(version.status) != action:
        raise HTTPException(409, "Use submit for drafts and resubmit for rejected series")
    readiness = report(db, partner, series, version, lock=True)
    if not readiness["can_submit"]:
        return readiness
    now = utcnow()
    event = SeriesReview(version_id=version.id, action=action, action_by=partner.user_id,
                         old_status=version.status, new_status="pending_review", created_at=now)
    db.add(event)
    version.status = event.new_status
    series.updated_at = version.submitted_at = now
    db.commit()
    return dict(series_id=series.id, version=version.version, status=version.status,
                submitted_at=version.submitted_at, review_id=event.id)


def history(db, partner, series_id):
    series, _ = series_service.fetch(db, partner, series_id)
    query = (select(SeriesReview, SeriesVersion.version).join(SeriesVersion)
             .where(SeriesVersion.series_id == series.id).order_by(SeriesReview.id))
    return [dict(id=event.id, version=number, action=event.action, old_status=event.old_status,
                 new_status=event.new_status, reason=event.reason, created_at=event.created_at)
            for event, number in db.execute(query)]
