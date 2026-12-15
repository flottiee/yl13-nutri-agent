import os
import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    model_validator,
)


def validate_origin(origin: str, secure: bool):
    if not re.fullmatch(r"https?://[a-z0-9.-]+(?::[0-9]{1,5})?", origin):
        raise ValueError("Укажите точный origin без пути и параметров")
    url = urlsplit(origin)
    if url.port == 0 or (url.scheme != "https" and
                         (secure or url.hostname not in {"localhost", "127.0.0.1"})):
        raise ValueError("HTTP разрешён только для локальной разработки")


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    public_origin: str
    frontend_url: str
    redirect_uri: str
    client_id: str = Field(pattern=r"^[a-zA-Z0-9_-]*$")
    client_secret: SecretStr | None
    session_ttl: int = Field(ge=60, le=2592000)

    @property
    def secure(self):
        return self.public_origin.startswith("https://")

    @property
    def cookie(self):
        return "__Host-nutri" if self.secure else "nutri_local"

    database_path: str = "nutri.sqlite3"
    require_api_auth: bool = False
    api_username: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]+$")] = "team"
    api_password: SecretStr | None = None
    api_requests_per_minute: int = Field(default=60, ge=1, le=10000)
    live_chat_requests_per_day: int = Field(default=200, ge=1, le=100000)
    mcp_url: str | None = None
    mcp_timeout: float = Field(default=40, gt=0, le=60)
    max_steps: int = Field(default=2, ge=1, le=2)
    chat_timeout: float = Field(default=20, gt=0, allow_inf_nan=False)
    cors_origins: list[str]
    embedding_model: str = "hashing"
    llm_mode: Literal["auto", "offline", "live"] = "auto"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str | None = None
    openai_project: str | None = None

    @property
    def use_llm(self) -> bool:
        return self.llm_mode == "live" or (
            self.llm_mode == "auto" and self.openai_api_key is not None
        )

    @model_validator(mode="after")
    def validate_auth(self):
        if self.require_api_auth:
            if self.api_password is None:
                raise ValueError("Для тестового API требуется пароль")
            if len(self.api_password.get_secret_value()) < 24:
                raise ValueError("Пароль тестового API должен содержать минимум 24 символа")
        for origin in [self.public_origin, self.frontend_url, *self.cors_origins]:
            validate_origin(origin, self.secure)
        if self.redirect_uri != self.public_origin + "/auth/callback":
            raise ValueError("Некорректный YANDEX_REDIRECT_URI")
        if self.secure and not (self.client_id and self.client_secret):
            raise ValueError("Настройте Яндекс ID")
        if self.use_llm and not self.openai_api_key:
            raise ValueError("Для LLM_MODE=live требуется ключ провайдера")
        if self.use_llm and self.openai_base_url:
            endpoint = urlsplit(self.openai_base_url)
            if (
                not endpoint.hostname or endpoint.username is not None
                or endpoint.query or endpoint.fragment
                or (endpoint.scheme != "https" and (
                    self.secure or endpoint.scheme != "http"
                    or endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}
                ))
            ):
                raise ValueError("Укажите безопасный OPENAI_BASE_URL без учётных данных и параметров")
        return self


def load_secret(variable: str) -> str | None:
    path = os.getenv(f"{variable}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip() or None
    return os.getenv(variable) or None


def load_settings() -> Settings:
    public_origin = os.getenv("PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    frontend = os.getenv("FRONTEND_URL") or public_origin
    origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",")]
    origins.extend([public_origin, frontend])
    llm_mode = os.getenv("LLM_MODE", "auto")
    require_api_auth = TypeAdapter(bool).validate_python(os.getenv("REQUIRE_API_AUTH", "false"))
    return Settings.model_validate({
        "public_origin": public_origin,
        "frontend_url": frontend,
        "redirect_uri": os.getenv("YANDEX_REDIRECT_URI") or public_origin + "/auth/callback",
        "client_id": os.getenv("YANDEX_CLIENT_ID", ""),
        "client_secret": load_secret("YANDEX_CLIENT_SECRET"),
        "session_ttl": os.getenv("SESSION_TTL_SECONDS", "604800"),
        "database_path": os.getenv("DATABASE_PATH") or "nutri.sqlite3",
        "require_api_auth": require_api_auth,
        "api_username": os.getenv("API_USERNAME", "team"),
        "api_password": load_secret("API_PASSWORD") if require_api_auth else None,
        "api_requests_per_minute": os.getenv("API_REQUESTS_PER_MINUTE", "60"),
        "live_chat_requests_per_day": os.getenv("LIVE_CHAT_REQUESTS_PER_DAY", "200"),
        "mcp_url": os.getenv("MCP_URL") or None,
        "mcp_timeout": os.getenv("MCP_TIMEOUT_SECONDS", "40"),
        "max_steps": os.getenv("AGENT_MAX_STEPS", "2"),
        "chat_timeout": os.getenv("CHAT_TIMEOUT_SECONDS", "20"),
        "cors_origins": [origin for origin in origins if origin],
        "embedding_model": os.getenv("RAG_EMBEDDING_MODEL") or "hashing",
        "llm_mode": llm_mode,
        "openai_api_key": None if llm_mode == "offline" else load_secret("OPENAI_API_KEY"),
        "openai_model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
        "openai_base_url": os.getenv("OPENAI_BASE_URL") or None,
        "openai_project": os.getenv("OPENAI_PROJECT") or None,
    })
