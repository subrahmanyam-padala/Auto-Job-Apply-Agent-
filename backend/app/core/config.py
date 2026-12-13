from functools import lru_cache
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.app.schemas.jobs import JobBoard


class Settings(BaseSettings):
    APP_NAME: str = "AI Job Application Agent"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALGORITHM: str = "HS256"

    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/job_agent"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"

    GMAIL_CLIENT_ID: str = ""
    GMAIL_CLIENT_SECRET: SecretStr = SecretStr("")
    GMAIL_REDIRECT_URI: str = "http://localhost:8000/api/v1/gmail/callback"
    GMAIL_TOKEN_ENCRYPTION_KEY: SecretStr = SecretStr("")

    JOB_DISCOVERY_BOARDS: list[JobBoard] = Field(default_factory=list)
    JOB_DISCOVERY_ENABLED: bool = False
    JOB_DISCOVERY_INTERVAL_MINUTES: int = Field(default=60, ge=15)

    UPLOAD_DIR: str = "uploads/resumes"
    MAX_RESUME_SIZE_MB: int = 10

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("JOB_DISCOVERY_BOARDS")
    @classmethod
    def unique_job_boards(cls, boards: list[JobBoard]) -> list[JobBoard]:
        if len({board.key for board in boards}) != len(boards):
            raise ValueError("Job discovery boards must be unique.")
        return boards


@lru_cache
def get_settings() -> Settings:
    return Settings()
