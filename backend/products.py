"""Typed boundary between Nutri Agent and the configured MCP catalogue."""
import asyncio
import logging
import re
from typing import Annotated, Literal

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

logger = logging.getLogger("uvicorn.error.products")
ProductID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Product(Result):
    product_id: ProductID
    name: Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\w ()-]+$")]


class Products(Result):
    products: list[Product] = Field(max_length=20)


class Nutrition(Result):
    kcal: float = Field(ge=0, le=20000)
    protein_g: float = Field(ge=0, le=2000)
    fat_g: float = Field(ge=0, le=2000)
    carbs_g: float = Field(ge=0, le=2000)


class Receipt(Result):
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


class ProductClient:
    def __init__(self, url, timeout=5):
        self.url = url
        self.timeout = timeout

    async def _call(self, name, arguments, schema):
        if not self.url:
            raise ProductError("Каталог продуктов не подключён.")
        logger.info("MCP tool=%s", name)
        try:
            async with asyncio.timeout(self.timeout):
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
        except Exception:
            logger.warning("MCP failure tool=%s", name)
            raise ProductError("Каталог не ответил или вернул неподходящие данные.") from None

    async def read(self, name, arguments):
        schemas = {"search_products": Products, "get_product": Product, "calculate_nutrition": Nutrition}
        return await self._call(name, arguments, schemas[name])

    async def confirmed_order(self, action):
        return await self._call("create_order", {
            "action_id": str(action.id), "product_id": action.product_id, "simulate": True,
        }, Receipt)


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
