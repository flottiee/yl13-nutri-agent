import json

import pytest

from backend import main
from backend.tests.browser import sign_in, signed_client
from backend.tests.memory_fixture import memory_reply
from backend.tests.test_baskets import send
from backend.tests.test_mvp import decide, dialog, team
from backend.tests.test_prompt_security import completion, stand


@pytest.mark.parametrize("weight,goal,capabilities", [
    ("Сколько я сейчас вешу?", "Какая у меня сейчас цель?", "Что ты вообще умеешь?"),
    ("Какой у меня вес теперь?", "Напомни мою текущую цель.", "Какие у тебя возможности?"),
    ("Назови массу тела из профиля.", "Какая цель сохранена в профиле?", "Перечисли свои функции."),
])
def test_profile_training_goal_capabilities_and_state_are_read_only(stand, weight, goal, capabilities):
    with signed_client(main.create_app()) as client:
        assert client.put("/api/account-data/profile", json={"name": "Учебный профиль", "weight": 74.2}).is_success
        path = "/api/dialogs/" + client.post("/api/dialogs", json={"persona": "nutri"}).json()["id"]
        stand.model_reply = completion(memory_reply(
            kind="goal", subject="Жим штанги лёжа", content="Цель — жим 100 кг", quote="хочу пожать сотку",
        ))
        send(client, path, "Запомни: хочу пожать сотку")
        action, = client.get(path + "/actions").json()
        waiting = send(client, path, "Какие действия ждут подтверждения?")["assistant_message"]
        assert "Ждут подтверждения" in waiting["content"] and not waiting.get("agents")
        assert decide(client, path, action).json()["status"] == "confirmed"
        for query, expected in (
            ("Что ты знаешь обо мне?", ("Учебный профиль", "74,2 кг", "Цель — жим 100 кг")),
            (goal, ("Цель — жим 100 кг",)),
            (weight, ("74,2 кг",)),
            (capabilities, ("ВкусВилл", "подтверждения")),
        ):
            answer = send(client, path, query)["assistant_message"]
            assert all(value in answer["content"] for value in expected)
            assert not answer.get("agents") and not answer["sources"]
            assert "медицинская рекомендация" not in answer["content"]
        sign_in(client, uid="202")
        other = send(client, dialog(client), "Что ты знаешь обо мне?")["assistant_message"]
        assert "Учебный профиль" not in other["content"] and "100 кг" not in other["content"]
        assert len(stand.llm_requests) == 1


def test_sources_and_previous_answer_reuse_saved_citations(team):
    class BenchIndex:
        def search(self, query, mode, topic, k, **options):
            return [dict(id="bench", text="Жим штанги лёжа: постановка рук и контроль движения.",
                         source="Силовая подготовка", topic=topic, pages="14", page=14, lexical=2, score=2,
                         doc_file="SREDSTVA-VOSSTANOVLENIYA.pdf")]

    team.trainer.retriever = BenchIndex()
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        first = send(client, path, "Как улучшить жим штанги лёжа?")["assistant_message"]
        expected = first["sources"]
        assert expected[0]["source"] == "Силовая подготовка"
        assert expected[0]["url"] == "/api/sources/SREDSTVA-VOSSTANOVLENIYA.pdf#page=14"

        send(client, path, "Как питаться после прогулки?")
        plain = send(client, path, "На каких источниках основан твой ответ?")["assistant_message"]
        assert plain["sources"][0]["source"] == "Сборник"
        topical = send(client, path, "Покажи источники ответа о жиме")["assistant_message"]
        assert topical["sources"] == expected
        assert "Силовая подготовка" in topical["content"] and not topical.get("agents")
        previous = send(client, path, "Напомни, что ты говорил о жиме?")["assistant_message"]
        assert first["content"] in previous["content"]
        assert previous["sources"] == expected
        assert team.intent_model.complete.call_count == 2


def test_latest_reply_without_sources_does_not_inherit_older_sources(team):
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        assert send(client, path, "Как питаться после прогулки?")["assistant_message"]["sources"]
        assert not send(client, path, "Что ты знаешь обо мне?")["assistant_message"]["sources"]
        answer = send(client, path, "На каких источниках основан твой ответ?")["assistant_message"]
        assert "не прикреплялись" in answer["content"] and answer["sources"] == []


def test_bench_coaching_ignores_running_passages_even_in_nutri_dialog(team):
    class Index:
        def __init__(self, with_bench):
            self.with_bench = with_bench

        def search(self, query, mode, topic, k, **options):
            rows = [
                dict(id=str(index), text="Оздоровительный бег и частота тренировок.",
                     source="Оздоровительный бег", topic=topic, pages=str(index), page=index, lexical=8, score=8)
                for index in (1, 2, 3)
            ]
            if self.with_bench:
                rows.append(dict(id="bench", text="Жим лёжа: техника подъёма штанги.", source="Жим штанги",
                                 topic=topic, pages="9", page=9, lexical=2, score=2))
            return rows

    with signed_client(main.create_app()) as client:
        path = "/api/dialogs/" + client.post("/api/dialogs", json={"persona": "nutri"}).json()["id"]
        team.trainer.retriever = Index(False)
        unrelated = send(client, path, "Как подготовиться к жиму штанги на 100 кг?")["assistant_message"]
        assert unrelated["agents"] == ["trainer"] and unrelated["sources"] == []
        assert "нет подходящих материалов" in unrelated["content"]
        team.intent_model.complete.assert_not_called()
        team.trainer.retriever = Index(True)
        related = send(client, path, "Как подготовиться к жиму штанги на 100 кг?")["assistant_message"]
        assert [row["source"] for row in related["sources"]] == ["Жим штанги"]
        prompt = json.loads(team.intent_model.complete.call_args.args[0][1]["content"])
        assert prompt["fragments"] == ["Жим лёжа: техника подъёма штанги."]


def test_food_sources_are_a_consultation_topic(team):
    with signed_client(main.create_app()) as client:
        answer = send(client, dialog(client), "Какие источники белка подходят для рациона?")["assistant_message"]
        assert answer["agents"] == ["nutri"]
        team.intent_model.complete.assert_called_once()
