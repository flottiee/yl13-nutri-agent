import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import chat, main
from backend.tests.browser import load_account, sign_in
from backend.tests.memory_fixture import memory_reply

ORIGIN = "https://public.example"
COOKIE = "__Host-nutri"


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("REQUIRE_API_AUTH", "false")
    # A previous deployment may still point to a team secret.
    monkeypatch.setenv("API_PASSWORD_FILE", str(tmp_path / "unused"))
    agent = Mock()
    agent.respond.return_value = {"answer": "Тестовый ответ", "allowed": True, "sources": []}
    monkeypatch.setattr(main, "build_agent", lambda **kwargs: agent)
    return agent


def browser(app):
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


def test_public_access_and_isolation(agent, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    agent.respond.return_value.update(
        memory_exchange=True,
        memory_extraction=json.loads(memory_reply(content="тренировочный пример", quote="тренировочный пример")),
    )
    with browser(main.create_app()) as owner, browser(main.create_app()) as other, \
            browser(main.create_app()) as guest:
        assert guest.get("/api/health").status_code == 200
        assert guest.get("/auth/callback").status_code == 400
        user = sign_in(owner)
        sid = owner.cookies[COOKIE]
        assert sign_in(other, "202") != user
        dialog = owner.post("/api/dialogs", json={"title": "Личный чат"}).json()
        path = "/api/dialogs/" + dialog["id"]
        log = path + "/messages"
        question = {"message": "Запомни: тренировочный пример"}
        turn = owner.post(log, json=question)
        assert turn.status_code == 201
        action = path + "/actions/" + turn.json()["pending_action_id"] + "/decision"
        assert owner.put(action, json={"decision": "confirm"}).status_code == 200
        item, = owner.get(path + "/memory").json()
        memory = path + "/memory/" + item["id"]

        assert other.get("/api/dialogs", params={"user_id": user}).json() == []
        requests = [
            ("GET", path, None), ("GET", log, None), ("GET", path + "/memory", None),
            ("GET", path + "/actions", None), ("POST", log, question),
            ("PATCH", memory, {"content": "Изменение"}), ("DELETE", memory, None),
            ("PUT", action, {"decision": "confirm"}),
        ]
        for method, url, body in requests:
            response = guest.request(method, url, json=body)
            assert response.status_code == 401 and "WWW-Authenticate" not in response.headers
            assert other.request(method, url, json=body).status_code == 404
        for method, url, body in [
            ("POST", "/api/chat", question), ("POST", "/api/dialogs", {}),
            ("GET", "/auth/me", None), ("POST", "/auth/logout", None),
            ("HEAD", "/api/sources/fixture.pdf", None),
        ]:
            assert guest.request(method, url, json=body).status_code == 401

        token = owner.headers["X-CSRF-Token"]
        assert owner.post("/api/chat", headers={"Origin": "https://bad.example"},
                          json=question).status_code == 403
        assert owner.post("/auth/logout", headers={"X-CSRF-Token": ""}).status_code == 403
        assert other.get("/api/dialogs", headers={"X-CSRF-Token": token}).status_code == 401
        assert owner.get(path + "/memory").json() == [item]
        assert owner.get(log).json()[0]["content"] == question["message"]
        assert owner.post("/auth/logout").status_code == 204
        stale = {"Cookie": f"{COOKIE}={sid}", "X-CSRF-Token": token}
        assert guest.post("/api/chat", headers=stale, json=question).status_code == 401
        assert other.get("/auth/me").status_code == 200
        agent.respond.assert_called_once()


def test_minute_limit_is_shared_by_sessions_of_one_account_only(agent, monkeypatch):
    monkeypatch.setenv("API_REQUESTS_PER_MINUTE", "2")
    with browser(main.create_app()) as client:
        clock = Mock(return_value=100)
        monkeypatch.setattr("backend.access.monotonic", clock)
        owner = sign_in(client)
        first_session = httpx.Cookies(client.cookies)
        first_token = client.headers["X-CSRF-Token"]
        client.cookies.clear()
        assert sign_in(client) == owner
        same_session = httpx.Cookies(client.cookies)
        clock.return_value = 160
        client.cookies.clear()
        assert sign_in(client, "202") != owner
        other_session = httpx.Cookies(client.cookies)
        client.headers.pop("X-CSRF-Token")
        client.cookies.clear()
        client.cookies.update(same_session)
        assert client.get("/api/dialogs").status_code == 200
        client.cookies.clear()
        client.cookies.update(first_session)
        assert client.get("/api/dialogs").status_code == 200
        denied = client.get("/api/dialogs")
        assert denied.status_code == 429 and denied.headers["Retry-After"] == "60"
        assert client.post("/auth/logout", headers={
            "X-CSRF-Token": first_token,
        }).status_code == 204
        client.cookies.clear()
        client.cookies.update(other_session)
        assert client.get("/api/dialogs").status_code == 200


def test_live_limit_shared_by_chat_routes_and_persisted(agent, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("LIVE_CHAT_REQUESTS_PER_DAY", "1")
    now = datetime(2026, 12, 14, 23, 59, tzinfo=UTC)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr(chat, "datetime", clock)
    body = {"message": "Составь рацион на день"}
    with browser(main.create_app()) as owner:
        sign_in(owner)
        assert owner.post("/api/chat", json=body).status_code == 200
        cookies = httpx.Cookies(owner.cookies)
    with browser(main.create_app()) as owner, browser(main.create_app()) as other:
        owner.cookies.update(cookies)
        load_account(owner)
        sign_in(other, "202")
        dialog = other.post("/api/dialogs").json()
        path = f"/api/dialogs/{dialog['id']}/messages"
        for client, url in ((owner, "/api/chat"), (other, path)):
            denied = client.post(url, json=body)
            assert denied.status_code == 429 and denied.headers["Retry-After"] == "60"
        agent.respond.assert_called_once()
        assert other.get(path).json() == []
        clock.now.return_value += timedelta(minutes=1)
        assert other.post(path, json=body).status_code == 201
        assert agent.respond.call_count == 2
