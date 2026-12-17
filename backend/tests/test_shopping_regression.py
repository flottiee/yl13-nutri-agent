import json
from unittest.mock import AsyncMock

import pytest

from backend import main
from backend.baskets import Ingredient, MealBasketDraft, suitable_product
from backend.products import Product, Products
from catalogue.models import BasketProduct
from backend.tests.browser import signed_client
from backend.tests.meal_fixture import meal_reply
from backend.tests.test_baskets import catalogue, intent, send
from backend.tests.test_mvp import decide, dialog, team


@pytest.mark.parametrize("query,good,bad", [
    ("свежие ягоды", "Ягоды свежие", "Йогурт с ягодами"),
    ("ягоды", "Черника замороженная", "Варенье из черники"),
    ("филе трески", "Филе трески замороженное", "Филе судака"),
    ("филе трески", "Филе трески замороженное", "Фарш из трески"),
    ("обычный творог 5% без добавок", "Творог 5% 400 г", "Творожный десерт 5% с ванилью"),
    ("кефир 2,5%", "Кефир 2,5% 500 г", "Кефир 1% 500 г"),
    ("яблоки", "Яблоко Гала", "Напиток со вкусом яблока"),
])
def test_semantic_filter(query, good, bad):
    assert suitable_product(query, good)
    assert not suitable_product(query, bad)


@pytest.mark.parametrize("nutrition,add,nutrition_fields,portion", [
    ("Покажи КБЖУ второго товара на 50 граммов", "Добавь две упаковки этого товара в корзину",
     {"choice": 2, "terms": ["второй товар"], "grams": 50}, {"choice": 2, "name": "этот товар", "packages": 2}),
    ("Сколько калорий в 50 г второй позиции?", "Положи в корзину 2 упаковки этой позиции",
     {"choice": 0, "grams": 0, "portions": [{"choice": 2, "grams": 50}]}, {"packages": 2}),
    ("Для товара второго в списке рассчитай КБЖУ на 0,05 кг", "Хочу две штуки выбранного товара",
     {"choice": 1, "grams": 100}, {"choice": 1, "packages": 1}),
])
def test_second_product_remains_focus_when_old_basket_exists(team, catalogue, nutrition, add, nutrition_fields, portion):
    calls, _ = catalogue
    team.nutritionist.llm.complete.side_effect = [
        intent("search", terms=["протеиновые батончики"]),
        intent("nutrition", **nutrition_fields),
        intent("basket", portions=[portion]),
    ]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        old_id = send(client, path, "Корзина: овсяные хлопья 400 г")["pending_action_id"]
        send(client, path, "Найди батончики")
        calculated = send(client, path, nutrition)["assistant_message"]
        assert calculated["allowed"] and "На 50 г" in calculated["content"]
        result = send(client, path, add)
        old, fresh = client.get(path + "/actions").json()
        assert old["id"] == old_id and result["pending_action_id"] == fresh["id"]
        assert fresh["basket_items"][0]["product_id"] == "107000"
        assert fresh["basket_items"][0]["grams"] == 100
        assert ("calculate_nutrition", {"product_id": "107000", "grams": 50}) in calls
        assert not any(name == "create_basket" for name, _ in calls)
        assert decide(client, path, fresh, "reject").json()["status"] == "rejected"
        assert decide(client, path, fresh).status_code == 409
    _, nutrition_call, basket_call = team.intent_model.complete.call_args_list
    for call in (nutrition_call, basket_call):
        data = json.loads(call.args[0][1]["content"])
        assert data["reference_choice"] == 2
        assert data["choices"][1]["product_id"] == "107000"
    assert data["focused_choice"] == 2


@pytest.mark.parametrize("meal_query", [
    "Составь рацион на три дня с учётом моего профиля",
    "Предложи мне меню на 3 дня на основе данных моего профиля",
    "Составь на трое суток меню с учётом моих целей и веса",
])
def test_profile_meal_survives_search_and_persists(team, catalogue, meal_query):
    calls, _ = catalogue
    team.intent_model.complete.side_effect = [
        intent("search", terms=["творог 5%"]),
        meal_reply(),
    ]
    with signed_client(main.create_app()) as client:
        client.put("/api/account-data/profile", json={"weight": 77, "goal": "Поддержание веса"}).raise_for_status()
        path = dialog(client)
        assert "5%" in send(client, path, "Найди творог 5%")["assistant_message"]["content"]
        meal = send(client, path, meal_query)["assistant_message"]
        assert meal["allowed"] and meal["agents"] == ["nutri"]
        assert "Дни 1, 2, 3" in meal["content"]
        state = send(client, path, "Покажи сохранённый рацион")["assistant_message"]
        assert "Сохранён рацион на 3 дн." in state["content"] and not state.get("agents")
    assert calls == [("search_products", {"query": "творог 5%"})]
    meal_call = team.intent_model.complete.call_args
    assert json.loads(meal_call.args[0][1]["content"])["current_profile"]["weight_kg"] == 77
    assert meal_call.kwargs["response_format"]["json_schema"]["name"] == "meal_basket_plan"


@pytest.mark.parametrize("order,ingredients,expected_error", [
    ("Да, закажи всё необходимое", [{"name": "овсяные хлопья", "grams": "50 г"}],
     "menu.meals.ingredients.grams:int_type"),
    ("Оформи закупку продуктов для этого меню", [{"name": "рис", "grams": 150, "basis": "cooked"}],
     "menu.meals.ingredients:missing_purchase_grams"),
    ("Подготовь корзину по этому рациону", [{"name": "салат из огурцов и томатов", "grams": 150}],
     "menu.meals.ingredients:compound_ingredient"),
])
def test_failed_meal_followup_never_dispatches_a_consultation_or_purchase(
    team, catalogue, caplog, order, ingredients, expected_error,
):
    calls, _ = catalogue
    bad_meal = json.dumps({"answer": "Меню", "menu": [{"meals": [
        {"title": title, "ingredients": ingredients} for title in ("Завтрак", "Обед", "Ужин")
    ]}]})
    drafts = [bad_meal] * (2 if expected_error.endswith(":compound_ingredient") else 1)
    team.intent_model.complete.side_effect = [*drafts, intent("menu_basket")]
    with caplog.at_level("INFO", logger="uvicorn.error.chat"), signed_client(main.create_app()) as client:
        path = dialog(client)
        failed = send(client, path, "Составь рацион на три дня")["assistant_message"]
        assert not failed["allowed"] and "проверяемыми порциями" in failed["content"]
        result = send(client, path, order)
        assert "нет сохранённого рациона" in result["assistant_message"]["content"]
        assert result.get("pending_action_id") is None
        assert client.get(path + "/actions").json() == []
    assert not calls
    assert team.nutritionist.llm.complete.call_count <= len(drafts) + 1
    assert expected_error in caplog.text


@pytest.mark.parametrize("query,model_reply,reason", [
    ("Покажи КБЖУ третьей позиции на 50 г", intent("nutrition", choice=2, grams=50), "ambiguous_reference"),
    ("Добавь две упаковки этого товара", intent("basket", portions=[{"choice": 2, "packages": 2}]),
     "ambiguous_reference"),
    ("Добавь две упаковки второго товара", intent("basket", portions=[{"product_id": "108493", "packages": 2}]),
     "unquoted_code"),
    ("Добавь 41 упаковку второго товара", intent("basket", portions=[{"choice": 2, "packages": 2}]),
     "ambiguous_reference"),
    ("Добавь две упаковки второго товара", intent("basket", portions=[{"choice": 2, "packages": "2"}]),
     "portions.packages:int_type"),
])
def test_invalid_contextual_references_remain_blocked(team, catalogue, caplog, query, model_reply, reason):
    calls, _ = catalogue
    team.intent_model.complete.side_effect = [intent("search", terms=["протеиновые батончики"]), model_reply]
    with caplog.at_level("INFO", logger="uvicorn.error.chat"), signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Найди батончики")
        result = send(client, path, query)
        assert not result["assistant_message"]["allowed"]
        assert client.get(path + "/actions").json() == []
    assert calls == [("search_products", {"query": "протеиновые батончики"})]
    assert "catalogue_intent_rejected" in caplog.text and reason in caplog.text


def test_manual_amounts_and_failed_attempt_do_not_edit_old_basket(team):
    market = {
        "яблоки": ("1", "Яблоко Гала", 1000, True),
        "куриное филе": ("2", "Куриное филе охлажденное", 1000, True),
        "творог": ("3", "Творог 5% 200 г", 200, False),
    }

    async def read(tool, args):
        if tool == "search_products":
            row = market.get(args["query"])
            return Products(products=[Product(product_id=row[0], name=row[1])] if row else [])
        row = next(item for item in market.values() if item[0] == args["product_id"])
        return BasketProduct(product=Product(product_id=row[0], name=row[1]),
                             package_grams=row[2], sold_by_weight=row[3])

    team.products.read = AsyncMock(side_effect=read)
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Корзина: 500 г яблок, 1,25 кг куриного филе и две упаковки творога")
        old, = client.get(path + "/actions").json()
        assert [row["grams"] for row in old["basket_items"]] == [500, 1250, 400]
        send(client, path, "Добавь ещё одну упаковку творога")
        send(client, path, "Теперь убери яблоки")
        actions = client.get(path + "/actions").json()
        assert [(row["product_id"], row["grams"]) for row in actions[-1]["basket_items"]] == [
            ("2", 1250), ("3", 600),
        ]
        send(client, path, "Корзина: 400 г единорога")
        result = send(client, path, "Теперь убери творог")
        assert "Какую корзину" in result["assistant_message"]["content"]
        assert client.get(path + "/actions").json() == actions


def test_cooked_and_dry_portions_aggregate_for_purchase():
    day = {"meals": [{"title": "Салат и крупа", "ingredients": [
        {"name": "огурцы", "grams": 100}, {"name": "помидоры", "grams": 130},
        {"name": "гречневая крупа", "grams": 150, "basis": "cooked", "purchase_grams": 50},
        {"name": "гречневая крупа", "grams": 70, "basis": "dry"},
    ]}]}
    plan = MealBasketDraft.model_validate({"answer": "Меню", "menu": [day]}).schedule(3, 1)
    assert [(row.name, row.grams) for row in plan.ingredients] == [
        ("огурцы", 300), ("помидоры", 390), ("гречневая крупа", 360),
    ]
    assert "неполные данные" in plan.nutrition_review({})
    reviewed = plan.nutrition_review({row.name: (100, 1, 2, 3) for row in plan.ingredients})
    assert "350 ккал" in reviewed and "неполные данные" not in reviewed


def test_meal_search_then_saved_meal_and_basket_only_replacement(team):
    goods = {
        "филе трески": ("10", "Филе трески замороженное", 350),
        "куриное филе": ("11", "Куриное филе охлажденное", 400),
        "яблоки": ("12", "Яблоко Гала", 1000),
        "овсяные хлопья": ("13", "Хлопья овсяные 400 г", 400),
    }

    async def read(tool, args):
        if tool == "search_products":
            row = goods[args["query"]]
            return Products(products=[Product(product_id=row[0], name=row[1])])
        row = next(item for item in goods.values() if item[0] == args["product_id"])
        return BasketProduct(product=Product(product_id=row[0], name=row[1]), package_grams=row[2])

    team.products.read = AsyncMock(side_effect=read)
    team.nutritionist.llm.complete.side_effect = [meal_reply(ingredients=[
        ("филе трески", 150), ("яблоки", 100), ("овсяные хлопья", 50),
    ])]
    with signed_client(main.create_app()) as client:
        path = dialog(client)
        send(client, path, "Составь рацион на три дня")
        found = send(client, path, "Найди продукты по сохранённому рациону")
        assert "Филе трески" in found["assistant_message"]["content"]
        send(client, path, "Собери корзину по этому рациону")
        replaced = send(client, path, "Убери рыбу из корзины и замени её другим подходящим продуктом")
        first, second = client.get(path + "/actions").json()
        assert replaced["pending_action_id"] == second["id"]
        assert first["status"] == "stale"
        assert second["basket_plan_version"] == first["basket_plan_version"]
        assert {(row["product_id"], row["grams"]) for row in second["basket_items"]} == {
            ("11", 450), ("12", 300), ("13", 150),
        }
        send(client, path, "Да, закажи")
        third = client.get(path + "/actions").json()[-1]
        assert any(row["product_id"] == "10" for row in third["basket_items"])
    assert team.nutritionist.llm.complete.call_count == 1


def test_large_list_keeps_all_quantities_and_rejects_bad_matches(team):
    targets = [
        "яблоки", "груши", "бананы", "апельсины", "киви", "огурцы", "помидоры", "морковь", "кабачки",
        "брокколи", "цветная капуста", "шпинат", "картофель", "рис", "гречневая крупа", "овсяные хлопья",
        "чечевица", "нут", "куриное филе", "филе трески", "творог", "кефир", "молоко", "яйца",
    ]
    good = {term: Product(product_id=str(index), name=term.title()) for index, term in enumerate(targets, 1)}
    calls = []

    async def read(tool, args):
        if tool == "search_products":
            term = args["query"]
            calls.append(term)
            return Products(products=[Product(product_id="900", name="Напиток со вкусом яблока"), good[term]])
        assert args["product_id"] != "900"
        item = next(row for row in good.values() if row.product_id == args["product_id"])
        return BasketProduct(product=item, package_grams=500, nutrition_per_100g=(100.0, 5.0, 1.0, 15.0))

    team.products.read = AsyncMock(side_effect=read)
    result = team.mcp.preview_basket( [Ingredient(name=term, grams=170) for term in targets])
    assert set(calls) == set(targets)
    assert len(result["nutrition_by_name"]) == len(targets)
    assert len(result["basket_preview"]) == 20
    assert all(row.grams == 170 for row in result["basket_preview"])
    assert all(f"{term} (170 г)" in result["answer"] for term in targets[20:])


def test_real_catalogue_alias_and_prepared_pulses():
    assert suitable_product("помидоры", "Томаты Пинк Парадайз 300 г")
    assert suitable_product("черника замороженная", "Черника быстрозамороженная")
    assert not suitable_product("чечевица", "Гарнир Микс киноа и чечевица 250 г")
    assert not suitable_product("чечевица", "Закуска Пряная чечевица (без доб сахара)")
    assert not suitable_product("нут", "Нут консервированный в томатном соусе")


def test_trainer_dialog_shops_without_invoking_a_consultation_agent(team, catalogue, monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("Catalogue commands must not call a specialist")

    monkeypatch.setattr(team.trainer, "plan", unexpected)
    monkeypatch.setattr(team.nutritionist, "plan", unexpected)
    team.intent_model.complete.side_effect = [
        intent("search", terms=["протеиновые батончики"]),
        intent("nutrition", choice=2, grams=50),
        intent("basket", portions=[{"choice": 2, "packages": 2}]),
    ]
    calls, _ = catalogue
    with signed_client(main.create_app()) as client:
        path = "/api/dialogs/" + client.post("/api/dialogs", json={"persona": "trainer"}).json()["id"]
        send(client, path, "Найди батончики")
        send(client, path, "Покажи КБЖУ второго товара на 50 граммов")
        preview = send(client, path, "Добавь две упаковки этого товара в корзину")
        action, = client.get(path + "/actions").json()
        assert preview["pending_action_id"] == action["id"]
        assert action["basket_items"][0]["product_id"] == "107000"
        assert ("calculate_nutrition", {"product_id": "107000", "grams": 50}) in calls
        assert not any(name == "create_basket" for name, _ in calls)
        assert decide(client, path, action).json()["status"] == "confirmed"


def test_compound_catalogue_and_training_in_one_response(team, catalogue):
    team.intent_model.complete.side_effect = [
        "Тренируйтесь дома по вторникам.", intent("search", terms=["творог"]),
    ]
    calls, _ = catalogue
    with signed_client(main.create_app()) as client:
        path = "/api/dialogs/" + client.post("/api/dialogs", json={"persona": "trainer"}).json()["id"]
        result = send(client, path, "Составь план тренировок дома и найди творог")
        assert "по вторникам" in result["assistant_message"]["content"]
        assert "Творог" in result["assistant_message"]["content"]
        assert "pending_action_id" not in result
        assert calls == [("search_products", {"query": "творог"})]
    assert team.intent_model.complete.call_count == 2
