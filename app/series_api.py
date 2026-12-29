"""Test series management for approved partners."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile

from app import series_service as service, storage_service as files
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.database import utcnow
from app.partner import Partner
from app.partner_api import require_approved_partner
from app.schemas import success
from app.series_schemas import SeriesBody, SeriesFilters, SeriesPatch

PREFIX = "/api/v1/partner/test-series"
router = APIRouter(prefix=PREFIX, tags=["Partner test series"])
Owner = Annotated[Partner, Depends(require_approved_partner)]


@router.post("", status_code=201)
def create_series(body: SeriesBody, partner: Owner, db: DB):
    """Create a draft. Free series cost zero and paid series require a positive INR price."""
    return success("Test series created", service.save(db, partner, body))


@router.get("")
def list_series(filters: Annotated[SeriesFilters, Query()], partner: Owner, db: DB):
    return success("Test series", service.list_series(db, partner, filters))


@router.get("/{series_id}", responses={200: {"content": {"image/png": {}}}})
def series_details(series_id: Id, partner: Owner, db: DB, thumbnail: bool = False):
    """Return series details or request the private PNG with thumbnail=true."""
    series, version = service.fetch(db, partner, series_id)
    if thumbnail:
        if not version.thumbnail_key:
            raise HTTPException(404, "Thumbnail not found")
        return files.file_response(version.thumbnail_key, "image/png", "thumbnail", inline=True)
    ids = service.languages(db, [version.id])[version.id]
    return success("Test series details", service.describe(series, version, ids))


@router.patch("/{series_id}")
def update_series(series_id: Id, body: SeriesPatch, partner: Owner, db: DB):
    """Update supplied fields. A supplied language_ids array replaces the current selection."""
    return success("Test series updated", service.save(db, partner, body, series_id))


@router.delete("/{series_id}")
def archive_series(series_id: Id, partner: Owner, db: DB):
    """Archive a draft or rejected series without deleting its data."""
    series, _ = service.fetch(db, partner, series_id, edit=True)
    series.archived_at = utcnow()
    db.commit()
    return success("Test series archived", {"id": series.id, "status": "archived"})


@router.post("/{series_id}/thumbnail", status_code=201)
def upload_thumbnail(series_id: Id, file: UploadFile, partner: Owner, db: DB):
    """Upload or replace a private JPEG or PNG thumbnail."""
    series, version = service.fetch(db, partner, series_id, edit=True)
    data, mime = files.read_upload(file, image_only=True)
    old_key = version.thumbnail_key
    key = files.store(data, mime)
    try:
        version.thumbnail_key = key
        series.updated_at = utcnow()
        db.commit()
    except Exception:
        db.rollback()
        files.discard(key)
        raise
    if old_key:
        files.discard(old_key)
    return success("Thumbnail uploaded", {
        "id": series_id, "thumbnail_url": f"{PREFIX}/{series_id}?thumbnail=true", "content_type": mime})


@router.get("/{series_id}/summary")
def series_summary(series_id: Id, partner: Owner, db: DB):
    series, version = service.fetch(db, partner, series_id)
    ids = service.languages(db, [version.id])[version.id]
    return success("Test series summary", dict(
        id=series.id, series_code=series.series_code, title=version.title, status=version.status,
        version=version.version, total_tests=version.total_tests, total_questions=version.total_questions,
        total_languages=len(ids), has_thumbnail=bool(version.thumbnail_key),
        access_type=version.access_type, price=version.price, currency=version.currency,
        validity_days=version.validity_days))
