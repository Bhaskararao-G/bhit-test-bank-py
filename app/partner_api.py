from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import partner_service as service, storage_service as files
from app.catalog_api import DB
from app.catalog_schemas import Id
from app.config import DocumentType
from app.partner import Document, Partner
from app.partner_schemas import Expertise, PartnerRegister, ProfilePatch
from app.schemas import success
from app.security import token_user

router = APIRouter(prefix="/api/v1/partner", tags=["Partner onboarding"])


def current_partner(request: Request, db: DB,
                    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    user = token_user(db, credentials.credentials, "access")
    if user.role != "partner":
        raise HTTPException(403, "Partner access required")
    return service.get_partner(db, user_id=user.id, lock=request.method != "GET")


Owner = Annotated[Partner, Depends(current_partner)]


def require_approved_partner(partner: Owner):
    if partner.status != "approved":
        raise HTTPException(403, "Approved partner required")
    return partner


@router.post("/auth/register", status_code=201)
def register(body: PartnerRegister, db: DB):
    return success("Partner registered successfully", service.register(db, body))


@router.get("/profile")
def profile(partner: Owner, db: DB):
    return success("Partner profile", service.profile(db, partner))


@router.patch("/profile")
def edit_profile(body: ProfilePatch, partner: Owner, db: DB):
    service.editable(partner)
    if not body.model_fields_set:
        raise HTTPException(422, "Specify at least one field")
    if partner.partner_type != "individual" and "business_name" in body.model_fields_set and not body.business_name:
        raise HTTPException(422, "Business name is required for this partner type")
    for key, value in body.model_dump(mode="json", exclude_unset=True).items():
        setattr(partner, key, value)
    db.commit()
    return success("Partner profile updated", service.profile(db, partner))


@router.get("/onboarding-status")
@router.get("/approval-status")
def status(partner: Owner, db: DB):
    return success("Partner status", service.onboarding(db, partner))


@router.get("/dashboard")
@router.get("/dashboard/summary")
def dashboard(partner: Owner, db: DB):
    return success("Partner dashboard", {**service.summary(partner), **service.onboarding(db, partner)})


@router.get("/expertise")
def expertise(partner: Owner, db: DB):
    return success("Partner expertise", service.expertise(db, partner))


def add_selection_route(key):
    @router.get("/" + key.replace("_", "-"), name="Selected " + key)
    def selection(partner: Owner, db: DB):
        return success("Selected records", service.expertise(db, partner)[key])


for key in service.LINKS:
    add_selection_route(key)


@router.put("/expertise")
def edit_expertise(body: Expertise, partner: Owner, db: DB):
    return success("Partner expertise updated", service.replace_expertise(db, partner, body))


@router.post("/submit-for-approval")
def submit(partner: Owner, db: DB):
    return success("Application submitted", service.transition(db, partner, "submit", partner.user_id))


@router.post("/resubmit")
def resubmit(partner: Owner, db: DB):
    return success("Application resubmitted", service.transition(db, partner, "resubmit", partner.user_id))


@router.get("/approval-history")
def history(partner: Owner, db: DB):
    return success("Approval history", service.history(db, partner))


def get_document(db, partner, document_id=None):
    query = select(Document).filter_by(partner_id=partner.id)
    if document_id is None:
        query = query.where(Document.document_type == "logo")
    else:
        query = query.where(Document.id == document_id, Document.document_type != "logo")
    doc = db.scalar(query)
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


def upload(db, partner, kind, file):
    service.editable(partner)
    if db.scalar(select(Document.id).filter_by(partner_id=partner.id, document_type=kind)):
        raise HTTPException(409, "Remove the existing file of this type before replacing it")
    data, mime = files.read_upload(file, logo=kind == "logo")
    key = files.store(data, mime)
    name = (file.filename or kind).replace("\\", "/").split("/")[-1][:255]
    doc = Document(partner_id=partner.id, document_type=kind, original_filename=name,
                   storage_key=key, content_type=mime)
    try:
        db.add(doc)
        db.commit()
    except Exception as exc:
        db.rollback()
        files.discard(key)
        if isinstance(exc, IntegrityError):
            raise HTTPException(409, "Duplicate upload") from exc
        raise
    return success("File uploaded", service.doc_data(doc))


@router.post("/documents", status_code=201)
def upload_document(partner: Owner, db: DB, document_type: Annotated[DocumentType, Form()], file: UploadFile):
    return upload(db, partner, document_type, file)


@router.post("/profile/logo", status_code=201)
def upload_logo(partner: Owner, db: DB, file: UploadFile):
    return upload(db, partner, "logo", file)


@router.get("/documents")
def list_documents(partner: Owner, db: DB):
    return success("Documents", [service.doc_data(d) for d in service.documents(db, partner)])


@router.get("/documents/{document_id}")
def document_detail(document_id: Id, partner: Owner, db: DB):
    return success("Document", service.doc_data(get_document(db, partner, document_id)))


@router.get("/documents/{document_id}/download")
def download(document_id: Id, partner: Owner, db: DB):
    return files.download(get_document(db, partner, document_id))


@router.get("/profile/logo")
def logo(partner: Owner, db: DB):
    return files.download(get_document(db, partner))


def remove_file(db, partner, document_id=None):
    service.editable(partner)
    doc = get_document(db, partner, document_id)
    key = doc.storage_key
    db.delete(doc)
    db.commit()
    files.discard(key)
    return success("File removed")


@router.delete("/documents/{document_id}")
def remove_document(document_id: Id, partner: Owner, db: DB):
    return remove_file(db, partner, document_id)


@router.delete("/profile/logo")
def remove_logo(partner: Owner, db: DB):
    return remove_file(db, partner)
