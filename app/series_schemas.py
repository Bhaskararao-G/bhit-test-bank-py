from decimal import Decimal
from typing import Literal

from pydantic import Field, create_model, field_validator, model_validator

from app.catalog_schemas import Body, Id, Label

Access = Literal["free", "paid"]


class SeriesBody(Body):
    title: Label
    description: str | None = Field(None, max_length=8000)
    exam_id: Id
    stage_id: Id
    language_ids: list[Id] = Field(min_length=1, max_length=100)
    access_type: Access
    price: Decimal = Field(Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    currency: Literal["INR"] = "INR"
    validity_days: int = Field(gt=0, le=2147483647, strict=True)

    @field_validator("language_ids")
    @classmethod
    def distinct_languages(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate language IDs")
        return ids

    @model_validator(mode="after")
    def check_price(self):
        if self.access_type == "free" and self.price != 0:
            raise ValueError("Free series must have zero price")
        if self.access_type == "paid" and self.price <= 0:
            raise ValueError("Paid series require a positive price")
        return self


SeriesPatch = create_model(
    "SeriesPatch", __base__=Body,
    **{name: (field.rebuild_annotation(), None) for name, field in SeriesBody.model_fields.items()},
)


class SeriesFilters(Body):
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(20, ge=1, le=100)
    q: str | None = Field(None, min_length=1, max_length=160)
    exam_id: Id | None = None
    stage_id: Id | None = None
    language_id: Id | None = None
    access_type: Access | None = None
    status: Literal["draft", "pending_review", "approved", "rejected", "published",
                    "unpublished", "suspended"] | None = None
