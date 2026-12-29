"""Section management for approved partners."""
from typing import Annotated

from fastapi import APIRouter, Depends

from app import section_service as service
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.partner import Partner
from app.partner_api import require_approved_partner
from app.schemas import success
from app.section_schemas import SectionBody, SectionOrder, SectionPatch

router = APIRouter(prefix="/api/v1/partner", tags=["Partner test sections"])
Owner = Annotated[Partner, Depends(require_approved_partner)]


@router.post("/tests/{test_id}/sections", status_code=201)
def create_section(test_id: Id, body: SectionBody, partner: Owner, db: DB):
    """Insert at a one-based display order or append. Omitted marks inherit test defaults."""
    return success("Section created", service.save(db, partner, body, test_id=test_id))


@router.get("/tests/{test_id}/sections")
def list_sections(test_id: Id, partner: Owner, db: DB):
    """Return ordered sections, planned marks and remaining questions and minutes."""
    return success("Test sections", service.list_sections(db, partner, test_id))


@router.patch("/test-sections/{section_id}")
def update_section(section_id: Id, body: SectionPatch, partner: Owner, db: DB):
    """Update supplied fields. Set a marking override to null to inherit the test default."""
    return success("Section updated", service.save(db, partner, body, section_id=section_id))


@router.delete("/test-sections/{section_id}")
def delete_section(section_id: Id, partner: Owner, db: DB):
    """Soft delete the section and close the gap in display order."""
    return success("Section deleted", service.remove(db, partner, section_id))


@router.patch("/tests/{test_id}/sections/reorder")
def reorder_sections(test_id: Id, body: SectionOrder, partner: Owner, db: DB):
    """Supply every live section ID once, in the desired order."""
    return success("Sections reordered", service.reorder(db, partner, test_id, body.section_ids))
