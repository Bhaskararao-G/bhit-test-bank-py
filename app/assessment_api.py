"""Individual mock and scheduled test configuration."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app import assessment_service as service
from app.assessment_schemas import AssessmentBody, AssessmentFilters, AssessmentPatch
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.partner import Partner
from app.partner_api import require_approved_partner
from app.schemas import success

router = APIRouter(prefix="/api/v1/partner", tags=["Partner tests"])
Owner = Annotated[Partner, Depends(require_approved_partner)]


@router.post("/test-series/{series_id}/tests", status_code=201)
def create_test(series_id: Id, body: AssessmentBody, partner: Owner, db: DB):
    """Create a mock or scheduled test in a draft or rejected series."""
    return success("Test created", service.save(db, partner, body, series_id=series_id))


@router.get("/test-series/{series_id}/tests")
def list_tests(series_id: Id, filters: Annotated[AssessmentFilters, Query()], partner: Owner, db: DB):
    """List tests in display order, breaking ties by ID."""
    return success("Tests", service.list_tests(db, partner, series_id, filters))


@router.get("/tests/{test_id}")
def test_details(test_id: Id, partner: Owner, db: DB):
    series, _, item = service.fetch(db, partner, test_id)
    return success("Test details", service.describe(series, item))


@router.patch("/tests/{test_id}")
def update_test(test_id: Id, body: AssessmentPatch, partner: Owner, db: DB):
    """Change supplied fields and validate the resulting test configuration."""
    return success("Test updated", service.save(db, partner, body, test_id=test_id))


@router.delete("/tests/{test_id}")
def delete_test(test_id: Id, partner: Owner, db: DB):
    """Soft delete a test and adjust the series totals."""
    return success("Test deleted", service.remove(db, partner, test_id))
