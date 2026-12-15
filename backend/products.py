"""Typed boundary between Nutri Agent and the configured MCP catalogue."""
import asyncio
import logging
import re
from typing import Annotated, Literal
from uuid import UUID

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

from catalogue.models import BasketItemInput, BasketItems, BasketReceipt

from .chat import remaining_chat_time
from .schemas import ActionProposal

logger = logging.getLogger("uvicorn.error.products")
ProductID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]


class CataloguePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class SearchArgs(CataloguePayload):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ProductArgs(CataloguePayload):
    product_id: ProductID


class NutritionArgs(ProductArgs):
    grams: int = Field(ge=1, le=2000)


class OrderArgs(ProductArgs):
    action_id: UUID


class BasketArgs(CataloguePayload):
    items: BasketItems
    action_id: UUID
    simulate: Literal[True] = True


class Product(CataloguePayload):
    product_id: ProductID
    name: Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\w ()-]+$")]


class Products(CataloguePayload):
    products: list[Product] = Field(max_length=20)


class Nutrition(CataloguePayload):
    kcal: float = Field(ge=0, le=20000)
    protein_g: float = Field(ge=0, le=2000)
    fat_g: float = Field(ge=0, le=2000)
    carbs_g: float = Field(ge=0, le=2000)


class Receipt(CataloguePayload):
    simulated: Literal[True]
    order_id: ProductID

    @field_validator("simulated", mode="before")
    @classmethod
    def require_simulation(cls, value):
        if value is not True:
            raise ValueError("Ожидается учебная квитанция")
        return value


class ProductError(Exception):
    pass


READ_TOOLS = {
    "search_products": (SearchArgs, Products),
    "get_product": (ProductArgs, Product),
    "calculate_nutrition": (NutritionArgs, Nutrition),
}


class ProductClient:
    def __init__(self, url, timeout=14):
        self.url = url
        self.timeout = timeout

    async def _call(self, name, arguments, schema):
        if not self.url:
            raise ProductError("Каталог продуктов не подключён.")
        logger.info("MCP tool=%s", name)
        try:
            async with asyncio.timeout(min(self.timeout, remaining_chat_time())):
                async with streamable_http_client(self.url) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        if name not in {tool.name for tool in tools.tools}:
                            raise ValueError("tool unavailable")
                        result = await session.call_tool(name, arguments)
                        if result.isError:
                            raise ValueError("tool failed")
                        return schema.model_validate(result.structuredContent)
        except Exception as error:
            logger.warning("MCP failure tool=%s type=%s", name, type(error).__name__)
            raise ProductError("Каталог не ответил или вернул неподходящие данные.") from None

    async def read(self, name, arguments):
        if not isinstance(name, str) or name not in READ_TOOLS:
            raise ProductError("Инструмент каталога недоступен для чтения.")
        args_schema, result_schema = READ_TOOLS[name]
        try:
            args = args_schema.model_validate(arguments).model_dump()
        except ValidationError:
            raise ProductError("Недопустимые параметры запроса к каталогу.") from None
        result = await self._call(name, args, result_schema)
        if isinstance(result, Product) and result.product_id != args["product_id"]:
            raise ProductError("Каталог вернул другой продукт.")
        return result

    async def confirmed_order(self, action: ActionProposal):
        # Only the decision endpoint passes an action just claimed by its owner.
        if action.kind != "create_order" or action.status != "processing" or action.is_demo:
            raise ProductError("Учебный заказ не подтверждён.")
        try:
            args = OrderArgs(product_id=action.product_id, action_id=action.id)
        except ValidationError:
            raise ProductError("Недопустимые параметры учебного заказа.") from None
        return await self._call("create_order", {**args.model_dump(mode="json"), "simulate": True}, Receipt)

    async def confirmed_basket(self, action: ActionProposal):
        if action.kind != "create_basket" or action.status != "processing" or action.is_demo:
            raise ProductError("Корзина не подтверждена.")
        if not action.basket_items:
            raise ProductError("Корзина пуста.")
        try:
            args = BasketArgs(action_id=action.id, items=[
                BasketItemInput(product_id=item.product_id, grams=item.grams) for item in action.basket_items
            ])
        except ValidationError:
            raise ProductError("Недопустимые параметры корзины.") from None
        expected = {item.product_id: item.grams for item in args.items}
        if len(expected) != len(args.items):
            raise ProductError("В корзине повторяется товар.")
        receipt = await self._call("create_basket", args.model_dump(mode="json"), BasketReceipt)
        actual = {item.product_id: item.grams for item in receipt.items}
        if receipt.order_id != action.id.hex or actual != expected or len(receipt.items) != len(expected):
            raise ProductError("Каталог вернул другую корзину.")
        return receipt


def catalogue_query(query):
    match = re.fullmatch(r"(?:найди продукт|поиск продуктов)\s+(.{1,100})", query, re.I)
    if match:
        return "search_products", {"query": match[1]}
    match = re.fullmatch(r"продукт\s+([\w-]{1,48})", query, re.I)
    if match and re.fullmatch(r"[a-zA-Z0-9_-]+", match[1]):
        return "get_product", {"product_id": match[1]}
    match = re.fullmatch(r"кбжу\s+([a-z0-9_-]{1,48})\s+(\d{1,4})\s*г", query, re.I)
    if match and 1 <= int(match[2]) <= 2000:
        return "calculate_nutrition", {"product_id": match[1], "grams": int(match[2])}
