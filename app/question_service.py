"""Validate approved expertise and persist whole, immutable question revisions."""
from hashlib import sha256
import json
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.catalog import (Category, Difficulty, Exam, ExamSubject, ExamTopic, Language,
                         QuestionType, Stage, Subject, Tag, Topic)
from app.database import utcnow
from app.partner import PartnerCategory, PartnerExam, PartnerLanguage, PartnerSubject
from app.question import Question, QuestionImage, QuestionTag, QuestionTranslation, QuestionVersion

CLASSIFICATION = ("exam_id", "stage_id", "subject_id", "topic_id", "difficulty_level_id", "question_type_id")


def active(model):
    return and_(model.live.is_(True), model.is_active.is_(True))


def syllabus_topics(owner, body):
    syllabus = (select(Topic).select_from(ExamTopic)
                .join(ExamSubject, ExamSubject.id == ExamTopic.exam_subject_id)
                .join(Topic, Topic.id == ExamTopic.topic_id)
                .join(Subject, Subject.id == ExamSubject.subject_id)
                .join(Stage, Stage.id == ExamSubject.stage_id)
                .join(Exam, Exam.id == Stage.exam_id)
                .join(Category, Category.id == Exam.exam_category_id)
                .join(PartnerCategory, PartnerCategory.category_id == Category.id)
                .join(PartnerExam, PartnerExam.exam_id == Exam.id)
                .join(PartnerSubject, PartnerSubject.subject_id == Subject.id)
                .where(PartnerCategory.partner_id == owner.id, PartnerExam.partner_id == owner.id,
                       PartnerSubject.partner_id == owner.id, Subject.id == body.subject_id,
                       Topic.subject_id == Subject.id,
                       Stage.id == body.stage_id, Exam.id == body.exam_id,
                       *(active(m) for m in (Category, Exam, Stage, Subject, Topic, ExamSubject, ExamTopic))))
    return syllabus


def validate_links(db, owner, body):
    if not db.scalar(syllabus_topics(owner, body).where(Topic.id == body.topic_id)):
        raise HTTPException(422, "Choose an active syllabus within your approved expertise")
    if not db.scalar(select(Difficulty.id).where(Difficulty.id == body.difficulty_level_id, active(Difficulty))):
        raise HTTPException(422, "Invalid or inactive difficulty level")
    if not db.scalar(select(QuestionType.id).where(QuestionType.id == body.question_type_id,
                                                  QuestionType.code == "SINGLE_MCQ", active(QuestionType))):
        raise HTTPException(422, "Select an active SINGLE_MCQ question type")
    languages = {t.language_id for t in body.translations}
    available = select(Language.id).join(PartnerLanguage).where(
        PartnerLanguage.partner_id == owner.id, active(Language), Language.id.in_(languages))
    if set(db.scalars(available)) != languages:
        raise HTTPException(422, "Select active languages from your approved expertise")
    if body.tag_ids and set(db.scalars(select(Tag.id).where(
            active(Tag), Tag.id.in_(body.tag_ids)))) != set(body.tag_ids):
        raise HTTPException(422, "Invalid or inactive tag")
    images = body.image_ids()
    if images and set(db.scalars(select(QuestionImage.id).where(
            QuestionImage.partner_id == owner.id, QuestionImage.id.in_(images)))) != images:
        raise HTTPException(422, "Unknown question image")


def current(owner):
    return select(Question, QuestionVersion).join(QuestionVersion, and_(
        QuestionVersion.question_id == Question.id, QuestionVersion.version == Question.version
    )).where(Question.partner_id == owner.id, Question.deleted_at.is_(None))


def fetch(db, owner, question_id, *, lock=False):
    query = current(owner).where(Question.id == question_id)
    row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        raise HTTPException(404, "Question not found")
    return row


def describe(question, revision, *, brief=False):
    content = revision.content
    if brief:
        content = {k: content[k] for k in (*CLASSIFICATION, "tag_ids")}
        content["translations"] = [
            {k: t[k] for k in ("language_id", "question_text", "image_id")}
            for t in revision.content["translations"]]
    return dict(id=question.id, question_code=question.question_code, version=question.version,
                status="active" if question.is_active else "inactive", created_at=question.created_at,
                updated_at=question.updated_at, total_options=len(revision.content["options"]), **content)


def list_questions(db, owner, filters):
    query = current(owner)
    for key in CLASSIFICATION:
        value = getattr(filters, key)
        if value is not None:
            query = query.where(getattr(QuestionVersion, key) == value)
    if filters.status:
        query = query.where(Question.is_active.is_(filters.status == "active"))
    text = select(QuestionTranslation.version_id).where(
        QuestionTranslation.version_id == QuestionVersion.id)
    if filters.language_id:
        text = text.where(QuestionTranslation.language_id == filters.language_id)
        query = query.where(text.exists())
    if filters.q:
        query = query.where(or_(
            Question.question_code.icontains(filters.q, autoescape=True),
            text.where(QuestionTranslation.question_text.icontains(filters.q, autoescape=True)).exists()))
    if filters.tag_id:
        query = query.where(select(QuestionTag.version_id).where(
            QuestionTag.version_id == QuestionVersion.id, QuestionTag.tag_id == filters.tag_id).exists())
    total = db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    page = query.order_by(Question.id.desc()).limit(filters.page_size).offset(
        (filters.page - 1) * filters.page_size)
    return dict(items=[describe(q, v, brief=True) for q, v in db.execute(page)], total=total,
                page=filters.page, page_size=filters.page_size)


def fingerprint(body):
    # Reordering translations or changing the answer/explanation doesn't create a new question.
    def parts(group):
        return sorted((t.language_id, " ".join((getattr(t, "question_text", None)
                       or getattr(t, "text", None) or "").split()), t.image_id or 0)
                      for t in group.translations)
    values = [body.exam_id, body.stage_id, body.topic_id, parts(body), sorted(parts(o) for o in body.options)]
    return sha256(json.dumps(values).encode()).hexdigest()


def save(db, owner, body, question=None):
    validate_links(db, owner, body)
    if question is None:
        question = Question(partner_id=owner.id, question_code="QST" + uuid4().hex.upper(), version=1)
        db.add(question)
    else:
        question.version += 1
    question.fingerprint = fingerprint(body)
    payload = body.model_dump()
    try:
        db.flush()
        revision = QuestionVersion(question_id=question.id, version=question.version,
                                   content=payload, **{k: payload[k] for k in CLASSIFICATION})
        db.add(revision)
        db.flush()
        db.add_all(QuestionTranslation(version_id=revision.id, language_id=t.language_id,
                                       question_text=t.question_text) for t in body.translations)
        db.add_all(QuestionTag(version_id=revision.id, tag_id=i) for i in body.tag_ids)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.args[0] == 1062 or "UNIQUE constraint failed" in str(exc.orig):
            raise HTTPException(409, "Duplicate question or concurrent edit") from None
        raise
    return describe(question, revision)


def remove(db, question):
    question.deleted_at = utcnow()
    question.is_active = False
    question.fingerprint = None
    db.commit()
