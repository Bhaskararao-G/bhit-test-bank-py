"""Partner application rules. All application writes lock the profile first."""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.catalog import Category, Exam, ExamSubject, Language, Stage, Subject
from app.config import settings
from app.database import User, utcnow
from app.partner import (Document, Partner, PartnerCategory, PartnerExam, PartnerLanguage,
                         PartnerSubject, Review)
from app.partner_schemas import Expertise, ProfilePatch
from app.schemas import Profile
from app.security import hasher

LINKS = {
    "exam_categories": ("exam_category_ids", PartnerCategory, PartnerCategory.category_id, Category),
    "exams": ("exam_ids", PartnerExam, PartnerExam.exam_id, Exam),
    "subjects": ("subject_ids", PartnerSubject, PartnerSubject.subject_id, Subject),
    "languages": ("language_ids", PartnerLanguage, PartnerLanguage.language_id, Language),
}
BUSINESS_PROFILE_FIELDS = ("business_name", "display_name", "description", "address_line1",
                           "city", "state", "country", "pincode")
TRANSITIONS = {
    "submit": ("draft", "pending_review"),
    "resubmit": ("rejected", "pending_review"),
    "approve": ("pending_review", "approved"),
    "reject": ("pending_review", "rejected"),
    "suspend": ("approved", "suspended"),
    "reactivate": ("suspended", "approved"),
}


def missing_profile_fields(partner):
    if partner.partner_type == "individual":
        return []
    return [name for name in BUSINESS_PROFILE_FIELDS if not getattr(partner, name)]


def register(db, body):
    user = User(name=body.name, mobile=body.mobile, email=body.email.lower(), role="partner",
                preferred_language=body.preferred_language,
                password_hash=hasher.hash(body.password.get_secret_value()))
    try:
        db.add(user)
        db.flush()
        partner = Partner(user_id=user.id, partner_type=body.partner_type,
                          business_name=body.business_name, partner_code="PTR" + uuid4().hex[:16].upper())
        db.add(partner)
        db.flush()
        db.add(Review(partner_id=partner.id, new_status="draft", action_by=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Mobile number or email already registered") from None
    return {**Profile.model_validate(user).model_dump(exclude={"id"}), "user_id": user.id,
            "partner_id": partner.id, "partner_code": partner.partner_code,
            "business_name": partner.business_name, "partner_type": partner.partner_type,
            "status": partner.status, "profile_completed": not missing_profile_fields(partner)}


def get_partner(db, *, lock=False, public=False, **filters):
    stmt = select(Partner).filter_by(**filters)
    if public:
        stmt = stmt.join(User, User.id == Partner.user_id).where(
            Partner.status == "approved", User.is_active.is_(True), User.role == "partner")
    if lock:
        stmt = stmt.with_for_update()
    partner = db.scalar(stmt)
    if not partner:
        raise HTTPException(404, "Partner not found")
    return partner


def editable(partner):
    if partner.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only draft or rejected applications can be edited")


def expertise(db, partner):
    result = {}
    for key, (_, link, column, model) in LINKS.items():
        rows = db.scalars(select(model).join(link, column == model.id).where(
            link.partner_id == partner.id).order_by(model.display_order, model.id))
        result[key] = [dict(id=r.id, code=r.code, name_en=r.name_en, name_te=r.name_te,
                            is_active=bool(r.live and r.is_active)) for r in rows]
    return result


def invalid_expertise(db, ids):
    errors = []
    for field, _, _, model in LINKS.values():
        selected = ids[field]
        if not selected or len(db.scalars(select(model.id).where(
                model.id.in_(selected), model.live.is_(True), model.is_active.is_(True))).all()) != len(selected):
            errors.append(field)
    if errors:
        return errors
    categories = set(db.scalars(select(Exam.exam_category_id).where(Exam.id.in_(ids["exam_ids"]))))
    if categories != set(ids["exam_category_ids"]):
        errors.append("exam_category_ids")
    pairs = db.execute(select(Stage.exam_id, ExamSubject.subject_id).join(
        ExamSubject, ExamSubject.stage_id == Stage.id).where(
        Stage.exam_id.in_(ids["exam_ids"]), ExamSubject.subject_id.in_(ids["subject_ids"]),
        Stage.live.is_(True), Stage.is_active.is_(True),
        ExamSubject.live.is_(True), ExamSubject.is_active.is_(True))).all()
    if {row.exam_id for row in pairs} != set(ids["exam_ids"]):
        errors.append("exam_ids")
    if {row.subject_id for row in pairs} != set(ids["subject_ids"]):
        errors.append("subject_ids")
    return errors


def replace_expertise(db, partner, body: Expertise):
    editable(partner)
    ids = body.model_dump()
    errors = invalid_expertise(db, ids)
    if errors:
        raise HTTPException(422, "Inactive, missing or unrelated selections: " + ", ".join(errors))
    for field, link, column, _ in LINKS.values():
        db.execute(delete(link).where(link.partner_id == partner.id))
        db.add_all(link(partner_id=partner.id, **{column.key: value}) for value in ids[field])
    partner.updated_at = utcnow()
    db.commit()
    return expertise(db, partner)


def documents(db, partner):
    return db.scalars(select(Document).where(Document.partner_id == partner.id,
                      Document.document_type != "logo").order_by(Document.id)).all()


def doc_data(doc):
    return {c.name: getattr(doc, c.name) for c in Document.__table__.columns if c.name != "storage_key"}


def summary(partner):
    return dict(id=partner.id, partner_code=partner.partner_code, partner_type=partner.partner_type,
                business_name=partner.business_name, display_name=partner.display_name,
                status=partner.status, submitted_at=partner.submitted_at, approved_at=partner.approved_at)


def public_profile(partner, logo, registered_name):
    name = partner.display_name
    if partner.partner_type == "individual" and not name:
        name = registered_name
    return dict(id=partner.id, display_name=name, partner_type=partner.partner_type,
                description=partner.description, website_url=partner.website_url,
                logo_url=f"/api/v1/partners/{partner.id}/logo" if logo else None)


def profile(db, partner, public=False):
    logo = db.scalar(select(Document.id).filter_by(partner_id=partner.id, document_type="logo"))
    if public:
        return public_profile(partner, logo, db.get(User, partner.user_id).name)
    return {**summary(partner), **{k: getattr(partner, k) for k in ProfilePatch.model_fields},
            "user_id": partner.user_id, "rejection_reason": partner.rejection_reason,
            "logo_url": "/api/v1/partner/profile/logo" if logo else None,
            "user": Profile.model_validate(db.get(User, partner.user_id))}


def onboarding(db, partner):
    missing = missing_profile_fields(partner)
    ids = {field: db.scalars(select(column).where(link.partner_id == partner.id)).all()
           for field, link, column, _ in LINKS.values()}
    invalid = invalid_expertise(db, ids)
    docs = documents(db, partner)
    required = settings.partner_required_documents[partner.partner_type]
    absent = [k for k in required if k not in {d.document_type for d in docs}]
    rejected = [d.document_type for d in docs if d.verification_status == "rejected"]
    steps = dict(registration=True, profile=not missing, expertise=not invalid,
                 documents=not (absent or rejected))
    allowed = partner.status in ("draft", "rejected")
    next_step = {"approved": "dashboard", "pending_review": "await_review",
                 "suspended": "contact_support"}.get(partner.status)
    if allowed:
        next_step = next((action for key, action in [
            ("profile", "complete_profile"), ("expertise", "select_expertise"),
            ("documents", "upload_documents")] if not steps[key]),
            "resubmit" if partner.status == "rejected" else "submit_for_approval")
    return dict(partner_id=partner.id, status=partner.status, steps=steps,
                profile_completed=steps["profile"], completion_percentage=sum(steps.values()) * 25,
                required_documents=required, missing_fields=missing + invalid + absent + rejected,
                documents_verified=steps["documents"] and all(d.verification_status == "verified" for d in docs),
                can_submit=allowed and all(steps.values()), next_step=next_step,
                rejection_reason=partner.rejection_reason, can_create_content=partner.status == "approved")


def transition(db, partner, action, actor_id, note=None):
    before, after = TRANSITIONS[action]
    if partner.status != before:
        raise HTTPException(409, f"Cannot {action} an application in {partner.status}")
    if after in ("pending_review", "approved"):
        state = onboarding(db, partner)
        if state["missing_fields"]:
            raise HTTPException(422, "Incomplete application: " + ", ".join(state["missing_fields"]))
        if after == "approved" and not state["documents_verified"]:
            raise HTTPException(409, "Verify all submitted documents first")
    if after == "pending_review":
        partner.submitted_at = utcnow()
        partner.rejection_reason = None
    if action == "approve":
        partner.approved_at = utcnow()
        partner.approved_by = actor_id
    if action == "reject":
        partner.rejection_reason = note
    partner.status = after
    db.add(Review(partner_id=partner.id, action_by=actor_id, previous_status=before,
                  new_status=after, remarks=note))
    db.commit()
    return summary(partner)


def history(db, partner):
    rows = db.scalars(select(Review).filter_by(partner_id=partner.id).order_by(Review.id))
    return [dict(previous_status=r.previous_status, new_status=r.new_status,
                 remarks=r.remarks, action_by=r.action_by, created_at=r.created_at) for r in rows]
