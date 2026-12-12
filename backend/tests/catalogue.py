"""Loopback integration fixture. All products and orders are simulated."""
from uuid import UUID
from typing import Literal
from mcp.server.fastmcp import FastMCP
from backend.products import Product, Products, Nutrition, Receipt

server = FastMCP("Учебный каталог", stateless_http=True, json_response=True)
oats = Product(product_id="oats", name="Овёс")
orders = {}


@server.tool()
def search_products(query: str) -> Products:
    return Products(products=[oats] if query.lower() in ("овёс", "овес", "oats") else [])


@server.tool()
def get_product(product_id: str) -> Product:
    if product_id != oats.product_id:
        raise ValueError("Продукт отсутствует")
    return oats


@server.tool()
def calculate_nutrition(product_id: str, grams: int) -> Nutrition:
    get_product(product_id)
    if not 1 <= grams <= 2000:
        raise ValueError("Неподдерживаемая масса")
    return Nutrition(kcal=3.7*grams, protein_g=.13*grams, fat_g=.07*grams, carbs_g=.6*grams)


@server.tool()
def create_order(action_id: UUID, product_id: str, simulate: Literal[True]) -> Receipt:
    get_product(product_id)
    if action_id in orders and orders[action_id] != product_id:
        raise ValueError("Конфликт ключа")
    orders[action_id] = product_id
    return Receipt(simulated=True, order_id=action_id.hex)


app = server.streamable_http_app()
