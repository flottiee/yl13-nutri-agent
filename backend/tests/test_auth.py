import asyncio
import base64
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main, session
from backend.storage import DialogStore, migrate
from backend.tests.browser import load_account, sign_in, start

ORIGIN = "https://api.example"
COOKIE = "__Host-nutri"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("FRONTEND_URL", "https://ui.example")
    monkeypatch.setattr(main, "build_agent", lambda **kwargs: None)
    return main.create_app()


@pytest.fixture
def client(app):
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as browser:
        yield browser


def callback(client, state, code="101", **params):
    return client.get("/auth/callback", params={"state": state, "code": code, **params})


def query(client, sql, args=()):
    with sqlite3.connect(client.app.state.settings.database_path) as db:
        return db.execute(sql, args).fetchall()


def test_protocol_and_no_secrets(client, provider, caplog):
    challenge = start(
        client, params={"next": "//bad.example", "redirect_uri": "https://bad.example"}
    )
    verifier = client.cookies[COOKIE + "_pkce"]
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    assert challenge["code_challenge"] == [expected]
    assert challenge["code_challenge_method"] == ["S256"]
    assert challenge["redirect_uri"] == [ORIGIN + "/auth/callback"]
    assert challenge["scope"] == ["login:info"]
    assert challenge["response_type"] == ["code"]
    assert challenge["client_id"] == ["fixture"]

    def respond(request):
        if request.method == "POST":
            assert request.url == "https://oauth.yandex.ru/token"
            assert request.headers["authorization"].startswith("Basic ")
            body = parse_qs(request.content.decode())
            assert body["code_verifier"] == [verifier] and body["code"] == ["private-code"]
            assert body["grant_type"] == ["authorization_code"]
            return httpx.Response(
                200,
                json={
                    "access_token": "private-token",
                    "token_type": "bearer",
                    "refresh_token": "private-refresh",
                },
            )
        assert request.url == "https://login.yandex.ru/info?format=json"
        assert request.headers["authorization"] == "OAuth private-token"
        return httpx.Response(
            200, json={"client_id": "fixture", "id": "123", "login": "private-name"}
        )

    provider(respond)
    result = callback(client, challenge["state"][0], "private-code", next="//bad.example")
    assert result.status_code == 303 and result.headers["location"] == "https://ui.example/"
    assert result.headers["cache-control"] == "no-store"
    assert result.headers["referrer-policy"] == "no-referrer"
    cookie = next(c for c in result.headers.get_list("set-cookie") if c.startswith(COOKIE + "="))
    for flag in ("Secure", "HttpOnly", "SameSite=lax", "Path=/", "Max-Age=604800"):
        assert flag in cookie
    assert "Domain" not in cookie
    sid = client.cookies[COOKIE]
    uid = load_account(client)
    assert query(client, "SELECT id,yandex_id FROM users") == [(uid, "123")]
    assert query(client, "SELECT token_hash FROM sessions") == [(session.digest(sid),)]
    db_dump = str(
        [
            query(client, "SELECT * FROM " + t)
            for t in ("users", "sessions", "oauth_states", "used_codes")
        ]
    )
    for secret in (
        sid,
        verifier,
        "private-code",
        "private-token",
        "private-refresh",
        "private-name",
        "fixture-secret",
    ):
        assert secret not in db_dump + caplog.text + result.text


@pytest.mark.parametrize("case", ["missing", "wrong", "expired", "duplicate", "other-browser"])
def test_state(client, case):
    state = start(client)["state"][0]
    params = [("code", "101")]
    if case != "missing":
        params.append(("state", "x" * 43 if case == "wrong" else state))
    if case == "duplicate":
        params.append(("state", state))
    if case == "expired":
        query(client, "UPDATE oauth_states SET expires_at=1")
    if case == "other-browser":
        start(client)
    assert client.get("/auth/callback", params=params).status_code == 400
    assert not query(client, "SELECT * FROM users")


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"code": ""},
        {"code": "bad code"},
        {"code": ["101", "102"]},
        {"error": "access_denied", "error_description": "private"},
    ],
)
def test_bad_callback_consumes_state(client, extra):
    state = start(client)["state"][0]
    result = client.get("/auth/callback", params={"state": state, **extra})
    if "error" in extra:
        assert result.status_code == 303
        assert result.headers["location"] == "https://ui.example/?login_error=denied"
    else:
        assert result.status_code == 400
    assert callback(client, state).status_code == 400
    assert not query(client, "SELECT * FROM sessions")


@pytest.mark.parametrize(
    ("stage", "error", "status"),
    [
        ("POST", 400, 400),
        ("POST", 500, 502),
        ("GET", 403, 502),
        ("GET", 503, 502),
        ("GET", httpx.ConnectError, 502),
        ("POST", httpx.ReadTimeout, 504),
        ("GET", httpx.ReadTimeout, 504),
        ("POST", httpx.ConnectError, 502),
        ("POST", [], 502),
        ("POST", {"access_token": 12, "token_type": "bearer"}, 502),
        ("GET", {"id": "123", "client_id": "other"}, 502),
        ("GET", {"id": None, "client_id": "fixture"}, 502),
        ("GET", "bad-json", 502),
    ],
)
def test_provider_failure(client, provider, stage, error, status, caplog):
    def respond(request):
        if request.method != stage:
            return httpx.Response(200, json={"access_token": "sensitive", "token_type": "bearer"})
        if isinstance(error, type):
            raise error("sensitive")
        if isinstance(error, int):
            return httpx.Response(error, text="sensitive")
        if error == "bad-json":
            return httpx.Response(200, text="sensitive")
        return httpx.Response(200, json=error)

    provider(respond)
    state = start(client)["state"][0]
    result = callback(client, state)
    assert result.status_code == status
    assert "sensitive" not in result.text + caplog.text
    assert callback(client, state).status_code == 400
    assert not query(client, "SELECT * FROM users")


def test_replay_rotation_expiry_logout(client):
    client.cookies.set(COOKIE, "x" * 43, domain="api.example")
    assert client.get("/auth/me").status_code == 401
    state = start(client)["state"][0]
    verifier = client.cookies[COOKIE + "_pkce"]
    assert callback(client, state).status_code == 303
    client.cookies.set(COOKIE + "_pkce", verifier, domain="api.example")
    assert callback(client, state, "202").status_code == 400
    assert callback(client, start(client)["state"][0]).status_code == 400
    old = client.cookies[COOKIE]
    uid = load_account(client)
    assert old != "x" * 43
    assert sign_in(client) == uid
    sid = client.cookies[COOKIE]
    assert sid != old
    assert client.get("/auth/me", headers={"cookie": COOKIE + "=" + old}).status_code == 401
    assert client.post("/auth/logout").status_code == 204
    assert COOKIE not in client.cookies
    client.cookies.set(COOKIE, sid, domain="api.example")
    assert client.get("/api/dialogs").status_code == 401
    assert sign_in(client) == uid
    query(client, "UPDATE sessions SET expires_at=1")
    assert client.get("/auth/me").status_code == 401
    assert len(query(client, "SELECT * FROM users")) == 1


def test_all_routes_deny_anonymous(client):
    client.cookies.set("nutri_session", "x" * 43)
    assert client.get("/openapi.json").status_code == 404
    for path, methods in client.app.openapi()["paths"].items():
        if path in {"/api/health", "/auth/login", "/auth/callback"}:
            continue
        for method in methods:
            assert client.request(method, path).status_code == 401, (path, method)
    assert client.head("/api/sources/a.pdf").status_code == 401
    assert client.get("/docs").status_code == 404


def test_csrf_cors(client):
    sign_in(client)
    token = client.headers.pop("X-CSRF-Token")
    for route in ("/api/dialogs", "/api/chat", "/auth/logout"):
        assert client.post(route).status_code == 403
        assert client.post(route, headers={"X-CSRF-Token": "bad"}).status_code == 403
        assert (
            client.post(
                route, headers={"Origin": "https://bad.example", "X-CSRF-Token": token}
            ).status_code
            == 403
        )
    for method in ("PATCH", "DELETE", "PUT"):
        assert client.request(method, "/api/dialogs/123").status_code == 403
    pre = client.options(
        "/api/dialogs",
        headers={
            "Origin": "https://ui.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-token",
        },
    )
    assert pre.headers["Access-Control-Allow-Origin"] == "https://ui.example"
    assert pre.headers["Access-Control-Allow-Credentials"] == "true"
    sign_in(client)
    assert client.post("/auth/logout", headers={"X-CSRF-Token": token}).status_code == 403


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("PUBLIC_ORIGIN", "http://api.example"),
        ("FRONTEND_URL", "https://ui.example@bad.example"),
        ("FRONTEND_URL", "//bad.example"),
        ("CORS_ORIGINS", "*"),
        ("CORS_ORIGINS", "http://localhost:3000"),
        ("YANDEX_REDIRECT_URI", "https://api.example/auth/callback?next=evil"),
        ("YANDEX_CLIENT_SECRET", ""),
        ("API_REQUESTS_PER_MINUTE", "0"),
        ("SESSION_TTL_SECONDS", "-1"),
    ],
)
def test_bad_config(app, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        main.create_app()


def test_limit(monkeypatch, app):
    monkeypatch.setenv("API_REQUESTS_PER_MINUTE", "1")
    with TestClient(main.create_app(), base_url=ORIGIN, follow_redirects=False) as client:
        sign_in(client)
        for path in ("/auth/login", "/auth/callback", "/auth/me"):
            result = client.get(path)
            assert result.status_code == 429 and result.headers["Retry-After"]
        assert client.post("/auth/logout").status_code == 204


def test_concurrent_callback_and_logout(client, provider):
    sign_in(client)
    state = start(client)["state"][0]
    started, release = Event(), Event()

    async def delayed(request):
        if request.method == "POST":
            started.set()
            await asyncio.to_thread(release.wait, 4)
            return httpx.Response(200, json={"token_type": "bearer", "access_token": "test"})
        return httpx.Response(200, json={"id": "202", "client_id": "fixture"})

    provider(delayed)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(callback, client, state)
        try:
            assert started.wait(3)
            assert callback(client, state).status_code == 400
            assert client.post("/auth/logout").status_code == 204
        finally:
            release.set()
        assert first.result().status_code == 409
        assert client.get("/auth/me").status_code == 401


@pytest.mark.parametrize("owner_column", [False, True])
def test_archive_untouched(owner_column):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE dialogs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("INSERT INTO dialogs VALUES ('d','private')")
        if owner_column:
            db.execute("ALTER TABLE dialogs ADD COLUMN owner TEXT")
            db.execute("UPDATE dialogs SET owner='abc'")
        db.executescript("""
            CREATE TABLE profile (id TEXT PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL);
            INSERT INTO profile VALUES ('m','abc','secret');
            CREATE TABLE actions (id TEXT PRIMARY KEY, dialog_id TEXT, payload TEXT);
            INSERT INTO actions VALUES ('a','d','{"status":"processing"}');
            CREATE TABLE exchanges (dialog_id TEXT, payload TEXT);
            INSERT INTO exchanges VALUES ('d','history');
            CREATE TABLE memory (id TEXT PRIMARY KEY, dialog_id TEXT, payload TEXT);
            INSERT INTO memory VALUES ('i','d','demo');
        """)
        migrate(db)
        migrate(db)
        db.execute("INSERT INTO users VALUES ('abc','101',1)")
        db.commit()
        store = DialogStore(db, "abc")
        assert store.list_dialogs() == store.profile() == store.list_actions("d") == []
        assert store.recent("d") == store.list_messages("d") == store.list_memory("d") == []
        assert store.decide("d", "a", True) == (None, False)
        assert not store.delete_memory("d", "i")
        assert db.execute("SELECT payload,user_id FROM dialogs").fetchone() == ("private", None)
        assert db.execute("SELECT owner,payload,user_id FROM profile").fetchone() == (
            "abc",
            "secret",
            None,
        )
        assert db.execute("SELECT payload FROM actions").fetchone()[0] == '{"status":"processing"}'
        assert db.execute("SELECT payload FROM exchanges").fetchone()[0] == "history"
        assert db.execute("SELECT payload FROM memory").fetchone()[0] == "demo"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_host_and_proxy_headers(client):
    assert client.get("/auth/login", headers={"Host": "bad.example"}).status_code == 400
    params = start(client, headers={"X-Forwarded-Host": "bad.example", "X-Forwarded-Proto": "http"})
    assert params["redirect_uri"] == [ORIGIN + "/auth/callback"]


def test_local_login_without_credentials_fails_closed(monkeypatch):
    monkeypatch.delenv("YANDEX_CLIENT_SECRET")
    monkeypatch.setattr(main, "build_agent", lambda **kwargs: None)
    with TestClient(main.create_app(), base_url="http://127.0.0.1:8000") as client:
        assert client.get("/auth/login").status_code == 503
        assert client.get("/api/dialogs").status_code == 401
