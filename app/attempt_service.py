"""Timed attempts. Published test content is immutable, including pinned question versions."""
from datetime import timedelta
from decimal import Decimal
from random import SystemRandom

from fastapi import HTTPException
from sqlalchemy import select

from app import assignment_service
from app.assessment import Assessment
from app.assignment import Assignment
from app.database import utcnow
from app.question import Question, QuestionVersion
from app.section import Section
from app.series import SeriesVersion
from app.student import Attempt, Enrollment, Response
from app.student_library import iso, owned

rng = SystemRandom()


def query(uid):
    return (select(Attempt, Assessment, SeriesVersion)
            .join(Enrollment, Enrollment.id == Attempt.enrollment_id)
            .join(Assessment, Assessment.id == Attempt.test_id)
            .join(SeriesVersion, SeriesVersion.id == Enrollment.version_id)
            .where(Enrollment.student_id == uid))


def content(test):
    return (select(Assignment, Question, QuestionVersion, Section)
            .join(Question, Question.id == Assignment.question_id)
            .join(QuestionVersion, QuestionVersion.id == Assignment.question_version_id)
            .join(Section, Section.id == Assignment.section_id)
            .where(Assignment.test_id == test.id, Section.deleted_at.is_(None)))


def responses(db, a, test, lock=False):
    stmt = (content(test).add_columns(Response).join(Response, Response.assignment_id == Assignment.id)
            .where(Response.attempt_id == a.id).order_by(Response.position))
    return db.execute(stmt.with_for_update() if lock else stmt).all()


def start(db, uid, tid):
    stmt = (owned(uid).add_columns(Assessment).join(Assessment, Assessment.series_version_id == SeriesVersion.id)
            .where(Assessment.id == tid, Assessment.deleted_at.is_(None)).with_for_update())
    row = db.execute(stmt).one_or_none()
    if not row:
        raise HTTPException(404, "Enrolled test not found")
    enrollment, version, test = row
    last = db.scalar(select(Attempt).filter_by(enrollment_id=enrollment.id, test_id=tid)
                     .order_by(Attempt.number.desc()).limit(1).with_for_update())
    now = utcnow()
    if last and not last.submitted_at:
        if now < last.deadline:
            return summary(last, test, version, now)
        finish(db, last, test, now)
    if now >= enrollment.expires_at or (test.end_at and now >= test.end_at):
        raise HTTPException(409, "Test or enrollment has expired")
    if test.start_at and now < test.start_at:
        raise HTTPException(409, "The scheduled test has not started")
    if last and last.number >= test.max_attempts:
        raise HTTPException(409, "Attempt limit reached")
    deadline = min(now + timedelta(minutes=test.duration_minutes), enrollment.expires_at,
                   test.end_at or enrollment.expires_at)
    a = Attempt(enrollment_id=enrollment.id, test_id=tid, number=1 if not last else last.number + 1,
                started_at=now, deadline=deadline)
    db.add(a)
    db.flush()
    groups = {}
    for link, _, revision, section in db.execute(content(test).order_by(
            Section.display_order, Section.id, Assignment.display_order, Assignment.id)):
        groups.setdefault(section.id, []).append((link, revision))
    position = 0
    for group in groups.values():
        if test.shuffle_questions:
            rng.shuffle(group)
        for link, revision in group:
            keys = [option["key"] for option in revision.content["options"]]
            if test.shuffle_options:
                rng.shuffle(keys)
            position += 1
            db.add(Response(attempt_id=a.id, assignment_id=link.id, position=position, option_order="".join(keys)))
    if position != test.expected_question_count or not position:
        raise HTTPException(409, "Incomplete test")
    db.commit()
    return summary(a, test, version, now)


def available(policy, test, now):
    return policy in ("immediate", "after_submission") or (
        policy == "after_test_end" and test.end_at is not None and now >= test.end_at)


def summary(a, t, v, now):
    done = bool(a.submitted_at)
    result = done and available(t.result_visibility, t, now)
    solutions = done and available(t.answer_review_visibility, t, now)
    item = dict(id=a.id, test_id=t.id, title=t.title, series_id=v.series_id, series_title=v.title,
                number=a.number, started_at=iso(a.started_at), deadline=iso(a.deadline),
                submitted_at=iso(a.submitted_at), server_time=iso(now), end_at=iso(t.end_at),
                status="submitted" if done else "in_progress", result_available=result,
                solutions_available=solutions, result_visibility=t.result_visibility,
                answer_review_visibility=t.answer_review_visibility)
    if result:
        item["result"] = a.result
    return item


def empty_score():
    return dict(correct=0, incorrect=0, unanswered=0, score=Decimal(0), maximum=Decimal(0))


def finalize_score(score):
    attempted = score["correct"] + score["incorrect"]
    return dict(score, attempted=attempted, accuracy=round(100 * score["correct"] / attempted, 2) if attempted else 0,
                score=str(score["score"]), maximum=str(score["maximum"]))


def finish(db, a, test, now):
    if a.submitted_at:
        return
    totals = empty_score()
    sections = {}
    for link, question, revision, section, answer in responses(db, a, test, lock=True):
        item = assignment_service.describe(test, section, link, question, revision)
        correct = answer.selected == revision.content["correct_option"]
        outcome = "unanswered" if answer.selected is None else "correct" if correct else "incorrect"
        part = sections.setdefault(section.id, dict(empty_score(), section_id=section.id,
                                                   title=section.title, subject_id=section.subject_id))
        for score in (part, totals):
            score[outcome] += 1
            score["maximum"] += item["marks"]
            if answer.selected:
                score["score"] += item["marks"] if correct else -item["negative_marks"]
    a.submitted_at = min(now, a.deadline)
    a.result = dict(finalize_score(totals), sections=[finalize_score(s) for s in sections.values()],
                    elapsed_seconds=int((a.submitted_at - a.started_at).total_seconds()))
    db.flush()


def fetch(db, uid, aid, *, submit=False):
    row = db.execute(query(uid).where(Attempt.id == aid).with_for_update()).one_or_none()
    if not row:
        raise HTTPException(404, "Attempt not found")
    a, t, v = row
    now = utcnow()
    if not a.submitted_at and (submit or now >= a.deadline):
        finish(db, a, t, now)
        db.commit()
    return a, t, v, now


def history(db, uid):
    now = utcnow()
    # Finalize abandoned sessions at their deadline even if the client closed.
    due = query(uid).where(Attempt.submitted_at.is_(None), Attempt.deadline <= now)
    for attempt, test, _ in db.execute(due.order_by(Attempt.id).with_for_update()).all():
        finish(db, attempt, test, now)
    db.commit()
    return [summary(a, t, v, now) for a, t, v in db.execute(query(uid).order_by(Attempt.id.desc()))]


def window(db, a, test, now):
    if not test.sectional_timer_enabled:
        return None, a.deadline
    end = a.started_at
    for section in db.scalars(select(Section).filter_by(test_id=test.id, deleted_at=None)
                              .order_by(Section.display_order, Section.id)):
        end += timedelta(minutes=section.duration_minutes)
        if now < end:
            return section.id, min(end, a.deadline)
    raise HTTPException(409, "All sections have closed")


def save(db, uid, aid, qid, changes):
    a, test, _, now = fetch(db, uid, aid)
    if a.submitted_at:
        raise HTTPException(409, "Attempt is closed")
    row = db.execute(select(Response, Assignment).join(Assignment, Assignment.id == Response.assignment_id)
                     .where(Response.attempt_id == aid, Assignment.question_id == qid).with_for_update()).one_or_none()
    if not row:
        raise HTTPException(404, "Question not found in this attempt")
    answer, link = row
    active, _ = window(db, a, test, now)
    if active and link.section_id != active:
        raise HTTPException(409, "This section is not active")
    if "selected" in changes:
        selected = changes["selected"]
        if selected is not None and selected not in answer.option_order:
            raise HTTPException(422, "Invalid option")
        answer.selected = selected
    if "flagged" in changes:
        answer.flagged = changes["flagged"]
    db.commit()
    return dict(question_id=qid, selected=answer.selected, flagged=answer.flagged)


def paper(db, uid, aid, *, solutions=False, image_id=None):
    a, test, version, now = fetch(db, uid, aid)
    info = summary(a, test, version, now)
    if solutions and not info["solutions_available"]:
        raise HTTPException(403, "Answer review is not available")
    if not solutions and a.submitted_at:
        raise HTTPException(409, "Attempt is closed")
    active, end = (None, None) if solutions else window(db, a, test, now)
    rows = responses(db, a, test, lock=True)
    visible = [r for r in rows if not active or r[3].id == active]
    if image_id:
        return assignment_service.assigned_image(db, (r[:3] for r in visible), image_id)
    questions = []
    for link, q, rev, section, answer in visible:
        item = assignment_service.describe(test, section, link, q, rev)
        content_data = rev.content
        options = {o["key"]: o for o in content_data["options"]}
        # Explicit allow-list. The partner preview includes private explanations and answer keys.
        translations = [{k: t.get(k) for k in ("language_id", "question_text", "image_id")}
                        for t in content_data["translations"]]
        data = dict(question_id=q.id, section_id=section.id, section=section.title, position=answer.position,
                    marks=item["marks"], negative_marks=item["negative_marks"], selected=answer.selected,
                    flagged=answer.flagged, translations=translations, options=[options[k] for k in answer.option_order])
        if solutions:
            data.update(correct_option=content_data["correct_option"], translations=content_data["translations"])
        questions.append(data)
    return dict(info, questions=questions, section_deadline=iso(end), active_section_id=active,
                total=len(rows), answered=sum(r[-1].selected is not None for r in rows),
                flagged=sum(r[-1].flagged for r in rows))
