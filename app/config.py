from pydantic import SecretStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    database_tls: bool = False
    jwt_secret: SecretStr = Field(min_length=32)
    phone_region: str = "IN"
    rate_limit_storage: str = "memory://"
    cors_origins: tuple[str, ...] = (
        "https://bhit-test-bank-ui-eight.vercel.app",
        "http://localhost:5173",
        "http://localhost:5174",
    )


settings = Settings()
