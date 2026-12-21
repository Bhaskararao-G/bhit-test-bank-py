"""Validation, lifecycle rules and queries for the shared catalog."""
from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.catalog import (PARENTS, Exam, ExamSubject, ExamTopic, Named, Stage,
                         Subject, Topic)
from app.database import utcnow


def fetch(db, model, item_id, *, public=False, lock=False):
    stmt = select(model).where(model.id == item_id, model.live.is_(True))
    if public:
        stmt = stmt.where(model.is_active.is_(True))
    if lock:
        stmt = stmt.with_for_update()
    item = db.scalar(stmt)
    if item is None:
        raise HTTPException(404, "Record not found")
    return item


def validate_links(db, model, values, item_id=None):
    parents = {}
    for field, parent in PARENTS.get(model, {}).items():
        key = values.get(field)
        if key is None:
            continue
        row = db.scalar(select(parent).filter_by(id=key, live=True, is_active=True).with_for_update())
        if row is None:
            raise HTTPException(422, f"{field} must refer to an active record")
        parents[field] = row

    if model is ExamTopic and parents["topic_id"].subject_id != parents["exam_subject_id"].subject_id:
        raise HTTPException(422, "Topic does not belong to the mapped subject")
    if model is Topic:
        node = parents.get("parent_id")
        seen = {item_id}
        while node:
            if node.subject_id != values["subject_id"]:
                raise HTTPException(422, "Parent topic must belong to the same subject")
            if node.id in seen:
                raise HTTPException(422, "Topic hierarchy cannot contain a cycle")
            seen.add(node.id)
            node = db.get(Topic, node.parent_id) if node.parent_id else None


def ensure_unused(db, item, *, active_only):
    for child, fields in PARENTS.items():
        for field, parent in fields.items():
            if parent is not type(item):
                continue
            query = select(child.id).where(getattr(child, field) == item.id, child.live.is_(True))
            if active_only:
                query = query.where(child.is_active.is_(True))
            if db.scalar(query.limit(1).with_for_update()) is not None:
                raise HTTPException(409, f"Record is referenced by {child.__tablename__}")


def save(db, item, actor_id):
    item.updated_by = actor_id
    db.add(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Duplicate code, slug, mapping or invalid reference") from exc
    return item


def create(db, model, body, actor_id):
    values = body.model_dump(mode="json")
    validate_links(db, model, values)
    return save(db, model(**values, created_by=actor_id), actor_id)


def update(db, model, item_id, body, actor_id):
    item = fetch(db, model, item_id, lock=True)
    updates = body.model_dump(mode="json", exclude_unset=True)
    if not updates:
        raise HTTPException(422, "Specify at least one field")
    if updates.get("is_active") is False:
        ensure_unused(db, item, active_only=True)
    elif updates.get("is_active") or updates.keys() & PARENTS.get(model, {}).keys():
        values = {field: getattr(item, field) for field in PARENTS.get(model, {})}
        validate_links(db, model, values | updates, item_id)
    for key, value in updates.items():
        setattr(item, key, value)
    return save(db, item, actor_id)


def remove(db, model, item_id, actor_id):
    item = fetch(db, model, item_id, lock=True)
    ensure_unused(db, item, active_only=False)
    item.deleted_at = utcnow()
    item.live = None
    item.is_active = False
    save(db, item, actor_id)


def search_columns(model):
    if issubclass(model, Named):
        return (model.name_en, model.name_te, model.code)
    return (Subject.name_en, Subject.name_te, Subject.code, Exam.name_en, Exam.code,
            Stage.name_en, Stage.code) + ((Topic.name_en, Topic.name_te, Topic.code)
                                         if model is ExamTopic else ())


def list_records(db, model, params, public):
    stmt = select(model).where(model.live.is_(True))
    filters = params.model_dump(exclude_none=True)
    if public:
        stmt = stmt.where(model.is_active.is_(True))
    elif "is_active" in filters:
        stmt = stmt.where(model.is_active == params.is_active)

    if model in (Subject, Topic) and ("exam_id" in filters or "stage_id" in filters):
        # Subqueries keep subjects unique when multiple stages use the same subject.
        links = select(ExamSubject.subject_id).join(Stage, Stage.id == ExamSubject.stage_id)
        if model is Topic:
            links = links.with_only_columns(ExamTopic.topic_id).select_from(ExamSubject).join(
                ExamTopic, ExamTopic.exam_subject_id == ExamSubject.id
            ).where(ExamTopic.live.is_(True), ExamTopic.is_active.is_(True))
        links = links.where(ExamSubject.live.is_(True), ExamSubject.is_active.is_(True))
        if "exam_id" in filters:
            links = links.where(Stage.exam_id == params.exam_id)
        if "stage_id" in filters:
            links = links.where(Stage.id == params.stage_id)
        stmt = stmt.where(model.id.in_(links))
    if model in (ExamSubject, ExamTopic):
        if model is ExamTopic:
            stmt = stmt.join(Topic, Topic.id == ExamTopic.topic_id).join(
                ExamSubject, ExamSubject.id == ExamTopic.exam_subject_id)
        stmt = (stmt.join(Subject, Subject.id == ExamSubject.subject_id)
                .join(Stage, Stage.id == ExamSubject.stage_id).join(Exam, Exam.id == Stage.exam_id))
        if "exam_id" in filters:
            stmt = stmt.where(Stage.exam_id == params.exam_id)
        for key in ("stage_id", "subject_id"):
            if key in filters:
                stmt = stmt.where(getattr(ExamSubject, key) == filters[key])

    if "category_id" in filters:
        stmt = stmt.where(Exam.exam_category_id == params.category_id)
    for key in PARENTS.get(model, {}):
        if model is ExamSubject:
            continue  # Both mapping filters were applied above.
        if key in filters:
            stmt = stmt.where(getattr(model, key) == filters[key])
    if params.q:
        stmt = stmt.where(or_(*(col.icontains(params.q, autoescape=True)
                                for col in search_columns(model))))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    sort = getattr(model, params.sort_by)
    stmt = stmt.order_by(sort.desc() if params.order == "desc" else sort, model.id)
    rows = db.scalars(stmt.offset((params.page - 1) * params.page_size).limit(params.page_size))
    return {"items": [serialize(row, public) for row in rows], "total": total,
            "page": params.page, "page_size": params.page_size}


def serialize(item, public):
    hidden = {"live", "deleted_at"}
    if public:
        hidden.update({"created_by", "updated_by", "created_at", "updated_at"})
    return {c.name: getattr(item, c.name) for c in item.__table__.columns if c.name not in hidden}
