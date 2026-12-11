from threading import Event
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError

from backend import main


@pytest.fixture
def agent(monkeypatch):
    for variable in ("CHAT_TIMEOUT_SECONDS", "CORS_ORIGINS", "OPENAI_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    agent = Mock()
    monkeypatch.setattr(main, "build_agent", Mock(return_value=agent))
    return agent


def test_health_and_cors(agent):
    with TestClient(main.create_app()) as client:
        health = client.get("/api/health")
        preflight = client.options(
            "/api/chat",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_chat_returns_answer_and_sources(agent):
    agent.respond.return_value = {
        "answer": "Пример ответа",
        "allowed": True,
        "sources": [
            {"source": "Методические рекомендации", "pages": "12–13", "page": 12},
            {"source": "Таблица калорийности", "pages": "-", "page": None},
        ],
        "chunks": [{"text": "Полный текст документа"}],
    }

    with TestClient(main.create_app()) as client:
        response = client.post("/api/chat", json={"message": " Тренировка дома "})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Пример ответа",
        "allowed": True,
        "sources": [
            {"source": "Методические рекомендации", "pages": "12–13", "page": 12},
            {"source": "Таблица калорийности", "pages": None, "page": None},
        ],
    }
    agent.respond.assert_called_once_with("Тренировка дома")


@pytest.mark.parametrize("body", [{}, {"message": "  "}, {"message": "а" * 4001}])
def test_chat_rejects_invalid_input(agent, body):
    with TestClient(main.create_app()) as client:
        response = client.post("/api/chat", json=body)

    assert response.status_code == 422
    agent.respond.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status"),
    [(APIConnectionError, 502), (APITimeoutError, 504), (RuntimeError, 500)],
)
def test_chat_handles_errors(agent, error, status):
    if error is RuntimeError:
        agent.respond.side_effect = error("private-error-detail")
    else:
        agent.respond.side_effect = error(request=httpx.Request("POST", "https://example.com"))

    with TestClient(main.create_app()) as client:
        response = client.post("/api/chat", json={"message": "Тренировка дома"})

    assert response.status_code == status
    assert "private-error-detail" not in response.text


def test_chat_deadline_keeps_worker_slot_until_completion(agent, monkeypatch):
    monkeypatch.setenv("CHAT_TIMEOUT_SECONDS", "0.05")
    release_worker = Event()
    agent.respond.side_effect = lambda _: release_worker.wait(5)

    with TestClient(main.create_app()) as client:
        try:
            response = client.post("/api/chat", json={"message": "Тренировка дома"})
            assert response.status_code == 504
            assert client.get("/api/health").status_code == 200
            assert client.post("/api/chat", json={"message": "Тренировка дома"}).status_code == 503
            assert agent.respond.call_count == 1
        finally:
            release_worker.set()


def test_dialog_history_and_sources(agent):
    agent.respond.return_value = {
        "answer": "Ответ с источником",
        "allowed": True,
        "sources": [{"source": "Таблица калорийности", "pages": "-", "page": None}],
    }

    with TestClient(main.create_app()) as client:
        assert client.get("/api/dialogs").json() == []
        created = client.post("/api/dialogs", json={"title": " Тренировки "})
        assert created.status_code == 201
        dialog = created.json()
        assert dialog["title"] == "Тренировки"
        path = f"/api/dialogs/{dialog['id']}"
        assert client.get(path).json() == dialog
        assert client.get("/api/dialogs").json() == [dialog]
        assert client.get(f"{path}/messages").json() == []
        assert client.get(f"{path}/memory").json() == []
        assert client.get(f"{path}/actions").json() == []

        response = client.post(f"{path}/messages", json={"message": " Тренировка дома "})
        assert response.status_code == 201
        messages = response.json()
        assert messages["user_message"]["role"] == "user"
        assert messages["user_message"]["content"] == "Тренировка дома"
        assistant = messages["assistant_message"]
        assert assistant["role"] == "assistant"
        assert assistant["content"] == "Ответ с источником"
        assert assistant["allowed"] is True
        assert assistant["sources"] == [
            {"source": "Таблица калорийности", "pages": None, "page": None}
        ]
        assert client.get(f"{path}/messages").json() == [messages["user_message"], assistant]

        second = client.post("/api/dialogs")
        assert second.status_code == 201
        assert client.get(f"/api/dialogs/{second.json()['id']}/messages").json() == []
        assert client.get("/api/dialogs").json() == [second.json(), dialog]

    agent.respond.assert_called_once_with("Тренировка дома")


def test_failed_message_leaves_history_empty_and_agent_refusal_is_stored(agent):
    agent.respond.side_effect = [
        RuntimeError("internal detail"),
        {"answer": "Запрос отклонён", "allowed": False, "sources": []},
    ]
    with TestClient(main.create_app()) as client:
        dialog = client.post("/api/dialogs").json()
        messages = f"/api/dialogs/{dialog['id']}/messages"
        assert client.post(messages, json={"message": " "}).status_code == 422
        assert client.post(messages, json={"message": "Вопрос"}).status_code == 500
        assert client.get(messages).json() == []
        refused = client.post(messages, json={"message": "Вопрос"})
        assert refused.status_code == 201
        assistant = refused.json()["assistant_message"]
        assert assistant["allowed"] is False
        assert assistant["sources"] == []
        assert client.get(messages).json()[-1] == assistant


def test_demo_memory_and_action_decisions(agent):
    with TestClient(main.create_app()) as client:
        dialog = client.post("/api/dialogs", json={"demo": True}).json()
        assert dialog["demo"] is True
        path = f"/api/dialogs/{dialog['id']}"
        another = client.post("/api/dialogs", json={"demo": True}).json()

        item, = client.get(f"{path}/memory").json()
        assert item["is_demo"] is True
        memory = f"{path}/memory/{item['id']}"
        assert client.patch(memory, json={"content": None}).status_code == 422
        assert client.patch(memory, json={"content": " "}).status_code == 422
        edited = client.patch(memory, json={"content": " Обновлённая запись "})
        assert edited.status_code == 200
        assert edited.json()["content"] == "Обновлённая запись"
        assert client.get(f"{path}/memory").json() == [edited.json()]
        assert client.delete(
            f"/api/dialogs/{another['id']}/memory/{item['id']}"
        ).status_code == 404
        removed = client.delete(memory)
        assert removed.status_code == 204 and removed.content == b""
        assert client.get(f"{path}/memory").json() == []
        assert client.delete(memory).status_code == 404

        actions = client.get(f"{path}/actions").json()
        assert len(actions) == 2
        for action, decision, status in zip(
            actions, ("confirm", "reject"), ("confirmed", "rejected"), strict=True
        ):
            assert action["status"] == "pending" and action["is_demo"] is True
            route = f"{path}/actions/{action['id']}/decision"
            first = client.put(route, json={"decision": decision})
            assert first.status_code == 200 and first.json()["status"] == status
            assert client.put(route, json={"decision": decision}).json() == first.json()
            opposite = "reject" if decision == "confirm" else "confirm"
            assert client.put(route, json={"decision": opposite}).status_code == 409
        assert [action["status"] for action in client.get(f"{path}/actions").json()] == [
            "confirmed", "rejected"
        ]
        assert client.get(f"/api/dialogs/{another['id']}/actions").json()[0]["status"] == "pending"

    agent.respond.assert_not_called()


def test_dialog_openapi_and_cors(agent, monkeypatch):
    frontend = "http://localhost:4173"
    monkeypatch.setenv("CORS_ORIGINS", frontend)
    base = "/api/dialogs"
    dialog = base + "/{dialog_id}"
    messages = dialog + "/messages"
    memory = dialog + "/memory"
    action = dialog + "/actions"
    decision = action + "/{action_id}/decision"
    with TestClient(main.create_app()) as client:
        docs = client.get("/docs")
        assert docs.status_code == 200 and "/openapi.json" in docs.text
        schema = client.get("/openapi.json").json()
        paths = schema["paths"]
        assert set(paths[base]) == {"get", "post"}
        assert set(paths[messages]) == {"get", "post"}
        assert set(paths[memory + "/{memory_id}"]) == {"patch", "delete"}
        assert set(paths[action]) == {"get"}
        assert set(paths[decision]) == {"put"}
        assert set(paths[messages]["post"]["responses"]) == {
            "201", "404", "422", "500", "502", "503", "504"
        }
        assert "409" in paths[decision]["put"]["responses"]
        delete_response = paths[memory + "/{memory_id}"]["delete"]["responses"]["204"]
        assert "content" not in delete_response
        history_items = paths[messages]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]["items"]
        assert history_items["discriminator"]["propertyName"] == "role"

        for method, route in (
            ("POST", base),
            ("PATCH", memory + "/{memory_id}"),
            ("DELETE", memory + "/{memory_id}"),
            ("PUT", decision),
        ):
            preflight = client.options(route, headers={
                "Origin": frontend,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "content-type",
            })
            assert preflight.status_code == 200
            assert preflight.headers["Access-Control-Allow-Origin"] == frontend

        unknown = f"{base}/00000000-0000-0000-0000-000000000000"
        response = client.get(unknown, headers={"Origin": frontend})
        assert response.status_code == 404
        assert response.headers["Access-Control-Allow-Origin"] == frontend
        assert client.get(f"{base}/invalid").status_code == 422

        disallowed = client.options(base, headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        })
        assert disallowed.status_code == 400
        assert "Access-Control-Allow-Origin" not in disallowed.headers
