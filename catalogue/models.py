"""Строгие модели результатов каталога по контракту INTEGRATIONS.md."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ProductID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
ProductName = Annotated[
    str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\w ()-]+$")
]
BasketURL = Annotated[
    str, StringConstraints(min_length=1, max_length=300, pattern=r"^https://vkusvill\.ru/[^\s]+$")
]


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Product(Result):
    product_id: ProductID
    name: ProductName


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


class BasketItem(Result):
    product_id: ProductID
    name: ProductName
    grams: int = Field(ge=1, le=2000)
    quantity: float = Field(ge=0.01, le=40)


class BasketReceipt(Result):
    simulated: Literal[True]
    order_id: ProductID
    basket_url: BasketURL
    items: list[BasketItem] = Field(min_length=1, max_length=20)
