import os
from urllib.parse import parse_qs

import httpx
import pytest

from backend import auth


@pytest.fixture(autouse=True)
def provider(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith(
            (
                "API_",
                "REQUIRE_API_",
                "OPENAI_", "LLM_MODE", "LIVE_CHAT_",
                "YANDEX_",
                "MCP_",
                "CORS_",
                "SESSION_TTL",
                "FRONTEND_URL",
                "PUBLIC_ORIGIN",
            )
        ):
            monkeypatch.delenv(name)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("YANDEX_CLIENT_ID", "fixture")
    monkeypatch.setenv("YANDEX_CLIENT_SECRET", "fixture-secret")
    identities = {}

    def respond(request):
        if str(request.url) == "https://oauth.yandex.ru/token":
            code = parse_qs(request.content.decode())["code"][0]
            identities["OAuth token-" + code] = code.split("-")[0]
            return httpx.Response(
                200, json={"token_type": "bearer", "access_token": "token-" + code}
            )
        assert str(request.url) == "https://login.yandex.ru/info?format=json"
        return httpx.Response(
            200, json={"client_id": "fixture", "id": identities[request.headers["Authorization"]]}
        )

    def install(handler):
        monkeypatch.setattr(
            auth,
            "provider_client",
            lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

    install(respond)
    return install
