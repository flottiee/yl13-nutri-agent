import os
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, model_validator


LOCAL_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:3000,http://127.0.0.1:3000"
)


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    database_path: str = "nutri.sqlite3"
    require_api_auth: bool = False
    api_username: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]+$")] = "team"
    api_password: SecretStr | None = None
    api_requests_per_minute: int = Field(default=0, ge=0, le=10000)
    mcp_url: str | None = None
    mcp_timeout: float = Field(default=5, gt=0, le=60)
    max_steps: int = Field(default=2, ge=1, le=2)
    chat_timeout: float = Field(default=20, gt=0, allow_inf_nan=False)
    cors_origins: list[str]
    embedding_model: str = "hashing"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str | None = None

    @model_validator(mode="after")
    def validate_auth(self):
        if self.require_api_auth and self.api_password is None:
            raise ValueError("Для тестового API требуется пароль")
        if self.api_password is not None and len(self.api_password.get_secret_value()) < 24:
            raise ValueError("Пароль тестового API должен содержать минимум 24 символа")
        return self


def load_secret(variable: str) -> str | None:
    path = os.getenv(f"{variable}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip() or None
    return os.getenv(variable) or None


def load_settings() -> Settings:
    origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", LOCAL_ORIGINS).split(",")]
    public_origin = os.getenv("PUBLIC_ORIGIN", "").strip()
    if public_origin and public_origin not in origins:
        origins.append(public_origin)
    return Settings.model_validate({
        "database_path": os.getenv("DATABASE_PATH") or "nutri.sqlite3",
        "require_api_auth": os.getenv("REQUIRE_API_AUTH", "false"),
        "api_username": os.getenv("API_USERNAME", "team"),
        "api_password": load_secret("API_PASSWORD"),
        "api_requests_per_minute": os.getenv("API_REQUESTS_PER_MINUTE", "0"),
        "mcp_url": os.getenv("MCP_URL") or None,
        "mcp_timeout": os.getenv("MCP_TIMEOUT_SECONDS", "5"),
        "max_steps": os.getenv("AGENT_MAX_STEPS", "2"),
        "chat_timeout": os.getenv("CHAT_TIMEOUT_SECONDS", "20"),
        "cors_origins": [origin for origin in origins if origin],
        "embedding_model": os.getenv("RAG_EMBEDDING_MODEL") or "hashing",
        "openai_api_key": load_secret("OPENAI_API_KEY"),
        "openai_model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
        "openai_base_url": os.getenv("OPENAI_BASE_URL") or None,
    })
