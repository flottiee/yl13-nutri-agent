import re
import unicodedata
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from catalogue.models import BASKET_LIMIT, Product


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
    grams: int = Field(ge=1)


class Meal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
    ingredients: list[Ingredient] = Field(min_length=1, max_length=8)


class MealTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    meals: list[Meal] = Field(min_length=1, max_length=6)


class MealBasketDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
    menu: list[MealTemplate] = Field(max_length=14)

    def schedule(self, period, meals):
        if len(self.menu) > period or any(len(group.meals) != meals for group in self.menu):
            raise ValueError("Неверное количество вариантов или приёмов пищи")
        return MealBasketPlan(answer=self.answer, menu=[
            MealDay(days=list(range(index, period + 1, len(self.menu))), meals=group.meals)
            for index, group in enumerate(self.menu, 1)
        ])


class MealDay(MealTemplate):
    days: list[Annotated[int, Field(ge=1, le=14)]] = Field(min_length=1, max_length=14)


class MealBasketPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
    menu: list[MealDay] = Field(max_length=14)

    @model_validator(mode="after")
    def check_days(self):
        days = sorted(day for group in self.menu for day in group.days)
        if days != list(range(1, len(days) + 1)):
            raise ValueError("Дни должны идти подряд без пропусков и дублей")
        if len(self.ingredients) > 40 or any(item.grams > 5000 for group in self.menu
                                           for meal in group.meals for item in meal.ingredients):
            raise ValueError("Слишком большой список продуктов или порция")
        return self

    @property
    def ingredients(self):
        totals = {}
        for group in self.menu:
            for meal in group.meals:
                for item in meal.ingredients:
                    name = normalized_name(item.name)
                    original, grams = totals.get(name, (item.name, 0))
                    totals[name] = original, grams + item.grams * len(group.days)
        return [Ingredient(name=name, grams=grams) for name, grams in totals.values()]

    @property
    def period(self):
        return sum(len(group.days) for group in self.menu)

    def resized(self, period):
        pattern = {day: index for index, group in enumerate(self.menu) for day in group.days}
        groups = {}
        for day in range(1, period + 1):
            index = pattern[(day - 1) % self.period + 1]
            groups.setdefault(index, []).append(day)
        return self.model_copy(update={"menu": [
            self.menu[index].model_copy(update={"days": days}) for index, days in groups.items()
        ]})

    def replace_day(self, day, updated):
        new_group = next(group for group in updated.menu if day in group.days)
        preserved = [group.model_copy(update={"days": [d for d in group.days if d != day]})
                     for group in self.menu if group.days != [day]]
        menu = preserved + [new_group.model_copy(update={"days": [day]})]
        return MealBasketPlan(answer=updated.answer, menu=menu)

    def render(self):
        blocks = [self.answer]
        for group in sorted(self.menu, key=lambda group: min(group.days)):
            days = ", ".join(map(str, sorted(group.days)))
            label = "День" if len(group.days) == 1 else "Дни"
            meals = []
            for meal in group.meals:
                portions = ", ".join(f"{item.name} — {item.grams} г" for item in meal.ingredients)
                meals.append(f"- {meal.title}: {portions}")
            blocks.append(f"**{label} {days}**\n" + "\n".join(meals))
        return "\n\n".join(blocks)

    def prompt_menu(self):
        return [[group.days, [[meal.title, [[part.name, part.grams] for part in meal.ingredients]]
                              for meal in group.meals]] for group in self.menu]


class MealPlanState(BaseModel):
    plan: MealBasketPlan
    version: int = Field(ge=1)
    account_revision: int = Field(ge=0)
    products: dict[str, list[Product]] = Field(default_factory=dict)


NUMBERS = {"один": 1, "одну": 1, "одного": 1, "два": 2, "две": 2, "двух": 2, "три": 3,
           "трёх": 3, "трех": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
           "восемь": 8, "девять": 9, "десять": 10, "две недели": 14}
NUMBER = r"\d{1,3}|" + "|".join(NUMBERS)
DAYS = re.compile(rf"\b({NUMBER})\s+(?:д(?:ень|ня|ней)|сут(?:ки|ок))\b", re.I)
WEEKS = re.compile(rf"\b({NUMBER})\s+недел(?:ю|и|ь)\b", re.I)
MEALS = re.compile(
    rf"\b({NUMBER})\s*[- ]?\s*(?:при[её]м\w*\s+(?:пищ|в день|ежедневно)|разов\w*\s+питан)", re.I,
)
MEAL_REQUEST = re.compile(r"\b(?:рацион|меню)\w*\b", re.I)
MEAL_INFO = re.compile(r"\b(?:что такое|чем полез|зачем|почему|объясни|где|стоит ли)\b", re.I)
MEAL_EDIT = re.compile(
    r"^\s*(?:без\s+|(?:измени|замени|убери|исключи|поменяй|добавь|скорректируй|обнови)\b)", re.I,
)
PLAN_ORDER = re.compile(
    r"^\s*(?:да(?:[, ]+закажи(?:\s+вс[её])?)?|(?:закажи|заказать)(?:\s+(?:вс[её]|продукты))?)\s*[.!?]*$|"
    r"\b(?:корзин\w*|закажи)\b.*\b(?:по (?:этому )?рациону|к (?:нему|ней|[а-яё ]*рациону)|(?:вс[её]|всего)[, ]+что (?:надо|нужно))\b",
    re.I,
)
FOUND_ORDER = re.compile(r"\b(?:этих|найденных|из выдачи|найденное)\b", re.I)
PLAN_SEARCH = re.compile(
    r"\b(?:подбери|найди|покажи)\b.*\bпродукт\w*\b.*\b(?:рацион\w*|меню|к нему)\b", re.I,
)
EXTRA_PACKS = re.compile(rf"^\s*добавь\s+(?:ещ[её]\s+)?({NUMBER})\s+упаков\w*(?:\s+(.+?))?[.!?]*$", re.I)


def number(value):
    return int(value) if value.isdecimal() else NUMBERS[value.casefold()]


def requested_period(query):
    if match := DAYS.search(query):
        return number(match[1])
    if match := WEEKS.search(query):
        return 7 * number(match[1])
    if re.search(r"\bна\s+(?:целый\s+)?месяц\b|\bмесячн\w*\s+(?:рацион|меню)\b", query, re.I):
        return 30
    if re.search(r"\bна\s+выходные\b", query, re.I):
        return 2
    if re.search(r"\bнедел(?:ю|я|е|ьный|ьное)\b", query, re.I):
        return 7
    if re.search(r"\b(?:на|за)\s+(?:день|сутки)\b|\bсуточн\w*\b", query, re.I):
        return 1
    return None


def requested_meals(query):
    return number(match[1]) if (match := MEALS.search(query)) else None


def wants_meal(query):
    return bool(MEAL_REQUEST.search(query) and not MEAL_INFO.search(query)
                and not (BASKET_WORD.search(query) and not re.search(
                    r"\b(?:рацион|меню)\s+на\b|\b(?:составь|предложи|спланируй)\s+(?:мне\s+)?(?:рацион|меню)", query, re.I)))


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
            if not match or int(match[2]) > 2000:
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


# Closed sets of food types and catalogue qualifiers for automatic selection.
# A flavour, filling or prepared dish does not inherit the type of its ingredients.
FOOD_TYPES = tuple(map(re.compile, (
    r"ягод\w*|малин\w*|черник\w*|клубник\w*|смородин\w*|голубик\w*|брусник\w*|клюкв\w*",
    r"рыб[ауы]|филе|треск\w*|лосос\w*|форел\w*|горбуш\w*|минта\w*|скумбри\w*|хек\w*",
    r"овсян\w*|хлопь[яев]|геркулес\w*",
    r"греч\w*|круп[аы]",
    r"творог\w*|зернен\w*",
    r"куриц\w*|курин\w*|филе|грудк\w*|индейк\w*",
    r"яйц[аое]|курин\w*",
    r"яблок\w*|банан\w*|огурц\w*|огур[её]ц|помидор\w*|томат\w*|морков\w*|кабач\w*|брокколи",
    r"рис\w*|басмати|жасмин|бур\w*|длиннозерн\w*|круглозерн\w*",
    r"молок\w*|кефир\w*|йогурт\w*",
)))
QUALIFIER = re.compile(r"свеж\w*|заморож\w*|свежеморож\w*|охлажден\w*|цельн\w*|отборн\w*|"
                       r"натурал\w*|обычн\w*|сух\w*|бел\w*|красн\w*|зелен\w*|шлифован\w*|"
                       r"[0-9]+|шт|категори\w*|с[012]|сорт\w*")
GENERIC = {"ягоды": 0, "рыба": 1, "рыбное филе": 1, "филе рыбы": 1,
           "овсянка": 2, "гречка": 3}
BERRIES = re.compile(r"малин\w*|черник\w*|клубник\w*|смородин\w*|голубик\w*|брусник\w*|клюкв\w*|ягод\w*")
FISH = re.compile(
    r"треск\w*|лосос\w*|форел\w*|горбуш\w*|минта\w*|скумбри\w*|хек\w*|"
    r"пикш\w*|палтус\w*|нерк\w*|рыб[ауы]"
)
APPLE_VARIETY = re.compile(
    r"яблок[ои] (?:медовый хруст|садовое|крымское красное|гала|малинка|космический хруст|"
    r"карамелька|гольден|голден|молодое липецкое|криппс пинк)"
)
RAW_CHICKEN = re.compile(
    r"(?:филе грудки (?:цыпленка бройлера|курицы)|(?:филе куриное|куриное филе) "
    r"(?:охлажденное|замороженное|без кожи))"
)
RAW_BUCKWHEAT = re.compile(r"(?:крупа гречневая|гречневая крупа)(?: (?:ядрица|зеленая непропаренная))?")
RAW_BROCCOLI = re.compile(r"(?:капуста )?брокколи(?: (?:быстрозам|быстрозамороженная|замороженная|зам))?")
RAW_FISH_QUALIFIER = re.compile(
    r"филе|кусок|зам|с|без|кожей|кожи|порционн\w*|синекор\w*|судов\w*|заморозк\w*|вес|\d+"
)
FOOD_ALTERNATIVES = {
    "яблоко": "другой сорт яблок", "яблоки": "другой сорт яблок",
    "ягоды": "замороженная черника или клубника без добавок",
    "рыбное филе": "филе трески или минтая без панировки и соуса",
    "брокколи": "замороженная брокколи без добавок или цветная капуста",
    "куриное филе": "филе грудки индейки без добавок",
    "гречневая крупа": "другой сорт гречневой крупы или бурый рис",
}
FLEXIBLE_FOOD = frozenset(FOOD_ALTERNATIVES) | {"рыба", "филе рыбы", "гречка", "овсянка"}

EXCLUSION = re.compile(
    r"^\s*(?:замени|убери|исключи)\s+([а-яё]+)(?=\s*(?:[.!?]?$|на\b|в\b))", re.I,
)
LIMITING_FOOD = re.compile(
    r"\b(?:без|не ем|не употребляю)\s+(рыб[ауые]|творог[а]?|куриц[ауые]|яиц|яйца|"
    r"молок[ао]|мяс[оа]|молочн\w* продукт\w*|орех\w*|сахар[а]?)\b", re.I,
)
POULTRY = re.compile(r"куриц\w*|курин\w*|цыплен\w*|индейк\w*|утк\w*")
DAIRY = re.compile(r"молок\w*|творог\w*|кефир\w*|йогурт\w*|сыр\w*|сливк\w*|сметан\w*")
NUTS = re.compile(r"орех\w*|арахис\w*|миндал\w*|кешью|фисташ\w*|фундук\w*")
EXCLUSION_TYPES = {
    "рыб": FISH, "творог": re.compile(r"творог\w*"), "куриц": POULTRY,
    "яиц": re.compile(r"яйц\w*|яиц"), "яйц": re.compile(r"яйц\w*|яиц"),
    "молок": re.compile(r"молок\w*"), "молочн": DAIRY, "орех": NUTS, "сахар": re.compile(r"сахар\w*"),
    "мяс": re.compile(r"мяс\w*|говядин\w*|свинин\w*|телятин\w*|баранин\w*|" + POULTRY.pattern),
}
MEAL_DAY = re.compile(
    r"\b(перв(?:ый|ом)|втор(?:ой|ом)|трет(?:ий|ьем)|четверт(?:ый|ом)|"
    r"пят(?:ый|ом)|шест(?:ой|ом)|седьм(?:ой|ом)|\d{1,2})\s+д(?:ень|не)\b", re.I,
)
ORDINALS = ("перв", "втор", "трет", "четверт", "пят", "шест", "седьм")


def edited_day(query):
    if match := MEAL_DAY.search(query.replace("ё", "е")):
        return int(match[1]) if match[1].isdecimal() else next(
            i for i, prefix in enumerate(ORDINALS, 1) if match[1].lower().startswith(prefix)
        )
    return None


def excluded_ingredient(query, name):
    exclusions = LIMITING_FOOD.findall(query)
    if match := EXCLUSION.search(query):
        exclusions.append(match[1])
    words = normalized_name(name).split()
    for exclusion in exclusions:
        word = normalized_name(exclusion)
        group = next((regex for prefix, regex in EXCLUSION_TYPES.items() if word.startswith(prefix)), None)
        if (group and any(group.fullmatch(part) for part in words)) or (group is None and word in words):
            return True
    return False


def product_match_score(name, label):
    target = normalized_name(name)
    label = normalized_name(label)
    if target == label:
        return 3
    target_base = PACK_SIZE.sub("", target)
    label_base = PACK_SIZE.sub("", label)
    wanted, actual = target_base.split(), label_base.split()
    if not wanted or not actual:
        return 0
    # An explicitly requested package mass must match the label.
    if target_base != target and target[len(target_base):] != label[len(label_base):]:
        return 0
    if sorted(wanted) == sorted(actual):
        return 2
    equivalent = (
        target_base in {"яблоко", "яблоки"} and APPLE_VARIETY.fullmatch(label_base)
        or target_base in {"куриное филе", "филе куриное", "филе курицы"} and RAW_CHICKEN.fullmatch(label_base)
        or target_base in {"гречка", "гречневая крупа", "крупа гречневая"} and RAW_BUCKWHEAT.fullmatch(label_base)
        or target_base in {"брокколи", "капуста брокколи"} and RAW_BROCCOLI.fullmatch(label_base)
        or target_base in {"рыба", "рыбное филе", "филе рыбы"} and "филе" in actual
        and any(FISH.fullmatch(word) for word in actual)
        and all(FISH.fullmatch(word) or RAW_FISH_QUALIFIER.fullmatch(word) for word in actual)
    )
    if equivalent:
        return 2
    for index, words in enumerate(FOOD_TYPES):
        generic = GENERIC.get(target_base) == index
        if not generic and not any(words.fullmatch(word) for word in wanted):
            continue
        if not all(word in wanted or QUALIFIER.fullmatch(word) or generic and words.fullmatch(word)
                   for word in actual):
            continue
        if generic:
            if index == 0 and not any(BERRIES.fullmatch(word) for word in actual):
                continue
            if index == 1 and (not any(FISH.fullmatch(word) for word in actual)
                               or "филе" not in actual):
                continue
            if index == 2 and not any(re.fullmatch(r"овсян\w*|геркулес\w*", word) for word in actual):
                continue
            if index == 3 and not any(word.startswith("греч") for word in actual):
                continue
            return 1
        if all(word in actual for word in wanted):
            return 1
    return 0


def match_product(name, products, *, grams=None):
    ranked = [(product_match_score(name, item.name), item) for item in products]
    best_score = max((score for score, _ in ranked), default=0)
    if not best_score:
        return None
    matching = {item.product_id: item for score, item in ranked if score == best_score}
    if len(matching) <= 1:
        return next(iter(matching.values()), None)
    if grams is None:
        return None
    labels = {tuple(sorted(PACK_SIZE.sub("", normalized_name(product.name)).split()))
              for product in matching.values()}
    if len(labels) != 1:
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
