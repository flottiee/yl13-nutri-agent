import re
import unicodedata
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from catalogue.models import BASKET_LIMIT, Grams


MANUAL_BASKET = re.compile(r"^корзина\s*:\s*(.*)$", re.I | re.S)
BASKET_WORD = re.compile(r"\bкорзин[уаыеой]+\b", re.I)
BASKET_VERB = re.compile(r"\b(?:подбери|собери|подготовь|составь|сформируй|создай|сделай|добавь|нужна)\b", re.I)
BASKET_EXCLUDE = re.compile(r"\b(?:без\s+корзин|не\s+(?:надо|нужно|подбирай|собирай|создавай|делай|добавляй|формируй))", re.I)
MANUAL_SYNTAX = "Укажите продукты и массу в граммах, например «Корзина: овсяные хлопья 400 г; гречневая крупа 500 г»."
PACK_SIZE = re.compile(r"\s+[0-9]+\s+(?:г|кг|мл|л)$", re.I)
PACK_MASS = re.compile(r"\s+([0-9]+)\s+(г|кг)$", re.I)


class Ingredient(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=2, max_length=80, pattern=r"^[\w ().,%+-]+$",
    )]
    grams: Grams


class MealBasketPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    ingredients: list[Ingredient] = Field(max_length=BASKET_LIMIT)


def wants_basket(query):
    return bool(MANUAL_BASKET.fullmatch(query) or (
        BASKET_WORD.search(query) and BASKET_VERB.search(query) and not BASKET_EXCLUDE.search(query)
    ))


def manual_ingredients(text):
    portions = text.split(";")
    if not 1 <= len(portions) <= BASKET_LIMIT:
        return []
    ingredients = []
    try:
        for portion in portions:
            match = re.fullmatch(r"(.+?)\s+(\d{1,4})\s*г", portion.strip(), re.I)
            if not match:
                return []
            ingredients.append(Ingredient(name=match[1], grams=int(match[2])))
    except ValidationError:
        return []
    return ingredients


def normalized_name(name):
    name = unicodedata.normalize("NFKC", name).casefold().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", name))


def search_term(name):
    return PACK_SIZE.sub("", name).replace("%", "").strip() or name


def match_product(name, products, *, grams=None):
    target = normalized_name(name)
    exact = {item.product_id: item for item in products if normalized_name(item.name) == target}
    if exact:
        return next(iter(exact.values())) if len(exact) == 1 else None
    target_words = target.split()
    matching = {}
    for item in products:
        label = normalized_name(item.name)
        without_weight = PACK_SIZE.sub("", label)
        if target == without_weight or (
            len(target_words) == 2 and all(word.isalpha() for word in target_words)
            and list(reversed(target_words)) in (label.split(), without_weight.split())
        ):
            matching[item.product_id] = item
    if len(matching) <= 1:
        return next(iter(matching.values()), None)
    if grams is None:
        return None

    # In a basket only, choose a package size among otherwise identical labels.
    # A user still reviews the exact product and quantity before confirmation.
    sizes = {}
    for product in matching.values():
        size = PACK_MASS.search(normalized_name(product.name))
        if not size:
            return None
        mass = int(size[1]) * (1000 if size[2] == "кг" else 1)
        sizes.setdefault(mass, []).append(product)
    best = min(sizes, key=lambda mass: (mass < grams, abs(mass - grams)))
    return sizes[best][0] if len(sizes[best]) == 1 else None
