import json
from uuid import UUID

import pytest

from backend import main
from backend.baskets import match_product
from backend.products import Product
from backend.storage import DialogStore
from backend.tests.browser import sign_in, signed_client
from backend.tests.meal_fixture import meal_reply
from backend.tests.test_baskets import catalogue, send
from backend.tests.test_mvp import decide, dialog, team


ACCOUNT = "/api/account-data/profile"
PROFILE = {
    "name": "Учебное имя", "age": 31, "goal": "Поддержание формы", "weight": 74.2,
    "calories": 2200, "proteinPct": 25, "fatPct": 30, "carbsPct": 45,
}
DAILY = [("овсяные хлопья", 50), ("гречневая крупа", 90), ("творог", 110)]


def model_data(team):
    messages = team.nutritionist.llm.complete.call_args.args[0]
    return json.loads(messages[1]["content"])


def test_recall_uses_actual_assistant_history_without_retrieval(team, monkeypatch):
    model = team.nutritionist.llm.complete
    marker = "Ужин в 19:45 после прогулки."
    model.side_effect = [marker]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Как питаться после прогулки?")

        def prohibited(*args, **kwargs):
            pytest.fail("A recall question must not need a RAG match")

        monkeypatch.setattr(team.nutritionist, "retrieve", prohibited)
        message = send(client, path, "Что ты говорил ранее?")["assistant_message"]
        assert message["allowed"] and "19:45" in message["content"]
        assert marker in message["content"]
        model.assert_called_once()


def test_long_dialog_reopened_with_plan_and_owner_scoped_quantities(team, catalogue):
    calls, _ = catalogue
    team.nutritionist.llm.complete.side_effect = [meal_reply(ingredients=DAILY)] + ["Обсудили режим."] * 5
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        assert client.put(ACCOUNT, json=PROFILE).is_success
        assert send(client, path, "Рацион на неделю")["assistant_message"]["allowed"]
        data = model_data(team)
        assert data["current_profile"]["weight_kg"] == 74.2
        assert data["saved_nutrition_target"]["kcal_per_day"] == 2200
        assert "Учебное имя" not in json.dumps(data, ensure_ascii=False)
        for _ in range(5):
            send(client, path, "Расскажи о роли белка.")
        other_dialog = dialog(client)
        send(client, other_dialog, "Да, закажи")
        assert client.get(other_dialog + "/actions").json() == []
        cookies = dict(client.cookies)
    with signed_client(main.create_app(), cookies) as client:
        exchange = send(client, path, "Да, закажи")
        action, = client.get(path + "/actions").json()
        assert exchange["pending_action_id"] == action["id"]
        assert action["basket_plan_version"] == 1
        assert [(row["product_id"], row["grams"]) for row in action["basket_items"]] == [
            ("1248", 350), ("232", 630), ("36", 770),
        ]
        assert all(name in {"search_products", "get_basket_product"} for name, _ in calls)
        assert team.nutritionist.llm.complete.call_count == 6
        sign_in(client, uid="202")
        assert client.get(path + "/messages").status_code == 404
        assert decide(client, path, action).status_code == 404


def test_followup_search_then_order_all_uses_plan_and_cached_matches(team, catalogue):
    calls, _ = catalogue
    team.nutritionist.llm.complete.side_effect = [meal_reply(ingredients=[
        ("овсяные хлопья", 60), ("ягоды", 90), ("рыбное филе", 170),
    ])]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Рацион на три дня")
        found = send(client, path, "Подбери продукты к моему рациону")
        assert "pending_action_id" not in found
        assert "ягоды" in found["assistant_message"]["content"]
        assert "Зефир" not in found["assistant_message"]["content"]
        assert "Икра" not in found["assistant_message"]["content"]
        db = client.app.state.db
        async def state():
            owner = db.execute("SELECT user_id FROM dialogs").fetchone()[0]
            store = DialogStore(db, owner)
            return store.meal_state(UUID(path.rsplit("/", 1)[-1]))
        assert client.portal.call(state).products["овсяные хлопья"][0].product_id == "1248"

        draft = send(client, path, "Составь корзину из всего что надо")
        action, = client.get(path + "/actions").json()
        assert draft["pending_action_id"] == action["id"]
        assert [(row["product_id"], row["grams"]) for row in action["basket_items"]] == [("1248", 180)]
        assert "Пропущенные позиции" in draft["assistant_message"]["content"]
        assert "ягоды" in draft["assistant_message"]["content"] and "рыбное филе" in draft["assistant_message"]["content"]
        assert calls.count(("search_products", {"query": "овсяные хлопья"})) == 1
        assert not any(name.startswith("create_") for name, _ in calls)
        assert "pending_action_id" not in send(client, path, "Подтверждаю корзину")
        assert not any(name.startswith("create_") for name, _ in calls)
        assert decide(client, path, action).json()["status"] == "confirmed"
        assert team.nutritionist.llm.complete.call_count == 1


def test_plan_edits_reuse_current_profile_and_preserve_unmodified_days(team, catalogue):
    team.nutritionist.llm.complete.side_effect = [
        meal_reply(ingredients=[("овсяные хлопья", 60), ("рыбное филе", 170), ("творог", 100)]),
        meal_reply(ingredients=[("овсяные хлопья", 60), ("рыбное филе", 170), ("творог", 100)]),
        meal_reply("Обновлён второй день.", ingredients=DAILY),
        meal_reply(ingredients=DAILY),
        meal_reply(ingredients=[("овсяные хлопья", 50), ("гречневая крупа", 90), ("яблоко", 100)]),
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        assert client.put(ACCOUNT, json=PROFILE).is_success
        send(client, path, "Рацион на три дня")
        longer = send(client, path, "А если на неделю?")
        assert "7**" in longer["assistant_message"]["content"]
        assert model_data(team)["active_meal"]["menu"][0][0] == [1, 2, 3]
        assert client.put(ACCOUNT, json={**PROFILE, "weight": 72.1}).is_success
        result = send(client, path, "Измени второй день")
        data = model_data(team)
        assert data["current_profile"]["weight_kg"] == 72.1
        assert data["active_meal"]["historical_profile"] is True
        assert data["history"][-1]["historical_profile"] is True
        assert "**Дни 1, 3, 4, 5, 6, 7**" in result["assistant_message"]["content"]
        assert "**День 2**" in result["assistant_message"]["content"]
        assert "рыбное филе" in result["assistant_message"]["content"]
        no_fish = send(client, path, "Без рыбы")
        assert "рыбное филе" not in no_fish["assistant_message"]["content"]
        replacement = send(client, path, "Замени творог")
        text = replacement["assistant_message"]["content"]
        assert replacement["assistant_message"]["allowed"] and "яблоко" in text and "творог" not in text


def test_draft_stale_after_plan_changes_and_adding_packs_uses_card(team, catalogue):
    team.nutritionist.llm.complete.side_effect = [meal_reply(meals=1, ingredients=[("овсяные хлопья", 100)])]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Рацион на день, 1 приём пищи")
        send(client, path, "Составь корзину")
        send(client, path, "Добавь ещё две упаковки")
        first, second = client.get(path + "/actions").json()
        assert first["basket_items"][0]["grams"] == 100
        assert second["basket_items"][0]["grams"] == 900
        assert decide(client, path, first).json()["status"] == "stale"
        send(client, path, "Пересчитай корзину на три дня")
        third = client.get(path + "/actions").json()[-1]
        assert third["basket_plan_version"] == 2 and third["basket_items"][0]["grams"] == 300
        assert decide(client, path, second).json()["status"] == "stale"


def test_edit_of_active_basket_recalculates_pending_proposal(team, catalogue):
    team.nutritionist.llm.complete.side_effect = [
        meal_reply(ingredients=DAILY),
        meal_reply(ingredients=[("овсяные хлопья", 50), ("гречневая крупа", 90), ("куриное филе", 140)]),
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Рацион на день")
        send(client, path, "Составь корзину")
        edited = send(client, path, "Замени творог в рационе")
        original, revised = client.get(path + "/actions").json()
        assert edited["pending_action_id"] == revised["id"]
        assert original["status"] == "stale"
        assert revised["basket_plan_version"] == 2 and revised["status"] == "pending"
        assert all(row["product_id"] != "36" for row in revised["basket_items"])
    assert not any(name.startswith("create_") for name, _ in catalogue[0])


def test_adding_packs_to_manual_basket_replaces_pending_proposal(team, catalogue):
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Корзина: творог 100 г")
        send(client, path, "Добавь ещё две упаковки творога")
        original, revised = client.get(path + "/actions").json()
        assert original["status"] == "stale"
        assert revised["status"] == "pending"
        assert revised["basket_items"][0]["grams"] == 900


@pytest.mark.parametrize("menu", [
    meal_reply(meals=1, ingredients=DAILY),
    json.dumps({"answer": "Слишком много вариантов", "menu": json.loads(meal_reply(ingredients=DAILY))["menu"] * 4}),
])
def test_incomplete_plan_is_rejected_without_catalogue_calls(team, catalogue, menu):
    team.nutritionist.llm.complete.side_effect = [menu]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        malformed = send(client, path, "Рацион на три дня и собери корзину")
        assert not malformed["assistant_message"]["allowed"]
        assert "дней или приёмов пищи" in malformed["assistant_message"]["content"]
        assert client.get(path + "/actions").json() == []
    assert catalogue[0] == []


@pytest.mark.parametrize(("ingredient", "wrong", "right"), [
    ("ягоды", "Зефир со вкусом малины и черники", "Ягоды замороженные"),
    ("рыбное филе", "Икра тресковых рыб с копчёным лососем", "Филе трески замороженное"),
])
def test_automatic_catalogue_matching_checks_product_type(ingredient, wrong, right):
    bad = Product(name=wrong, product_id="1")
    good = Product(name=right, product_id="2")
    assert match_product(ingredient, [bad]) is None
    assert match_product(ingredient, [bad, good], grams=140) == good


def test_profile_question_has_no_retrieval_and_keeps_account_data_current(team, monkeypatch):
    def prohibited(*args, **kwargs):
        pytest.fail("A question about the current account does not require RAG")

    monkeypatch.setattr(team.nutritionist, "retrieve", prohibited)
    with signed_client(main.create_app()) as client:
        assert client.put(ACCOUNT, json=PROFILE).is_success
        answer = send(client, dialog(client), "Какой у меня вес?")["assistant_message"]
        assert answer["allowed"] and "74,2 кг" in answer["content"]
        team.nutritionist.llm.complete.assert_not_called()


def test_rejected_plan_edit_keeps_previous_state(team, catalogue):
    team.nutritionist.llm.complete.side_effect = [
        meal_reply(ingredients=DAILY),
        meal_reply(ingredients=[("овсяные хлопья", 50), ("филе трески", 90), ("творог", 110)]),
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Рацион на день")
        assert not send(client, path, "Без рыбы")["assistant_message"]["allowed"]
        send(client, path, "Закажи всё")
        action, = client.get(path + "/actions").json()
        assert action["basket_plan_version"] == 1
        assert [(row["product_id"], row["grams"]) for row in action["basket_items"]] == [
            ("1248", 50), ("232", 90), ("36", 110),
        ]


@pytest.mark.parametrize(("ingredient", "label"), [
    ("яблоки", "Яблоко Медовый хруст"),
    ("гречневая крупа", "Крупа гречневая ядрица 900 г"),
    ("куриное филе", "Филе грудки цыпленка-бройлера"),
    ("брокколи", "Капуста брокколи быстрозам 400 г"),
    ("рыбное филе", "Пикша филе порционное зам 400 г"),
])
def test_raw_catalogue_food_can_match_common_ingredient_names(ingredient, label):
    product = Product(name=label, product_id="1")
    assert match_product(ingredient, [product], grams=600) == product


def test_full_profile_supplies_existing_calculator_target_without_extra_model_calls(team):
    team.nutritionist.llm.complete.side_effect = [meal_reply(ingredients=DAILY)]
    with signed_client(main.create_app()) as client:
        assert client.put(ACCOUNT, json={
            "age": 31, "goal": "Поддержание формы", "weight": 74.2,
            "height": 171, "gender": "female", "activity": "mid",
        }).is_success
        assert send(client, dialog(client), "Рацион на неделю")["assistant_message"]["allowed"]
        data = model_data(team)
        target = data["estimated_nutrition_target"]
        assert target["calories"] > 2000 and target["protein_g"] > 100
        assert "saved_nutrition_target" not in data
        assert team.nutritionist.llm.complete.call_count == 1


@pytest.mark.parametrize("repair_valid", [True, False])
def test_three_day_meal_repairs_compound_ingredient_once(team, catalogue, repair_valid):
    valid = meal_reply(ingredients=DAILY)
    invalid = json.loads(valid)
    invalid["menu"][0]["meals"][0]["ingredients"][0]["name"] = "салат из огурцов и помидоров"
    bad = json.dumps(invalid, ensure_ascii=False)
    provider = team.nutritionist.llm.complete
    provider.side_effect = [bad, valid if repair_valid else bad]
    with signed_client(main.create_app()) as client:
        assert client.put(ACCOUNT, json=PROFILE).is_success
        response = send(client, dialog(client), "Составь мне рацион на три дня с учётом моего профиля")
        assert response["assistant_message"]["allowed"] is repair_valid
    assert provider.call_count == 2
    assert "Предыдущий вариант отклонён" in str(provider.call_args)
