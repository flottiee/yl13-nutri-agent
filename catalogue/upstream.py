"""Клиент официального MCP-сервера ВкусВилл и нормализация его данных."""
import asyncio
import html
import json
import logging
import math
import re
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass
from decimal import Decimal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import TypeAdapter, ValidationError

from .models import BasketURL, Product

DEFAULT_URL = "https://mcp.vkusvill.ru/mcp"
NUMBER = r"\d+(?:[.,]\d+)?"
NAME_ALLOWED = re.compile(r"[^\w ().,%-]+")
CART_URL = TypeAdapter(BasketURL)
CACHE_LIMIT = 512
logger = logging.getLogger("catalogue.upstream")


class UpstreamError(Exception):
    def __init__(self, message="Каталог ВкусВилл недоступен.", kind="unavailable"):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class ProductInfo:
    product: Product
    package_grams: float | None
    nutrition_per_100g: tuple[float, float, float, float] | None
    sold_by_weight: bool = False


def clean_name(raw, product_id) -> str:
    """Сохраняет десятичные дроби и проценты жирности в названии."""
    text = html.unescape(str(raw or "")).replace("\xa0", " ")
    text = NAME_ALLOWED.sub(" ", text)
    text = re.sub(r"(?<!\d)[,.]|[,.](?!\d)", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    if len(text) > 80:
        text = text[:80].rstrip(" -(")
    return text or f"Товар {product_id}"


def parse_nutrition(properties):
    """КБЖУ на 100 г из первой доступной записи о пищевой ценности."""
    for prop in properties or ():
        if not isinstance(prop, dict) or "ценност" not in str(prop.get("name") or "").lower():
            continue
        value = str(prop.get("value") or "")
        for block in re.split(r"<br\s*/?>|\r?\n", value, flags=re.I):
            kcal = re.search(rf"({NUMBER})\s*ккал", block, re.I)
            protein = re.search(rf"белк[^\d]{{0,8}}({NUMBER})\s*г", block, re.I)
            fat = re.search(rf"жир[^\d]{{0,8}}({NUMBER})\s*г", block, re.I)
            carbs = re.search(rf"углевод[^\d]{{0,8}}({NUMBER})\s*г", block, re.I)
            if not (kcal and protein and fat):
                continue
            numbers = [float(match[1].replace(",", ".")) for match in (kcal, protein, fat)]
            numbers.append(float(carbs[1].replace(",", ".")) if carbs else 0.0)
            if all(math.isfinite(number) and number >= 0 for number in numbers):
                return tuple(numbers)
    return None


def package_grams(details):
    """Масса торговой единицы из карточки ВкусВилла, в граммах."""
    if sold_by_weight(details):
        return 1000.0
    weight = details.get("weight") if isinstance(details, dict) else None
    if not isinstance(weight, dict):
        return None
    value = weight.get("value")
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return None
    factor = {"кг": 1000, "г": 1}.get(str(weight.get("unit") or "").lower())
    return float(Decimal(str(value)) * factor) if factor is not None else None


def sold_by_weight(details):
    # The card's unit is the selling unit. A kilogram is a conversion
    # factor for q, independent of whether the card specifies a package.
    return isinstance(details, dict) and str(details.get("unit") or "").strip().casefold() == "кг"


def quantity_for(grams, package_grams):
    """Количество упаковок для заданной массы рациона."""
    return min(40.0, max(0.01, round(float(grams) / package_grams, 2)))


class VkusVillClient:
    def __init__(self, url=DEFAULT_URL, timeout=12.0, cache_ttl=300.0):
        self.url = url
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self.http_client = None
        self._cache = {}

    async def search(self, query) -> list[Product]:
        key = ("search", query)
        cached = self._cached(key)
        if cached is not None:
            return cached
        data = await self._call(
            "vkusvill_products_search",
            {"q": query, "page": 1, "limit": 10, "mode": "short", "vvonly": 0},
        )
        items = data.get("items")
        if not isinstance(items, list):
            raise UpstreamError("Каталог вернул некорректный список товаров.", kind="invalid")
        products = [
            product
            for product in (self._product(item) for item in items[:10])
            if product is not None
        ]
        return self._remember(key, products)

    async def product(self, product_id) -> ProductInfo:
        key = ("product", product_id)
        cached = self._cached(key)
        if cached is not None:
            return cached
        if not re.fullmatch(r"[1-9][0-9]{0,47}", product_id):
            raise UpstreamError("Товар не найден.", kind="not_found")
        data = await self._call("vkusvill_product_details", {"id": int(product_id)})
        product = self._product(data)
        if product is None or product.product_id != product_id:
            raise UpstreamError("Каталог вернул некорректную карточку.", kind="invalid")
        properties = data.get("properties")
        return self._remember(
            key,
            ProductInfo(
                product=product,
                package_grams=package_grams(data),
                nutrition_per_100g=parse_nutrition(properties if isinstance(properties, list) else None),
                sold_by_weight=sold_by_weight(data),
            ),
        )

    async def cart_link(self, items) -> str:
        data = await self._call(
            "vkusvill_cart_link_create",
            {"products": [{"id": product_id, "q": quantity} for product_id, quantity in items]},
        )
        try:
            return CART_URL.validate_python(data.get("link"), strict=True)
        except ValidationError:
            raise UpstreamError("Каталог вернул некорректную ссылку на корзину.", kind="invalid") from None

    @staticmethod
    def _product(item):
        if not isinstance(item, dict):
            return None
        identifier = item.get("id")
        if isinstance(identifier, bool) or not isinstance(identifier, int) or identifier <= 0:
            return None
        product_id = str(identifier)
        name = item.get("name")
        if len(product_id) > 48 or not isinstance(name, str) or not any(c.isalnum() for c in name):
            return None
        return Product(product_id=product_id, name=clean_name(name, product_id))

    async def _call(self, name, arguments) -> dict:
        try:
            async with asyncio.timeout(self.timeout), AsyncExitStack() as stack:
                http = self.http_client
                if http is None:
                    http = await stack.enter_async_context(httpx.AsyncClient(timeout=None, follow_redirects=False))
                read, write, _ = await stack.enter_async_context(streamable_http_client(self.url, http_client=http))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                result = await session.call_tool(name, arguments)
        except Exception as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            logger.warning("VkusVill transport failure tool=%s type=%s", name, type(error).__name__)
            raise UpstreamError("Каталог ВкусВилл недоступен.") from None
        payload = self._payload(result)
        error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        if result.isError or payload.get("ok") is not True:
            logger.warning("VkusVill tool rejected request tool=%s", name)
            if error.get("http_status") == 404:
                raise UpstreamError("Товар не найден.", kind="not_found")
            raise UpstreamError("Каталог ВкусВилл вернул ошибку.")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise UpstreamError("Каталог вернул некорректный ответ.", kind="invalid")
        return data

    @staticmethod
    def _payload(result):
        structured = getattr(result, "structuredContent", None)
        if isinstance(structured, dict):
            return structured
        for block in getattr(result, "content", None) or ():
            text = getattr(block, "text", None)
            if not isinstance(text, str):
                continue
            try:
                parsed = json.loads(text)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                return parsed
        return {}

    def _cached(self, key):
        entry = self._cache.get(key)
        if entry is None:
            return None
        if entry[0] <= time.monotonic():
            self._cache.pop(key, None)
            return None
        return entry[1]

    def _remember(self, key, value):
        if self.cache_ttl > 0:
            if len(self._cache) >= CACHE_LIMIT:
                self._cache.clear()
            self._cache[key] = (time.monotonic() + self.cache_ttl, value)
        return value
