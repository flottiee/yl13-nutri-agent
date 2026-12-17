"""Проверка инструментов каталога: контракт, нормализация и подтверждение."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from catalogue import upstream
from catalogue.models import Product
from catalogue.server import build_server
from catalogue.store import OrderStore
from catalogue.upstream import (
    ProductInfo, UpstreamError, clean_name, package_grams,
    parse_nutrition, quantity_for,
)

PRODUCT = Product(product_id="1248", name="Геркулес Овсяные хлопья 400 г")
NUTRITION = (361.4, 11.9, 5.8, 65.4)


class FakeUpstream:
    """Заглушка официального MCP-сервера ВкусВилл."""

    def __init__(self):
        self.searches, self.details, self.carts = [], [], []

    async def search(self, query):
        self.searches.append(query)
        return [PRODUCT]

    async def product(self, product_id):
        self.details.append(product_id)
        if product_id != PRODUCT.product_id:
            raise UpstreamError("Товар не найден.", kind="not_found")
        return ProductInfo(
            product=PRODUCT, package_grams=400.0, nutrition_per_100g=NUTRITION
        )

    async def cart_link(self, items):
        self.carts.append(list(items))
        return "https://vkusvill.ru/mobile?basket&share=217803"


def run_tools(calls, client=None, store=None):
    """Вызывает инструменты через Streamable HTTP в одной сессии SDK."""
    async def scenario():
        app = build_server(client or FakeUpstream(), store or OrderStore()).streamable_http_app()
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
                async with streamable_http_client(
                    "http://127.0.0.1:8123/mcp", http_client=http
                ) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        listed = await session.list_tools()
                        results = [listed]
                        for name, arguments in calls:
                            results.append(await session.call_tool(name, arguments))
                        return results
    return asyncio.run(scenario())


def test_contract_tools_declare_schemas():
    listed, *_ = run_tools([])
    tools = {tool.name: tool for tool in listed.tools}
    assert {"search_products", "get_product", "calculate_nutrition", "create_order"} <= tools.keys()
    assert "create_basket" in tools
    for tool in tools.values():
        assert tool.inputSchema and tool.outputSchema
    assert tools["search_products"].inputSchema["properties"]["query"]["maxLength"] == 100
    assert "simulate" in tools["create_order"].inputSchema["required"]
    assert tools["create_order"].inputSchema["properties"]["simulate"]["type"] == "boolean"


def test_search_get_product_and_nutrition():
    upstream_client = FakeUpstream()
    _, search, product, nutrition = run_tools([
        ("search_products", {"query": "  овсянка "}),
        ("get_product", {"product_id": "1248"}),
        ("calculate_nutrition", {"product_id": "1248", "grams": 250}),
    ], client=upstream_client)

    assert search.structuredContent == {"products": [{"product_id": "1248", "name": PRODUCT.name}]}
    assert product.structuredContent == {"product_id": "1248", "name": PRODUCT.name}
    assert nutrition.structuredContent == {
        "kcal": 903.5, "protein_g": 29.8, "fat_g": 14.5, "carbs_g": 163.5,
    }
    assert upstream_client.searches == ["овсянка"]


def test_missing_product_returns_tool_error():
    _, product, nutrition = run_tools([
        ("get_product", {"product_id": "36296"}),
        ("calculate_nutrition", {"product_id": "36296", "grams": 100}),
    ])
    assert product.isError
    assert "не найден" in product.content[0].text
    assert nutrition.isError


def test_order_requires_confirmation_and_reuses_key():
    client, action = FakeUpstream(), uuid4()
    _, refused, receipt, again, conflict = run_tools([
        ("create_order", {"product_id": "1248", "action_id": str(action), "simulate": False}),
        ("create_order", {"product_id": "1248", "action_id": str(action), "simulate": True}),
        ("create_order", {"product_id": "1248", "action_id": str(action), "simulate": True}),
        ("create_order", {"product_id": "36296", "action_id": str(action), "simulate": True}),
    ], client=client)

    assert refused.isError and "simulate" in refused.content[0].text
    assert receipt.structuredContent == {"simulated": True, "order_id": action.hex}
    assert again.structuredContent == receipt.structuredContent
    assert conflict.isError and "ключ" in conflict.content[0].text.lower()
    # Отказ и повтор по ключу не обращаются к каталогу ВкусВилл.
    assert client.details == ["1248"]


def test_basket_is_built_from_ration_once(tmp_path):
    client, action = FakeUpstream(), uuid4()
    store = OrderStore(tmp_path / "orders.sqlite3")
    _, basket, conflict, empty, missing = run_tools([
        ("create_basket", {
            "action_id": str(action), "simulate": True,
            "items": [{"product_id": "1248", "grams": 100}],
        }),
        ("create_basket", {
            "action_id": str(action), "simulate": True,
            "items": [{"product_id": "1248", "grams": 200}],
        }),
        ("create_basket", {"action_id": str(uuid4()), "simulate": True, "items": []}),
        ("create_basket", {
            "action_id": str(uuid4()), "simulate": True,
            "items": [{"product_id": "36296", "grams": 100}],
        }),
    ], client=client, store=store)

    assert basket.structuredContent == {
        "simulated": True, "order_id": action.hex,
        "basket_url": "https://vkusvill.ru/mobile?basket&share=217803",
        "items": [{"product_id": "1248", "name": PRODUCT.name, "grams": 100, "quantity": 0.25}],
    }
    assert conflict.isError and "ключ" in conflict.content[0].text.lower()
    assert empty.isError and missing.isError and "не найден" in missing.content[0].text
    assert client.carts == [[(1248, 0.25)]]


def test_receipts_survive_restart(tmp_path):
    database, action = tmp_path / "orders.sqlite3", uuid4()
    first = FakeUpstream()
    _, receipt = run_tools([
        ("create_order", {"product_id": "1248", "action_id": str(action), "simulate": True}),
    ], client=first, store=OrderStore(database))

    second = FakeUpstream()
    _, repeated = run_tools([
        ("create_order", {"product_id": "1248", "action_id": str(action), "simulate": True}),
    ], client=second, store=OrderStore(database))

    assert repeated.structuredContent == receipt.structuredContent
    assert second.details == []


def test_ambiguous_cart_result_is_not_replayed_after_restart(tmp_path):
    class FailedCart(FakeUpstream):
        async def cart_link(self, items):
            self.carts.append(list(items))
            raise UpstreamError()

    database = tmp_path / "basket.sqlite3"
    first, second = FailedCart(), FakeUpstream()
    request = ("create_basket", {
        "action_id": str(uuid4()), "simulate": True,
        "items": [{"product_id": "1248", "grams": 400}],
    })
    store = OrderStore(database)
    _, failed = run_tools([request], client=first, store=store)
    store.close()
    with_again = OrderStore(database)
    _, repeated = run_tools([request], client=second, store=with_again)
    with_again.close()
    assert failed.isError and repeated.isError
    assert first.carts == [[(1248, 1.0)]]
    assert second.carts == [] and second.details == []


def test_sqlite_claim_is_shared_across_connections(tmp_path):
    database = tmp_path / "actions.sqlite3"
    first, second = OrderStore(database), OrderStore(database)
    action = uuid4()
    assert first.claim(action, "basket")
    assert not second.claim(action, "different")
    first.finish(action, "receipt")
    assert second.get(action).fingerprint == "basket"
    assert second.get(action).receipt == "receipt"
    first.close()
    second.close()


@pytest.mark.parametrize("raw,expected", [
    ('Геркулес "Овсяные хлопья", 400&nbsp;г', "Геркулес Овсяные хлопья 400 г"),
    ("Молоко 2,5% в бутылке, 900 мл", "Молоко 2,5% в бутылке 900 мл"),
    ("   ", "Товар 7"),
    ("Ёлка " + "о" * 90, "Ёлка " + "о" * 75),
])
def test_clean_name_matches_contract(raw, expected):
    name = clean_name(raw, 7)
    assert name == expected
    assert Product(product_id="7", name=name).name == name


def test_parse_nutrition_handles_upstream_variants():
    assert parse_nutrition([{"name": "Пищевая и энергетическая ценность в100 г",
                             "value": 'АО "ЯРОСЛАВСКИЙ БРОЙЛЕР": белки20 г, жиры4 г, ;116 ккал<br>'
                                      'ООО "МЕГА ЮРМА": белки22.8 г, жиры3.3 г, ;120.9 ккал'}]) == (
        116.0, 20.0, 4.0, 0.0)
    assert parse_nutrition([{"name": "Пищевая и энергетическая ценность в100 г",
                             "value": "белки1,5 г, жиры0,5 г, углеводы21 г;94.5 ккал"}]) == (
        94.5, 1.5, 0.5, 21.0)
    assert parse_nutrition([{"name": "Состав", "value": "белки20 г, жиры4 г;116 ккал"}]) is None
    assert parse_nutrition(None) is None


def test_package_grams_and_quantity_limits():
    assert package_grams({"weight": {"value": 0.4, "unit": "кг"}}) == 400.0
    assert package_grams({"weight": {"value": 900, "unit": "мл"}}) is None
    assert package_grams({"weight": None}) is None
    assert quantity_for(100, 400.0) == 0.25
    assert quantity_for(1, 1000.0) == 0.01
    assert quantity_for(2000, 50.0) == 40.0


def test_environment_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_DB_PATH", str(tmp_path / "env.sqlite3"))
    monkeypatch.setenv("VKUSVILL_MCP_URL", "https://example.invalid/mcp")
    monkeypatch.setenv("VKUSVILL_TIMEOUT_SECONDS", "3")
    server = build_server()
    assert server.name == "Каталог ВкусВилл"
    assert os.path.exists(tmp_path / "env.sqlite3")


def test_basket_card_mass_and_integer_quantity_reach_vkusvill_once():
    class VkusVill(upstream.VkusVillClient):
        def __init__(self):
            super().__init__()
            self.carts = []

        async def _call(self, name, arguments):
            if name == "vkusvill_product_details":
                return {"id": 108493, "name": "Батончик Малина", "weight": {"value": 0.04, "unit": "кг"}}
            assert name == "vkusvill_cart_link_create"
            self.carts.append(arguments)
            return {"link": "https://vkusvill.ru/mobile?basket&share=217803"}

    client = VkusVill()
    create = ("create_basket", {
        "items": [{"product_id": "108493", "grams": 80}], "action_id": str(uuid4()), "simulate": True,
    })
    _, card, basket, again = run_tools([
        ("get_basket_product", {"product_id": "108493"}), create, create,
    ], client=client)
    assert card.structuredContent["package_grams"] == 40
    assert basket.structuredContent["items"][0]["quantity"] == 2
    assert basket.structuredContent == again.structuredContent
    assert client.carts == [{"products": [{"id": 108493, "q": 2}]}]


def test_absent_card_mass_cannot_create_upstream_cart():
    class MissingMass(FakeUpstream):
        async def product(self, product_id):
            return ProductInfo(product=PRODUCT, package_grams=None, nutrition_per_100g=None)

    client = MissingMass()
    _, card, failed = run_tools([
        ("get_basket_product", {"product_id": "1248"}),
        ("create_basket", {
            "items": [{"product_id": "1248", "grams": 80}], "action_id": str(uuid4()), "simulate": True,
        }),
    ], client=client)
    assert card.structuredContent["package_grams"] is None
    assert failed.isError and "масса упаковки" in failed.content[0].text
    assert not client.carts


def test_bulk_card_without_package_uses_kilograms_and_exact_grams():
    class BulkUpstream(upstream.VkusVillClient):
        carts = []

        async def _call(self, name, arguments):
            if name == "vkusvill_product_details":
                return {"id": 29450, "name": "Яблоко садовое", "unit": "кг", "weight": None}
            assert name == "vkusvill_cart_link_create"
            self.carts.append(arguments)
            return {"link": "https://vkusvill.ru/mobile?basket&share=217804"}

    client = BulkUpstream()
    def basket(grams):
        return "create_basket", {
            "items": [{"product_id": "29450", "grams": grams}],
            "action_id": str(uuid4()), "simulate": True,
        }

    command = basket(505)
    _, card, small, created, repeated = run_tools([
        ("get_basket_product", {"product_id": "29450"}), basket(9), command, command,
    ], client=client)
    assert card.structuredContent["sold_by_weight"] is True
    assert card.structuredContent["package_grams"] == 1000
    assert small.isError
    assert created.structuredContent == repeated.structuredContent
    assert client.carts == [{"products": [{"id": 29450, "q": 0.505}]}]
    assert package_grams({"unit": "шт", "weight": None}) is None
