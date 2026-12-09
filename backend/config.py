import os

from pydantic import BaseModel, Field, SecretStr


LOCAL_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:3000,http://127.0.0.1:3000"
)


class Settings(BaseModel):
    chat_timeout: float = Field(default=20, gt=0, allow_inf_nan=False)
    cors_origins: list[str]
    embedding_model: str = "hashing"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str | None = None


def load_settings() -> Settings:
    origins = os.getenv("CORS_ORIGINS", LOCAL_ORIGINS).split(",")
    return Settings.model_validate({
        "chat_timeout": os.getenv("CHAT_TIMEOUT_SECONDS", "20"),
        "cors_origins": [origin.strip() for origin in origins if origin.strip()],
        "embedding_model": os.getenv("RAG_EMBEDDING_MODEL") or "hashing",
        "openai_api_key": os.getenv("OPENAI_API_KEY") or None,
        "openai_model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
        "openai_base_url": os.getenv("OPENAI_BASE_URL") or None,
    })
