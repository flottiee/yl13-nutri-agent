import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend import main
from backend.schemas import MemoryItem
from backend.tests.browser import sign_in, signed_client
from backend.tests.meal_fixture import meal_reply
from backend.tests.test_baskets import send
from backend.tests.test_mvp import decide, dialog, team


def pending(client, path, text):
    result = send(client, path, text)
    return next(row for row in client.get(path + "/actions").json() if row["id"] == result["pending_action_id"])


def last_prompt(team):
    return json.loads(team.nutritionist.llm.complete.call_args.args[0][1]["content"])


def test_confirmed_preferences_are_current_across_dialogs_restart_and_removal(team):
    team.nutritionist.llm.complete.side_effect = [
        "Рыбу исключаем из примеров.", "Предпочтение обновлено.", "Обсудили источники белка.",
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        first = pending(client, path, "Запомни: не ем рыбу")
        assert client.get(path + "/memory").json() == []
        assert decide(client, path, first).json()["status"] == "confirmed"
        item, = client.get(path + "/memory").json()
        send(client, path, "Как питаться после прогулки?")
        assert last_prompt(team)["memory"] == ["не ем рыбу"]

        update = pending(client, path, "Запомни: теперь ем рыбу")
        assert update["kind"] == "edit_memory" and update["memory_id"] == item["id"]
        assert client.get(path + "/memory").json() == [item]
        assert decide(client, path, update).json()["status"] == "confirmed"
        duplicate = send(client, path, "Запомни: Теперь ем рыбу.")
        assert "pending_action_id" not in duplicate
        send(client, path, "Как с питанием после тренировки?")
        data = last_prompt(team)
        assert data["memory"] == ["теперь ем рыбу"]
        assert any(row.get("historical_profile") and "Рыбу исключаем" in row["content"] for row in data["history"])
        assert all("Запомни:" not in row["content"] for row in data["history"])
        cookies = dict(client.cookies)

    with signed_client(main.create_app(), cookies) as client:
        other = dialog(client)
        assert send(client, other, "Что ты помнишь обо мне?")["assistant_message"]["content"] == "- теперь ем рыбу"
        route = f"{other}/memory/{item['id']}"
        action = client.delete(route).raise_for_status().json()
        assert decide(client, other, action).json()["status"] == "confirmed"
        assert client.get(other + "/memory").json() == []
        send(client, other, "Какие продукты содержат белок?")
        data = last_prompt(team)
        assert data["memory"] == []
        assert all("теперь ем рыбу" not in row["content"] for row in data["history"])
        sign_in(client, uid="202")
        assert client.get(path + "/memory").status_code == 404
        assert send(client, dialog(client), "Покажи сохранённые предпочтения")["assistant_message"]["content"].endswith(
            "нет подтверждённых записей."
        )


def test_stale_pending_save_cannot_replace_newly_confirmed_preference(team):
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        first = pending(client, path, "Запомни: не ем рыбу")
        second = pending(client, path, "Запомни: ем рыбу")
        assert decide(client, path, second).json()["status"] == "confirmed"
        assert decide(client, path, first).json()["status"] == "stale"
        assert [row["content"] for row in client.get(path + "/memory").json()] == ["ем рыбу"]


def test_legacy_conflict_read_keeps_latest_and_removal_does_not_restore_old_value(team):
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        owner = client.get("/auth/me").json()["user_id"]

        async def insert_legacy():
            now = datetime.now(UTC)
            connection = client.app.state.db
            entries = [
                MemoryItem(id=uuid4(), content="не ем рыбу", is_demo=False, updated_at=now - timedelta(days=1)),
                MemoryItem(id=uuid4(), content="ем рыбу", is_demo=False, updated_at=now),
                MemoryItem(id=uuid4(), content="предпочитаю яблоки", is_demo=False, updated_at=now),
            ]
            with connection:
                connection.executemany("INSERT INTO profile (id, owner, user_id, payload) VALUES (?, '', ?, ?)",
                                       [(str(item.id), owner, item.model_dump_json()) for item in entries])
            return entries

        old, latest, independent = client.portal.call(insert_legacy)
        assert {row["id"] for row in client.get(path + "/memory").json()} == {str(latest.id), str(independent.id)}
        result = client.delete(f"{path}/memory/{latest.id}").raise_for_status().json()
        assert decide(client, path, result).json()["status"] == "confirmed"
        assert [row["id"] for row in client.get(path + "/memory").json()] == [str(independent.id)]

        async def old_value():
            return client.app.state.db.execute("SELECT superseded FROM profile WHERE id=?",
                                               (str(old.id),)).fetchone()

        assert client.portal.call(old_value) == (1,)


def test_targeted_recall_reuses_old_exchange_beyond_recent_history(team, monkeypatch):
    team.nutritionist.llm.complete.side_effect = [
        "Мой ответ об авокадо до длинного обсуждения.",
        *(f"Обсуждение меню {i}" for i in range(20)),
        "Ранее речь шла об авокадо.",
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Как питаться с авокадо?")
        for i in range(20):
            send(client, path, f"Как питаться после прогулки {i}?")

        def prohibited(*args, **kwargs):
            raise AssertionError("Previous answers do not require RAG")

        monkeypatch.setattr(team.nutritionist, "retrieve", prohibited)
        result = send(client, path, "Напомни, что ты говорил об авокадо?")
        data = last_prompt(team)
        assert result["assistant_message"]["allowed"]
        assert data["fragments"] == []
        assert any(row.get("recalled") and "ответ об авокадо" in row["content"] for row in data["history"])
        assert "Обсуждение меню 19" in data["history"][-1]["content"]


def test_changed_preference_requires_refreshing_meal_before_new_basket(team):
    team.nutritionist.llm.complete.side_effect = [meal_reply()]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Рацион на неделю")
        action = pending(client, dialog_path := dialog(client), "Запомни: не ем рыбу")
        assert decide(client, dialog_path, action).json()["status"] == "confirmed"
        draft = send(client, path, "Да, закажи")
        assert "обнови рацион" in draft["assistant_message"]["content"]
        assert "pending_action_id" not in draft
        assert team.nutritionist.llm.complete.call_count == 1


def test_relevant_older_fact_survives_recent_notes_and_profile_supersedes_manual_weight(team, monkeypatch):
    monkeypatch.setenv("API_REQUESTS_PER_MINUTE", "150")
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        for text in ("Запомни: не ем рыбу", "Запомни: мой вес 88 кг"):
            assert decide(client, path, pending(client, path, text)).json()["status"] == "confirmed"
        for index in range(25):
            text = f"Запомни: учебная заметка {index}"
            assert decide(client, path, pending(client, path, text)).json()["status"] == "confirmed"
        assert client.put("/api/account-data/profile", json={"weight": 74.2}).is_success
        other = dialog(client)
        send(client, other, "Рацион на неделю")
        data = last_prompt(team)
        assert data["current_profile"]["weight_kg"] == 74.2
        assert data["memory"][0] == "не ем рыбу"
        assert "мой вес 88 кг" not in data["memory"]
        assert len(data["memory"]) == 20
