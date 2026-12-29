"""Partner submission and private preview of a test series."""
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import series_service, submission_service as service
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.schemas import success
from app.series_api import PREFIX, Owner

router = APIRouter(prefix=PREFIX, tags=["Partner series submission"])


@router.get("/{series_id}/validate")
def validate_series(series_id: Id, partner: Owner, db: DB):
    """Inspect readiness without changing the draft or recording a submission."""
    series, version = series_service.fetch(db, partner, series_id)
    return success("Series validation completed", service.report(db, partner, series, version))


def transition(db, partner, series_id, action):
    result = service.submit(db, partner, series_id, action)
    if "errors" in result:
        return JSONResponse(status_code=422, content=dict(
            success=False, message="Resolve the series validation errors", data=result))
    return success("Series submitted for review" if action == "submit" else "Series resubmitted for review", result)


@router.post("/{series_id}/submit")
def submit_series(series_id: Id, partner: Owner, db: DB):
    """Revalidate a draft and lock it for review. No request body is needed."""
    return transition(db, partner, series_id, "submit")


@router.post("/{series_id}/resubmit")
def resubmit_series(series_id: Id, partner: Owner, db: DB):
    """Revalidate a rejected series and return it to pending review."""
    return transition(db, partner, series_id, "resubmit")


@router.get("/{series_id}/review-history")
def review_history(series_id: Id, partner: Owner, db: DB):
    """Read chronological review events across revisions of your series."""
    return success("Series review history", service.history(db, partner, series_id))


@router.get("/{series_id}/preview")
def preview_series(series_id: Id, partner: Owner, db: DB):
    """Private preview with ordered tests, sections, pinned questions and answers."""
    return success("Series preview", service.preview(db, partner, series_id))
