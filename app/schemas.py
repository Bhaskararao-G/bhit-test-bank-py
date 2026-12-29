import re

import phonenumbers
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator, model_validator

from app.config import settings


def success(message, data=None):
    return {"success": True, "message": message, "data": data}


def normalize_phone(value: str) -> str:
    try:
        if re.fullmatch(r"\+?[0-9 ()-]{7,30}", value):
            number = phonenumbers.parse(value, settings.phone_region)
            if phonenumbers.is_valid_number(number):
                return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    raise ValueError("Invalid mobile number")


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(RequestBody):
    name: str = Field(min_length=1, max_length=150)
    mobile: str
    email: EmailStr | None = None
    password: SecretStr = Field(min_length=8, max_length=8)
    confirm_password: SecretStr = Field(min_length=8, max_length=8)
    preferred_language: str = Field(default="en", pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")

    @field_validator("name", "mobile", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("mobile")
    @classmethod
    def phone(cls, value):
        return normalize_phone(value)

    @model_validator(mode="after")
    def check_password(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        if not self.password.get_secret_value().strip():
            raise ValueError("Password cannot be blank")
        return self


class Login(RequestBody):
    identifier: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=128)


class Refresh(RequestBody):
    refresh_token: SecretStr = Field(max_length=2048)


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    mobile: str
    email: str | None
    role: str
    preferred_language: str
    is_mobile_verified: bool
    is_email_verified: bool
