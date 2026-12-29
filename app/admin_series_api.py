"""Admin review of current, unarchived test series."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app import assignment_service, series_service, storage_service, submission_service
from app.catalog_api import Admin, DB
from app.catalog_schemas import Id
from app.database import User, utcnow
from app.partner import Partner
from app.partner_schemas import Reject
from app.schemas import success
from app.series import Series, SeriesReview
from app.series_schemas import SeriesFilters

PREFIX = "/api/v1/admin/test-series"
router = APIRouter(prefix=PREFIX, tags=["Admin series review"])


def admin_thumbnail(item):
    if item["thumbnail_url"]:
        item["thumbnail_url"] = f"{PREFIX}/{item['id']}?thumbnail=true"


@router.get("")
def list_series(filters: Annotated[SeriesFilters, Query()], admin: Admin, db: DB):
    """Filter by status=pending_review to load the review queue."""
    result = series_service.list_versions(db, series_service.current_versions(), filters)
    for item in result["items"]:
        admin_thumbnail(item)
    return success("Test series", result)


def fetch(db, series_id, *, lock=False):
    query = (series_service.current_versions().add_columns(Partner, User)
             .join(Partner, Partner.id == Series.partner_id)
             .join(User, User.id == Partner.user_id).where(Series.id == series_id))
    row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        raise HTTPException(404, "Test series not found")
    return row


@router.get("/{series_id}", responses={200: {"content": {"image/png": {}}}})
def details(series_id: Id, admin: Admin, db: DB, thumbnail: bool = False, image_id: Id | None = None):
    """Review the series or request its thumbnail or an assigned question image."""
    series, version, partner, _ = fetch(db, series_id)
    if thumbnail:
        if image_id is not None:
            raise HTTPException(422, "Choose either thumbnail or image_id")
        if not version.thumbnail_key:
            raise HTTPException(404, "Thumbnail not found")
        return storage_service.file_response(version.thumbnail_key, "image/png", "thumbnail", inline=True)
    if image_id is not None:
        _, _, assignments = submission_service.load_content(db, partner, version, False)
        rows = (row for group in assignments.values() for row in group)
        return assignment_service.assigned_image(db, rows, image_id)
    result = submission_service.preview_version(db, partner, series, version)
    admin_thumbnail(result)
    result["partner"] = dict(id=partner.id, display_name=partner.display_name,
                             partner_code=partner.partner_code, status=partner.status)
    return success("Test series details", result)


def decide(db, admin, series_id, *, reason=None):
    series, version, partner, owner = fetch(db, series_id, lock=True)
    if version.status != "pending_review":
        raise HTTPException(409, "Only a pending submission can be reviewed")
    if reason is None:
        if partner.status != "approved" or not owner.is_active or owner.role != "partner":
            raise HTTPException(409, "Approval requires an active approved partner")
        report = submission_service.report(db, partner, series, version, lock=True)
        if report["errors"]:
            return JSONResponse(status_code=422, content=dict(
                success=False, message="Series no longer meets submission requirements",
                data={"errors": report["errors"]}))
        action, status = "approve", "approved"
    else:
        action, status = "reject", "rejected"
    now = utcnow()
    event = SeriesReview(version_id=version.id, action=action, action_by=admin.id,
                         old_status=version.status, new_status=status, reason=reason, created_at=now)
    db.add(event)
    series.updated_at = now
    version.status = status
    db.commit()
    return success(f"Test series {status}", dict(series_id=series.id, version=version.version,
                   status=status, reason=reason, reviewed_at=now, review_id=event.id))


@router.patch("/{series_id}/approve")
def approve(series_id: Id, admin: Admin, db: DB):
    """Approve without publishing. No request body required."""
    return decide(db, admin, series_id)


@router.patch("/{series_id}/reject")
def reject(series_id: Id, body: Reject, admin: Admin, db: DB):
    """Return the series to the partner for corrections with a visible reason."""
    return decide(db, admin, series_id, reason=body.reason)
