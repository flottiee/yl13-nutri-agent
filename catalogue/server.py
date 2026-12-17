"""MCP-сервер каталога ВкусВилл для контракта Nutri Agent.

Четыре инструмента совпадают с контрактом бэкенда, create_basket добавляет
корзину на основе рациона. Корзина реальная: возвращается ссылка ВкусВилл.
Заказ не оформляется, реальная покупка происходит у пользователя.
"""
import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import (
    StrictBool, StringConstraints, ValidationError,
)

from .models import BasketItem, BasketItems, BasketReceipt, BasketProduct, Grams, Nutrition, Product, ProductID, Products, Receipt
from .store import OrderStore
from .upstream import DEFAULT_URL, UpstreamError, VkusVillClient, quantity_for

logger = logging.getLogger("catalogue")

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Unavailable = "Каталог ВкусВилл недоступен или вернул неподходящие данные."

INSTRUCTIONS = (
    "Каталог продуктов ВкусВилл. Поиск и карточка справочные. create_order и create_basket "
    "принимают action_id подтверждённого пользователем действия и simulate=true. "
    "Реальный заказ не оформляется."
)


def configured_client():
    return VkusVillClient(
        url=os.getenv("VKUSVILL_MCP_URL") or DEFAULT_URL,
        timeout=float(os.getenv("VKUSVILL_TIMEOUT_SECONDS", "12")),
        cache_ttl=float(os.getenv("VKUSVILL_CACHE_TTL_SECONDS", "300")),
    )


def configured_store():
    return OrderStore(os.getenv("CATALOGUE_DB_PATH") or "catalogue.sqlite3")


def build_server(client=None, store=None) -> FastMCP:
    upstream = client if client is not None else configured_client()
    orders = store if store is not None else configured_store()
    server = FastMCP(
        "Каталог ВкусВилл",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=["catalogue:8123", "127.0.0.1:*", "localhost:*", "[::1]:*"],
            allowed_origins=[],
        ),
    )
    upstream_slots = asyncio.Semaphore(4)
    basket_timeout = float(os.getenv("CATALOGUE_BASKET_TIMEOUT_SECONDS", "35"))

    async def card(product_id):
        try:
            async with upstream_slots:
                return await upstream.product(product_id)
        except UpstreamError as error:
            raise ToolError("Товар не найден." if error.kind == "not_found" else Unavailable) from None

    def reuse(action_id, fingerprint, model):
        """Прошлая квитанция по ключу действия. Изменение аргументов отклоняется."""
        stored = orders.get(action_id)
        if stored is None:
            return None
        if stored.fingerprint != fingerprint:
            raise ToolError("Ключ действия уже использован с другими аргументами.")
        if not stored.receipt:
            raise ToolError("Результат действия пока неизвестен. Повторный вызов не отправлен.")
        return model.model_validate_json(stored.receipt)

    @server.tool(name="search_products")
    async def search_products(query: Query) -> Products:
        """Поиск продуктов ВкусВилл по текстовому запросу, до 10 позиций."""
        logger.info("catalogue tool=search_products")
        try:
            async with upstream_slots:
                products = await upstream.search(query)
        except UpstreamError:
            raise ToolError(Unavailable) from None
        return Products(products=products[:20])

    @server.tool(name="get_product")
    async def get_product(product_id: ProductID) -> Product:
        """Карточка продукта по коду из поиска."""
        logger.info("catalogue tool=get_product")
        return (await card(product_id)).product

    @server.tool(name="get_basket_product")
    async def get_basket_product(product_id: ProductID) -> BasketProduct:
        """Карточка и масса одной торговой единицы для предпросмотра корзины."""
        try:
            async with upstream_slots:
                info = await upstream.product(product_id)
        except UpstreamError as error:
            if error.kind == "not_found":
                return BasketProduct(product=None, package_grams=None)
            raise ToolError(Unavailable) from None
        return BasketProduct(product=info.product, package_grams=info.package_grams,
                             sold_by_weight=info.sold_by_weight, nutrition_per_100g=info.nutrition_per_100g)

    @server.tool(name="calculate_nutrition")
    async def calculate_nutrition(product_id: ProductID, grams: Grams) -> Nutrition:
        """КБЖУ указанной массы продукта в граммах."""
        logger.info("catalogue tool=calculate_nutrition")
        info = await card(product_id)
        if info.nutrition_per_100g is None:
            raise ToolError("Для продукта нет данных о пищевой ценности.")
        energy, protein, fat, carbs = info.nutrition_per_100g
        scale = grams / 100
        try:
            return Nutrition(
                kcal=round(energy * scale, 1),
                protein_g=round(protein * scale, 1),
                fat_g=round(fat * scale, 1),
                carbs_g=round(carbs * scale, 1),
            )
        except ValidationError:
            raise ToolError("Пищевая ценность вне допустимых пределов.") from None

    @server.tool(name="create_order")
    async def create_order(
        product_id: ProductID, action_id: UUID, simulate: StrictBool
    ) -> Receipt:
        """Учебная квитанция за одну единицу продукта."""
        logger.info("catalogue tool=create_order")
        if simulate is not True:
            raise ToolError("Допустима только учебная квитанция simulate=true.")
        fingerprint = json.dumps({"product_id": product_id}, sort_keys=True)
        previous = reuse(action_id, fingerprint, Receipt)
        if previous is not None:
            return previous
        await card(product_id)
        if not orders.claim(action_id, fingerprint):
            return reuse(action_id, fingerprint, Receipt)
        receipt = Receipt(simulated=True, order_id=action_id.hex)
        orders.finish(action_id, receipt.model_dump_json())
        return receipt

    @server.tool(name="create_basket")
    async def create_basket(
        items: BasketItems,
        action_id: UUID,
        simulate: StrictBool,
    ) -> BasketReceipt:
        """Корзина ВкусВилл на основе рациона и ссылка на неё; заказ не оформляется."""
        logger.info("catalogue tool=create_basket")
        if simulate is not True:
            raise ToolError("Допустима только корзина с simulate=true.")
        if len({item.product_id for item in items}) != len(items):
            raise ToolError("Продукт указан в корзине дважды.")
        fingerprint = json.dumps(
            {"items": [[item.product_id, item.grams] for item in items]}, sort_keys=True
        )
        previous = reuse(action_id, fingerprint, BasketReceipt)
        if previous is not None:
            return previous

        async def basket_card(item):
            try:
                return await card(item.product_id)
            except ToolError as error:
                return error

        try:
            async with asyncio.timeout(basket_timeout):
                async with asyncio.TaskGroup() as group:
                    cards = [group.create_task(basket_card(item)) for item in items]
                basket, cart = [], []
                for item, task in zip(items, cards, strict=True):
                    info = task.result()
                    if isinstance(info, ToolError):
                        raise info
                    if info.package_grams is None:
                        raise ToolError("В карточке товара отсутствует масса упаковки.")
                    if item.grams / info.package_grams > 40:
                        raise ToolError("Запрошенная масса превышает лимит количества ВкусВилла.")
                    if info.sold_by_weight:
                        quantity = item.grams / 1000
                        if quantity < 0.01:
                            raise ToolError("Для весового товара укажите не менее 10 г.")
                    else:
                        quantity = quantity_for(item.grams, info.package_grams)
                    basket.append(BasketItem(
                        product_id=item.product_id, name=info.product.name,
                        grams=item.grams, quantity=quantity,
                    ))
                    cart.append((int(item.product_id), quantity))
                async with upstream_slots:
                    if not orders.claim(action_id, fingerprint):
                        return reuse(action_id, fingerprint, BasketReceipt)
                    link = await upstream.cart_link(cart)
                receipt = BasketReceipt(
                    simulated=True, order_id=action_id.hex, basket_url=link, items=basket
                )
                orders.finish(action_id, receipt.model_dump_json())
                return receipt
        except (UpstreamError, TimeoutError, ValidationError) as error:
            logger.warning("catalogue basket failure type=%s", type(error).__name__)
            raise ToolError(Unavailable) from None

    return server


def create_app():
    """ASGI-приложение со Streamable HTTP на пути /mcp."""
    upstream, orders = configured_client(), configured_store()
    app = build_server(upstream, orders).streamable_http_app()
    mcp_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        limits = httpx.Limits(max_connections=4, max_keepalive_connections=4)
        try:
            async with httpx.AsyncClient(timeout=None, follow_redirects=False, limits=limits) as http:
                upstream.http_client = http
                async with mcp_lifespan(app):
                    yield
        finally:
            orders.close()

    app.router.lifespan_context = lifespan
    return app
