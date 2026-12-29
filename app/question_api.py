"""Private question bank for approved partners."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import select

from app import question_service as service, storage_service as files
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.partner import Partner
from app.partner_api import require_approved_partner
from app.question import QuestionImage
from app.question_schemas import QuestionBody, QuestionFilters, QuestionPatch
from app.schemas import success

router = APIRouter(prefix="/api/v1/partner", tags=["Partner question bank"])
Owner = Annotated[Partner, Depends(require_approved_partner)]


@router.post("/questions", status_code=201)
def create_question(body: QuestionBody, partner: Owner, db: DB):
    return success("Question created", service.save(db, partner, body))


@router.get("/questions")
def questions(filters: Annotated[QuestionFilters, Query()], partner: Owner, db: DB):
    return success("Questions", service.list_questions(db, partner, filters))


@router.get("/questions/{question_id}", responses={200: {"content": {"image/png": {}}}})
def question_details(question_id: Id, partner: Owner, db: DB, image_id: Id | None = None):
    """Return question details, or the private PNG for an attached image_id."""
    question, revision = service.fetch(db, partner, question_id)
    if image_id is None:
        return success("Question details", service.describe(question, revision))
    if image_id in QuestionBody.model_validate(revision.content).image_ids():
        image = db.scalar(select(QuestionImage).filter_by(id=image_id, partner_id=partner.id))
        if image:
            return files.download(image)
    raise HTTPException(404, "Image not found")


@router.patch("/questions/{question_id}")
def update_question(question_id: Id, body: QuestionPatch, partner: Owner, db: DB,
                    expected_version: Id | None = None):
    """Replace supplied fields. Pass expected_version to reject stale edits."""
    question, revision = service.fetch(db, partner, question_id, lock=True)
    if expected_version is not None and question.version != expected_version:
        raise HTTPException(409, "Question changed. Reload before editing")
    if not body.model_fields_set:
        raise HTTPException(422, "Specify at least one field")
    try:
        merged = QuestionBody.model_validate(revision.content | body.model_dump(exclude_unset=True))
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_input=False)[0]["msg"]) from None
    if merged.model_dump() == revision.content:
        return success("Question unchanged", service.describe(question, revision))
    return success("Question updated", service.save(db, partner, merged, question))


@router.delete("/questions/{question_id}")
def delete_question(question_id: Id, partner: Owner, db: DB):
    question, _ = service.fetch(db, partner, question_id, lock=True)
    service.remove(db, question)
    return success("Question deleted", {"id": question_id})


def set_active(db, partner, question_id, active):
    question, revision = service.fetch(db, partner, question_id, lock=True)
    if active:
        service.validate_links(db, partner, QuestionBody.model_validate(revision.content))
    question.is_active = active
    db.commit()
    return success("Question status updated", service.describe(question, revision))


@router.patch("/questions/{question_id}/activate")
def activate_question(question_id: Id, partner: Owner, db: DB):
    return set_active(db, partner, question_id, True)


@router.patch("/questions/{question_id}/deactivate")
def deactivate_question(question_id: Id, partner: Owner, db: DB):
    return set_active(db, partner, question_id, False)


@router.post("/question-images", status_code=201)
def upload_question_image(file: UploadFile, partner: Owner, db: DB):
    """Upload a JPEG or PNG and reference the returned image_id in a translation."""
    data, mime = files.read_upload(file, image_only=True)
    key = files.store(data, mime)
    image = QuestionImage(partner_id=partner.id, storage_key=key, content_type=mime)
    try:
        db.add(image)
        db.commit()
    except Exception:
        db.rollback()
        files.discard(key)
        raise
    return success("Question image uploaded", {"image_id": image.id, "content_type": mime})
