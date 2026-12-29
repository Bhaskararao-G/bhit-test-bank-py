from typing import Literal

from pydantic import SecretStr, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PartnerType = Literal["individual", "institute", "publisher", "organization"]
DocumentType = Literal["identity_proof", "business_registration", "address_proof",
                       "pan", "gst_certificate", "bank_verification"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    database_tls: bool = False
    jwt_secret: SecretStr = Field(min_length=32)
    phone_region: str = "IN"
    rate_limit_storage: str = "memory://"
    partner_storage: Literal["local", "s3", "disabled"] = "local"
    partner_file_dir: str = ".partner-files"
    partner_s3_bucket: str | None = None
    partner_s3_endpoint: str | None = None
    partner_required_documents: dict[PartnerType, list[DocumentType]] = {
        "individual": [],
        "institute": [],
        "publisher": [],
        "organization": [],
    }
    cors_origins: tuple[str, ...] = (
        "https://bhit-test-bank-ui-eight.vercel.app",
        "http://localhost:5173",
        "http://localhost:5174",
    )

    @field_validator("partner_required_documents")
    @classmethod
    def check_document_rules(cls, value):
        from typing import get_args
        if set(value) != set(get_args(PartnerType)):
            raise ValueError("Set a document list for each partner type, using [] for optional uploads")
        return value


settings = Settings()
