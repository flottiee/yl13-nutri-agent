"""MCP-сервер каталога ВкусВилл для контракта Nutri Agent.

Четыре инструмента совпадают с контрактом бэкенда, create_basket добавляет
корзину на основе рациона. Корзина реальная: возвращается ссылка ВкусВилл.
Заказ не оформляется, реальная покупка происходит у пользователя.
"""
import asyncio
import json
import logging
import os
from typing import Annotated, Literal
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import (
    BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints, ValidationError,
)

from .models import BasketItem, BasketReceipt, Nutrition, Product, ProductID, Products, Receipt
from .store import OrderStore
from .upstream import DEFAULT_URL, UpstreamError, VkusVillClient, quantity_for

logger = logging.getLogger("catalogue")

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Grams = Annotated[StrictInt, Field(ge=1, le=2000)]
Unavailable = "Каталог ВкусВилл недоступен или вернул неподходящие данные."

INSTRUCTIONS = (
    "Каталог продуктов ВкусВилл. Поиск и карточка справочные. create_order и create_basket "
    "принимают action_id подтверждённого пользователем действия и simulate=true. "
    "Реальный заказ не оформляется."
)


class BasketItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: ProductID
    grams: Grams


def build_server(client=None, store=None) -> FastMCP:
    upstream = client or VkusVillClient(
        url=os.getenv("VKUSVILL_MCP_URL") or DEFAULT_URL,
        timeout=float(os.getenv("VKUSVILL_TIMEOUT_SECONDS", "8")),
        cache_ttl=float(os.getenv("VKUSVILL_CACHE_TTL_SECONDS", "300")),
    )
    orders = store if store is not None else OrderStore(
        os.getenv("CATALOGUE_DB_PATH") or "catalogue.sqlite3"
    )
    server = FastMCP(
        "Каталог ВкусВилл",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
    )
    write_lock = asyncio.Lock()

    async def card(product_id):
        try:
            return await upstream.product(product_id)
        except UpstreamError as error:
            raise ToolError(error.args[0] if error.kind == "not_found" else Unavailable) from None

    async def reuse(action_id, fingerprint, model):
        """Прошлая квитанция по ключу действия. Изменение аргументов отклоняется."""
        stored = orders.get(action_id)
        if stored is None:
            return None
        if stored.fingerprint != fingerprint:
            raise ToolError("Ключ действия уже использован с другими аргументами.")
        return model.model_validate_json(stored.receipt)

    @server.tool(name="search_products")
    async def search_products(query: Query) -> Products:
        """Поиск продуктов ВкусВилл по текстовому запросу, до 10 позиций."""
        logger.info("catalogue tool=search_products")
        try:
            products = await upstream.search(query)
        except UpstreamError:
            raise ToolError(Unavailable) from None
        return Products(products=products[:20])

    @server.tool(name="get_product")
    async def get_product(product_id: ProductID) -> Product:
        """Карточка продукта по коду из поиска."""
        logger.info("catalogue tool=get_product")
        return (await card(product_id)).product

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
        async with write_lock:
            previous = await reuse(action_id, fingerprint, Receipt)
            if previous is not None:
                return previous
            await card(product_id)
            receipt = Receipt(simulated=True, order_id=action_id.hex)
            orders.save(action_id, fingerprint, receipt.model_dump_json())
            return receipt

    @server.tool(name="create_basket")
    async def create_basket(
        items: Annotated[list[BasketItemInput], Field(min_length=1, max_length=20)],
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
        async with write_lock:
            previous = await reuse(action_id, fingerprint, BasketReceipt)
            if previous is not None:
                return previous
            basket, cart = [], []
            for item in items:
                info = await card(item.product_id)
                quantity = quantity_for(item.grams, info.package_grams)
                basket.append(
                    BasketItem(
                        product_id=item.product_id, name=info.product.name,
                        grams=item.grams, quantity=quantity,
                    )
                )
                cart.append((int(item.product_id), quantity))
            try:
                link = await upstream.cart_link(cart)
            except UpstreamError:
                raise ToolError(Unavailable) from None
            receipt = BasketReceipt(
                simulated=True, order_id=action_id.hex, basket_url=link, items=basket
            )
            orders.save(action_id, fingerprint, receipt.model_dump_json())
            return receipt

    return server


def create_app():
    """ASGI-приложение со Streamable HTTP на пути /mcp."""
    return build_server().streamable_http_app()
