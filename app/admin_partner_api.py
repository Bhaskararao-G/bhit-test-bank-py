from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_, select

from app import partner_service as service, storage_service as files
from app.catalog_api import Admin, DB, require_admin
from app.catalog_schemas import Id
from app.config import PartnerType
from app.database import User, utcnow
from app.partner import Document, Partner
from app.partner_api import get_document
from app.partner_schemas import Approve, Reject, Status
from app.schemas import success

router = APIRouter(prefix="/api/v1/admin", tags=["Partner review"], dependencies=[Depends(require_admin)])
public = APIRouter(prefix="/api/v1/partners", tags=["Public partners"])


def listing(db, page, page_size, q, partner_type, status=None, public_only=False):
    stmt = select(Partner).join(User, User.id == Partner.user_id)
    if public_only:
        stmt = stmt.where(Partner.status == "approved", User.is_active.is_(True), User.role == "partner")
    elif status:
        stmt = stmt.where(Partner.status == status)
    if partner_type:
        stmt = stmt.where(Partner.partner_type == partner_type)
    if q:
        public_name = case(
            (Partner.partner_type == "individual", func.coalesce(Partner.display_name, User.name)),
            else_=Partner.display_name)
        fields = [public_name] if public_only else [
            Partner.display_name, Partner.business_name, Partner.partner_code, User.name, User.email, User.mobile]
        stmt = stmt.where(or_(*(c.icontains(q, autoescape=True) for c in fields)))
    count = db.scalar(select(func.count()).select_from(stmt.subquery()))
    stmt = stmt.order_by(Partner.id.desc()).offset((page - 1) * page_size).limit(page_size)
    if public_only:
        partners = db.execute(stmt.add_columns(User.name)).all()
        logos = set(db.scalars(select(Document.partner_id).where(
            Document.partner_id.in_([p.id for p, _ in partners]), Document.document_type == "logo")))
        items = [service.public_profile(p, p.id in logos, name) for p, name in partners]
    else:
        items = [service.summary(p) for p in db.scalars(stmt)]
    return success("Partners", dict(items=items, total=count, page=page, page_size=page_size))


@public.get("")
def public_partners(db: DB, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                    q: str | None = Query(None, max_length=160), partner_type: PartnerType | None = None):
    return listing(db, page, page_size, q, partner_type, public_only=True)


@public.get("/{partner_id}")
def public_profile(partner_id: Id, db: DB):
    partner = service.get_partner(db, id=partner_id, public=True)
    selections = service.expertise(db, partner)
    active = {key: [r for r in rows if r["is_active"]] for key, rows in selections.items()}
    return success("Partner", {**service.profile(db, partner, public=True), "expertise": active})


@public.get("/{partner_id}/logo")
def public_logo(partner_id: Id, db: DB):
    partner = service.get_partner(db, id=partner_id, public=True)
    return files.download(get_document(db, partner))


@router.get("/partners")
def partners(db: DB, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
             q: str | None = Query(None, max_length=160), partner_type: PartnerType | None = None,
             status: Status | None = None):
    return listing(db, page, page_size, q, partner_type, status)


@router.get("/partners/summary")
def summary(db: DB):
    counts = dict.fromkeys(("draft", "pending_review", "approved", "rejected", "suspended"), 0)
    counts.update(db.execute(select(Partner.status, func.count()).group_by(Partner.status)).all())
    return success("Partner counts", {"total": sum(counts.values()), **counts})


@router.get("/partners/{partner_id}")
def details(partner_id: Id, db: DB):
    partner = service.get_partner(db, id=partner_id)
    data = service.profile(db, partner)
    if data["logo_url"]:
        data["logo_url"] = f"/api/v1/admin/partners/{partner_id}/logo"
    return success("Partner", {**data, "expertise": service.expertise(db, partner),
                               "onboarding": service.onboarding(db, partner)})


@router.get("/partners/{partner_id}/logo")
def admin_logo(partner_id: Id, db: DB):
    return files.download(get_document(db, service.get_partner(db, id=partner_id)))


@router.get("/partners/{partner_id}/history")
def history(partner_id: Id, db: DB):
    return success("Approval history", service.history(db, service.get_partner(db, id=partner_id)))


@router.get("/partners/{partner_id}/documents")
def documents(partner_id: Id, db: DB):
    partner = service.get_partner(db, id=partner_id)
    return success("Documents", [service.doc_data(d) for d in service.documents(db, partner)])


def find_document(db, document_id):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.document_type != "logo"))
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/partner-documents/{document_id}/download")
def download(document_id: Id, db: DB):
    return files.download(find_document(db, document_id))


def review_document(db, document_id, admin, reason=None):
    doc = find_document(db, document_id)
    partner = service.get_partner(db, id=doc.partner_id, lock=True)
    if partner.status != "pending_review":
        raise HTTPException(409, "Document review requires a pending application")
    db.refresh(doc, with_for_update=True)
    if doc.verification_status != "pending":
        raise HTTPException(409, "Document already reviewed")
    doc.verification_status = "rejected" if reason else "verified"
    doc.rejection_reason = reason
    doc.verified_by = admin.id
    doc.verified_at = utcnow()
    if reason:
        service.transition(db, partner, "reject", admin.id, reason)
    else:
        db.commit()
    return success("Document reviewed", service.doc_data(doc))


@router.patch("/partner-documents/{document_id}/verify")
def verify(document_id: Id, db: DB, admin: Admin):
    return review_document(db, document_id, admin)


@router.patch("/partner-documents/{document_id}/reject")
def reject_document(document_id: Id, body: Reject, db: DB, admin: Admin):
    return review_document(db, document_id, admin, body.reason)


def change(db, partner_id, admin, action, note):
    partner = service.get_partner(db, id=partner_id, lock=True)
    return success("Partner status updated", service.transition(db, partner, action, admin.id, note))


@router.patch("/partners/{partner_id}/approve")
def approve(partner_id: Id, db: DB, admin: Admin, body: Approve | None = None):
    return change(db, partner_id, admin, "approve", body.remarks if body else None)


@router.patch("/partners/{partner_id}/reject")
def reject(partner_id: Id, body: Reject, db: DB, admin: Admin):
    return change(db, partner_id, admin, "reject", body.reason)


@router.patch("/partners/{partner_id}/suspend")
def suspend(partner_id: Id, body: Reject, db: DB, admin: Admin):
    return change(db, partner_id, admin, "suspend", body.reason)


@router.patch("/partners/{partner_id}/reactivate")
def reactivate(partner_id: Id, db: DB, admin: Admin, body: Approve | None = None):
    return change(db, partner_id, admin, "reactivate", body.remarks if body else None)
