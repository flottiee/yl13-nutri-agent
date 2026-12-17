"""Строгие модели результатов каталога по контракту INTEGRATIONS.md."""
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

ProductID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
ProductName = Annotated[
    str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\w ().,%-]+$")
]
BasketURL = Annotated[
    str, StringConstraints(max_length=300, pattern=r"^https://vkusvill\.ru/mobile\?basket&share=[0-9]+$")
]
Grams = Annotated[int, Field(strict=True, ge=1, le=2000)]


def require_simulation(value):
    if value is not True:
        raise ValueError("Ожидается simulate=true")
    return value


Simulated = Annotated[Literal[True], BeforeValidator(require_simulation)]


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Product(Result):
    product_id: ProductID
    name: ProductName


class BasketProduct(Result):
    product: Product | None
    package_grams: float | None = Field(gt=0)
    nutrition_per_100g: Annotated[tuple[float, float, float, float], BeforeValidator(tuple)] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    sold_by_weight: bool = Field(default=False, exclude_if=lambda value: not value)


class Products(Result):
    products: list[Product] = Field(max_length=20)


class Nutrition(Result):
    kcal: float = Field(ge=0, le=20000)
    protein_g: float = Field(ge=0, le=2000)
    fat_g: float = Field(ge=0, le=2000)
    carbs_g: float = Field(ge=0, le=2000)


class Receipt(Result):
    simulated: Simulated
    order_id: ProductID


class BasketItemInput(Result):
    product_id: ProductID
    grams: Grams


class BasketPreviewItem(BasketItemInput):
    name: ProductName


class BasketItem(BasketPreviewItem):
    quantity: float = Field(ge=0.01, le=40)


BASKET_LIMIT = 20
BasketItems = Annotated[list[BasketItemInput], Field(min_length=1, max_length=BASKET_LIMIT)]
BasketPreview = Annotated[list[BasketPreviewItem], Field(min_length=1, max_length=BASKET_LIMIT)]


class BasketReceipt(Receipt):
    basket_url: BasketURL
    items: list[BasketItem] = Field(min_length=1, max_length=BASKET_LIMIT)
