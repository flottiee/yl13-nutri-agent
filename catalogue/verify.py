"""Полная проверка MCP-каталога ВкусВилл по контракту INTEGRATIONS.md.

Поднимает настоящий сервер по loopback TCP, ходит в официальный MCP-сервер
ВкусВилл и проверяет tools/list, все пять инструментов, строгие схемы,
ограничения контракта, пограничные случаи и устойчивость дедупликации.

Запуск из каталога yl13-nutri-agent:
    python -m catalogue.verify
Код возврата 1 при любом провале.
"""
import asyncio
import json
import logging
import math
import os
import re
import socket
import tempfile
import threading
import time
from uuid import uuid4

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from catalogue.server import create_app
from catalogue.upstream import DEFAULT_URL

PRODUCT_ID = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
NAME = re.compile(r"^[\w ()-]+$")
BASKET_URL = re.compile(r"https://vkusvill\.ru/mobile\?basket&share=[0-9]+")
HEX32 = re.compile(r"^[0-9a-f]{32}$")
TOOLS = {"search_products", "get_product", "get_basket_product", "calculate_nutrition", "create_order", "create_basket"}

RESULTS = []


def record(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if detail else ""))


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def serve(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server
        time.sleep(0.1)
    raise RuntimeError("Сервер каталога не запустился")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class Harness:
    """Одна MCP-сессия к запущенному каталогу с удобными вызовами."""

    def __init__(self, session):
        self.session = session

    async def call(self, name, arguments):
        """Возвращает (is_error, structuredContent, exception_repr)."""
        try:
            result = await self.session.call_tool(name, arguments)
            return bool(result.isError), result.structuredContent, None
        except Exception as error:  # невалидные аргументы могут приходить как исключение
            return True, None, repr(error)

    async def ok(self, name, arguments):
        is_error, structured, error = await self.call(name, arguments)
        assert not is_error and error is None, f"{name} должен пройти: {error or structured}"
        return structured

    async def rejected(self, name, arguments):
        is_error, _, error = await self.call(name, arguments)
        return is_error or error is not None


async def verify_tools_list(harness):
    tools = await harness.session.list_tools()
    names = {tool.name for tool in tools.tools}
    record("tools/list содержит все 6 инструментов", names == TOOLS, sorted(names))
    for tool in tools.tools:
        has_schemas = isinstance(tool.inputSchema, dict) and isinstance(tool.outputSchema, dict)
        record(f"схемы {tool.name}", has_schemas and bool(tool.inputSchema) and bool(tool.outputSchema))


async def verify_search(harness):
    structured = await harness.ok("search_products", {"query": "творог"})
    products = structured.get("products") if isinstance(structured, dict) else None
    record("search_products: structuredContent.products — список", isinstance(products, list))
    record("search_products: не более 20 продуктов", isinstance(products, list) and len(products) <= 20,
           f"получено {len(products) if isinstance(products, list) else '?'}")
    valid = all(
        isinstance(p, dict)
        and PRODUCT_ID.fullmatch(str(p.get("product_id", "")))
        and NAME.fullmatch(str(p.get("name", "")))
        and 1 <= len(str(p.get("name", ""))) <= 80
        for p in (products or [])
    )
    record("search_products: product_id и name по контракту", valid)
    record("search_products: есть хотя бы один продукт", bool(products))

    record("search_products: пустой query отклонён", await harness.rejected("search_products", {"query": ""}))
    record("search_products: query > 100 символов отклонён",
           await harness.rejected("search_products", {"query": "я" * 101}))
    return [str(p["product_id"]) for p in (products or [])]


async def verify_get_product(harness, product_id):
    structured = await harness.ok("get_product", {"product_id": product_id})
    record("get_product: возвращает запрошенный product_id",
           isinstance(structured, dict) and structured.get("product_id") == product_id)
    record("get_product: name по контракту",
           isinstance(structured, dict) and bool(NAME.fullmatch(str(structured.get("name", "")))))
    record("get_product: несуществующий код -> ошибка",
           await harness.rejected("get_product", {"product_id": "999999999"}))
    record("get_product: невалидный код отклонён",
           await harness.rejected("get_product", {"product_id": "bad id!"}))


async def find_with_nutrition(harness, product_ids):
    """Ищет продукт, для которого каталог отдаёт КБЖУ."""
    for candidate in product_ids:
        is_error, structured, error = await harness.call(
            "calculate_nutrition", {"product_id": candidate, "grams": 100}
        )
        if not is_error and error is None and isinstance(structured, dict):
            return candidate, structured
    return None, None


async def verify_nutrition(harness, product_id):
    nutrition_product, structured = await find_with_nutrition(harness, [product_id])
    if nutrition_product is None:
        record("calculate_nutrition: для продукта есть КБЖУ", False, "не найдено ни одного")
        return
    kcal, protein, fat, carbs = (
        structured.get("kcal"), structured.get("protein_g"),
        structured.get("fat_g"), structured.get("carbs_g"),
    )
    record("calculate_nutrition: КБЖУ — конечные числа", all(map(is_number, (kcal, protein, fat, carbs))))
    record("calculate_nutrition: диапазоны 0..20000 / 0..2000",
           is_number(kcal) and kcal <= 20000 and all(is_number(v) and v <= 2000 for v in (protein, fat, carbs)),
           f"kcal={kcal}")
    record("calculate_nutrition: grams=0 отклонён",
           await harness.rejected("calculate_nutrition", {"product_id": nutrition_product, "grams": 0}))
    record("calculate_nutrition: grams=2001 отклонён",
           await harness.rejected("calculate_nutrition", {"product_id": nutrition_product, "grams": 2001}))


async def verify_order(harness, product_id):
    action = uuid4()
    structured = await harness.ok(
        "create_order", {"product_id": product_id, "action_id": str(action), "simulate": True}
    )
    record("create_order: simulated=true и order_id=hex(action_id)",
           isinstance(structured, dict) and structured.get("simulated") is True
           and HEX32.fullmatch(str(structured.get("order_id", "")))
           and structured.get("order_id") == action.hex,
           str(structured))

    record("create_order: дедупликация по action_id",
           (await harness.ok("create_order", {"product_id": product_id, "action_id": str(action), "simulate": True}))
           == structured)
    record("create_order: simulate=false отклонён",
           await harness.rejected("create_order", {"product_id": product_id, "action_id": str(uuid4()), "simulate": False}))
    record("create_order: simulate='true' (строка) отклонён",
           await harness.rejected("create_order", {"product_id": product_id, "action_id": str(uuid4()), "simulate": "true"}))
    record("create_order: невалидный action_id отклонён",
           await harness.rejected("create_order", {"product_id": product_id, "action_id": "not-a-uuid", "simulate": True}))

    other = uuid4()
    await harness.ok("create_order", {"product_id": product_id, "action_id": str(other), "simulate": True})
    record("create_order: смена аргументов при том же action_id отклонена",
           await harness.rejected("create_order", {"product_id": "1", "action_id": str(other), "simulate": True}))
    return action, structured


async def verify_basket(harness, product_id, second_id):
    action = uuid4()
    items = [{"product_id": product_id, "grams": 250}, {"product_id": second_id, "grams": 400}]
    structured = await harness.ok("create_basket", {"items": items, "action_id": str(action), "simulate": True})
    record("create_basket: simulated=true, order_id=hex(action_id)",
           isinstance(structured, dict) and structured.get("simulated") is True
           and structured.get("order_id") == action.hex)
    record("create_basket: basket_url по шаблону vkusvill.ru",
           isinstance(structured, dict) and bool(BASKET_URL.fullmatch(str(structured.get("basket_url", "")))))
    basket_items = structured.get("items") if isinstance(structured, dict) else None
    record("create_basket: две позиции, сохранены коды и граммовки",
           isinstance(basket_items, list) and len(basket_items) == 2 and all(
               isinstance(i, dict) and PRODUCT_ID.fullmatch(str(i.get("product_id", "")))
               and NAME.fullmatch(str(i.get("name", "")))
               and is_number(i.get("grams")) and 1 <= i["grams"] <= 2000
               and is_number(i.get("quantity")) and 0.01 <= i["quantity"] <= 40
               for i in basket_items)
           and [(i["product_id"], i["grams"]) for i in basket_items]
           == [(i["product_id"], i["grams"]) for i in items])
    record("create_basket: дедупликация по action_id",
           (await harness.ok("create_basket", {"items": items, "action_id": str(action), "simulate": True})) == structured)
    record("create_basket: дубликат продукта отклонён",
           await harness.rejected("create_basket", {
               "items": [{"product_id": product_id, "grams": 100}, {"product_id": product_id, "grams": 200}],
               "action_id": str(uuid4()), "simulate": True}))
    record("create_basket: simulate=false отклонён",
           await harness.rejected("create_basket", {"items": items, "action_id": str(uuid4()), "simulate": False}))
    return {"items": items, "action_id": str(action), "simulate": True}, structured


async def verify_persistence(db_path, product_id, action, basket_request, basket):
    """Перезапуск с недостижимым ВкусВилл: квитанция обязана вернуться из хранилища.

    action_id уже записан живым сервером, поэтому успешный ответ доказывает,
    что дедупликация срабатывает до обращения к каталогу.
    """
    port = free_port()
    os.environ["CATALOGUE_DB_PATH"] = db_path
    os.environ["VKUSVILL_MCP_URL"] = "http://127.0.0.1:9/mcp"  # порт discard, соединение отклоняется
    os.environ["VKUSVILL_TIMEOUT_SECONDS"] = "1"
    server = serve(create_app(), port)
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        async with streamable_http_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                harness = Harness(session)
                first = await harness.ok("create_order", {"product_id": product_id, "action_id": str(action), "simulate": True})
                record("после перезапуска: повторный action_id отдаёт квитанцию без апстрима",
                       isinstance(first, dict) and first.get("simulated") is True and first.get("order_id") == action.hex,
                       str(first))
                record("после перезапуска: смена аргументов отклонена",
                       await harness.rejected("create_order", {"product_id": "1", "action_id": str(action), "simulate": True}))
                record("после перезапуска корзина восстанавливается без апстрима",
                       await harness.ok("create_basket", basket_request) == basket)
                record("при недоступности ВкусВилла чтение возвращает ошибку",
                       await harness.rejected("search_products", {"query": "яблоко"}))
    finally:
        server.should_exit = True


async def run():
    db_path = os.path.join(tempfile.mkdtemp(prefix="catalogue-verify-"), "catalogue.sqlite3")
    os.environ["CATALOGUE_DB_PATH"] = db_path
    os.environ["VKUSVILL_MCP_URL"] = DEFAULT_URL
    os.environ["VKUSVILL_TIMEOUT_SECONDS"] = "10"
    port = free_port()
    server = serve(create_app(), port)
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        async with streamable_http_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                harness = Harness(session)
                await verify_tools_list(harness)
                product_ids = await verify_search(harness)
                assert product_ids, "ВкусВилл не вернул творог"
                product_id = product_ids[0]
                oats = await harness.ok("search_products", {"query": "овсяные хлопья"})
                assert oats.get("products"), "ВкусВилл не вернул овсяные хлопья"
                second_id = oats["products"][0]["product_id"]
                assert second_id != product_id
                await verify_get_product(harness, product_id)
                await verify_nutrition(harness, product_id)
                order_action, _ = await verify_order(harness, product_id)
                basket_request, basket = await verify_basket(harness, product_id, second_id)
    finally:
        server.should_exit = True
    await verify_persistence(db_path, product_id, order_action, basket_request, basket)


def main():
    logging.disable(logging.INFO)
    asyncio.run(run())
    failed = [name for name, ok, _ in RESULTS if not ok]
    print("\n" + "=" * 60)
    print(f"Всего проверок: {len(RESULTS)}  Провалено: {len(failed)}")
    for name in failed:
        print(f"  FAIL: {name}")
    if failed:
        raise SystemExit(1)
    print("Полная проверка MCP-каталога ВкусВилл: все проверки пройдены.")


if __name__ == "__main__":
    main()
