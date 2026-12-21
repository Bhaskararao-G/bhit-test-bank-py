"""Generate consistent typed routes for each master, with separate public reads."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app import catalog_service as service
from app.catalog import MODELS, Exam, Stage
from app.catalog_schemas import BODIES, Id, Page, Status, page_model, patch_model
from app.database import User, get_db
from app.schemas import success
from app.security import token_user

DB = Annotated[Session, Depends(get_db)]


def require_admin(db: DB, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    user = token_user(db, credentials.credentials, "access")
    if user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return user


Admin = Annotated[User, Depends(require_admin)]
admin_router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix="/api/v1", tags=["Public catalog"])


def register_routes(model):
    resource = model.__tablename__.replace("_", "-")
    path = "/" + resource
    detail = path + "/{item_id}"
    tags = ["Admin · " + resource]
    create_body = BODIES[model]
    patch_body = patch_model(model)
    admin_filter = page_model(model, True)
    public_filter = page_model(model, False)

    @admin_router.get(path, tags=tags, name="List " + resource)
    def admin_list(db: DB, filters: Annotated[admin_filter, Query()]):
        return success("Records", service.list_records(db, model, filters, False))

    @admin_router.get(detail, tags=tags, name="Get " + resource)
    def admin_detail(item_id: Id, db: DB):
        return success("Record", service.serialize(service.fetch(db, model, item_id), False))

    @admin_router.post(path, tags=tags, status_code=201, name="Create " + resource)
    def create(body: create_body, db: DB, admin: Admin):
        item = service.create(db, model, body, admin.id)
        return success("Record created", service.serialize(item, False))

    @admin_router.patch(detail, tags=tags, name="Update " + resource)
    def update(item_id: Id, body: patch_body, db: DB, admin: Admin):
        item = service.update(db, model, item_id, body, admin.id)
        return success("Record updated", service.serialize(item, False))

    @admin_router.patch(detail + "/status", tags=tags, name="Change status of " + resource)
    def status(item_id: Id, body: Status, db: DB, admin: Admin):
        item = service.update(db, model, item_id, body, admin.id)
        return success("Status updated", service.serialize(item, False))

    @admin_router.delete(detail, tags=tags, name="Soft delete " + resource)
    def delete(item_id: Id, db: DB, admin: Admin):
        service.remove(db, model, item_id, admin.id)
        return success("Record deleted")

    @public_router.get(path, name="Browse " + resource)
    def public_list(db: DB, filters: Annotated[public_filter, Query()]):
        return success("Records", service.list_records(db, model, filters, True))

    @public_router.get(detail, name="View " + resource)
    def public_detail(item_id: Id, db: DB):
        return success("Record", service.serialize(service.fetch(db, model, item_id, public=True), True))


for model in MODELS:
    register_routes(model)


StagePage = page_model(Stage, False)


@public_router.get("/exams/{exam_id}/stages")
def stages(exam_id: Id, db: DB, filters: Annotated[Page, Query()]):
    service.fetch(db, Exam, exam_id, public=True)
    params = StagePage(**filters.model_dump(), exam_id=exam_id)
    return success("Exam stages", service.list_records(db, Stage, params, True))
