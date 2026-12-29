"""Private question mapping operations for approved partners."""
from typing import Annotated

from fastapi import APIRouter, Depends

from app import assignment_service as service
from app.assignment_schemas import AddQuestions, AssignmentMarks, AssignmentOrder, AutoSelect
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.partner import Partner
from app.partner_api import require_approved_partner
from app.schemas import success

router = APIRouter(prefix="/api/v1/partner", tags=["Partner test questions"])
Owner = Annotated[Partner, Depends(require_approved_partner)]


@router.post("/test-sections/{section_id}/questions", status_code=201)
def add_questions(section_id: Id, body: AddQuestions, partner: Owner, db: DB):
    """Append a batch in request order. Pass expected_versions to confirm reviewed revisions."""
    return success("Questions assigned", service.add(db, partner, section_id, body))


@router.get("/test-sections/{section_id}/questions",
            responses={200: {"content": {"image/png": {}}}})
def list_questions(section_id: Id, partner: Owner, db: DB, image_id: Id | None = None):
    """Return assigned revisions or download a private image from those revisions."""
    _, _, test, section = service.context(db, partner, section_id=section_id, edit=False)
    result = service.contents(db, test, section, image_id=image_id)
    if image_id is not None:
        return result
    return success("Assigned questions", result)


@router.post("/test-sections/{section_id}/auto-select")
def auto_select(section_id: Id, body: AutoSelect, partner: Owner, db: DB):
    """Propose questions without saving. Confirm by posting selection to the questions route."""
    return success("Question proposal", service.propose(db, partner, section_id, body))


@router.patch("/test-questions/{assignment_id}")
def update_marks(assignment_id: Id, body: AssignmentMarks, partner: Owner, db: DB):
    """Override marks or clear an override with null."""
    return success("Marks updated", service.change(db, partner, assignment_id, body))


@router.delete("/test-questions/{assignment_id}")
def remove_question(assignment_id: Id, partner: Owner, db: DB):
    """Remove the mapping and preserve the bank question."""
    return success("Question removed", service.change(db, partner, assignment_id))


@router.patch("/test-sections/{section_id}/questions/reorder")
def reorder_questions(section_id: Id, body: AssignmentOrder, partner: Owner, db: DB):
    """Send all test question assignment IDs in the required order."""
    return success("Questions reordered", service.reorder(db, partner, section_id, body.test_question_ids))
