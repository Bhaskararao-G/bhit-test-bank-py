from typing import Annotated, Literal

from pydantic import EmailStr, Field, HttpUrl, StringConstraints, field_validator

from app.catalog_schemas import Body, Id, Label
from app.config import PartnerType
from app.schemas import Register

Status = Literal["draft", "pending_review", "approved", "rejected", "suspended"]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class PartnerRegister(Register):
    email: EmailStr
    partner_type: PartnerType
    business_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class ProfilePatch(Body):
    business_name: Label | None = None
    display_name: Label | None = None
    description: str | None = Field(None, min_length=1, max_length=2000)
    website_url: Annotated[HttpUrl, Field(max_length=1024)] | None = None
    address_line1: str | None = Field(None, min_length=1, max_length=255)
    address_line2: str | None = Field(None, max_length=255)
    city: ShortText | None = None
    district: ShortText | None = None
    state: ShortText | None = None
    country: ShortText | None = None
    pincode: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]{2,15}$")
    experience_years: int | None = Field(None, ge=0, le=100)

    @field_validator("business_name", "country")
    @classmethod
    def required_if_supplied(cls, value):
        if value is None:
            raise ValueError("Cannot clear this field")
        return value


Selection = Annotated[list[Id], Field(min_length=1, max_length=100)]


class Expertise(Body):
    exam_category_ids: Selection
    exam_ids: Selection
    subject_ids: Selection
    language_ids: Selection

    @field_validator("*")
    @classmethod
    def unique_ids(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate IDs are not allowed")
        return ids


class Approve(Body):
    remarks: Reason | None = None


class Reject(Body):
    reason: Reason
