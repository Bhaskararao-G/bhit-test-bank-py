from datetime import timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictBool, create_model, field_validator, model_validator

from app.catalog_schemas import Body, Label

Kind = Literal["mock", "scheduled"]
PositiveCount = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class AssessmentBody(Body):
    title: Label
    instructions: str | None = Field(None, max_length=8000)
    test_type: Kind
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    duration_minutes: PositiveCount
    expected_question_count: PositiveCount
    default_marks: Decimal = Field(Decimal("1"), gt=0, max_digits=10, decimal_places=4)
    negative_marking_enabled: StrictBool = False
    default_negative_marks: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=4)
    max_attempts: PositiveCount = 1
    sectional_timer_enabled: StrictBool = False
    shuffle_questions: StrictBool = False
    shuffle_options: StrictBool = False
    result_visibility: Literal["immediate", "after_test_end", "never"] = "immediate"
    answer_review_visibility: Literal["after_submission", "after_test_end", "never"] = "never"
    is_free_preview: StrictBool = False
    display_order: int = Field(0, strict=True, ge=0, le=2147483647)

    @field_validator("start_at", "end_at")
    @classmethod
    def utc(cls, value):
        if value is None:
            return None
        try:
            value = value.astimezone(timezone.utc)
        except OverflowError:
            raise ValueError("Timestamp outside the supported range") from None
        if value.year < 1000:
            raise ValueError("Timestamp outside the supported range")
        return value

    @model_validator(mode="after")
    def validate_configuration(self):
        if self.negative_marking_enabled != (self.default_negative_marks > 0):
            raise ValueError("Provide a positive penalty when enabled and zero when disabled")
        if self.test_type == "mock":
            if self.start_at or self.end_at:
                raise ValueError("Mock tests cannot have scheduled dates")
            if "after_test_end" in (self.result_visibility, self.answer_review_visibility):
                raise ValueError("Only scheduled tests have a closing time")
        else:
            if not self.start_at or not self.end_at:
                raise ValueError("Scheduled tests require start_at and end_at")
            if self.end_at - self.start_at < timedelta(minutes=self.duration_minutes):
                raise ValueError("The scheduled window must allow the full test duration")
        return self


AssessmentPatch = create_model(
    "AssessmentPatch", __base__=Body,
    **{name: (field.rebuild_annotation(), None) for name, field in AssessmentBody.model_fields.items()},
)


class AssessmentFilters(Body):
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(20, ge=1, le=100)
    q: str | None = Field(None, min_length=1, max_length=160)
    test_type: Kind | None = None
    is_free_preview: bool | None = None
