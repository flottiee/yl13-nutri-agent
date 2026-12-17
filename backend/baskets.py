import re
import unicodedata
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pydantic_core import PydanticCustomError

from catalogue.models import BASKET_LIMIT, Product


MANUAL_BASKET = re.compile(r"^корзина\s*:\s*(.*)$", re.I | re.S)
BASKET_WORD = re.compile(r"\bкорзин[уаыеой]+\b", re.I)
BASKET_VERB = re.compile(r"\b(?:подбери|собери|подготовь|составь|сформируй|создай|сделай|добавь|нужна)\b", re.I)
BASKET_EXCLUDE = re.compile(r"\b(?:без\s+корзин|не\s+(?:надо|нужно|подбирай|собирай|создавай|делай|добавляй|формируй))", re.I)
MANUAL_SYNTAX = ("Укажите продукты с массой или числом упаковок, например "
                 "«Корзина: яблоки 500 г; куриное филе 1,25 кг; две упаковки творога».")
PACK_SIZE = re.compile(r"\s+[0-9]+\s+(?:г|кг|мл|л)$", re.I)
PACK_MASS = re.compile(r"\s+([0-9]+)\s+(г|кг)$", re.I)


class Ingredient(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=2, max_length=80, pattern=r"^[\w ().,%+-]+$",
    )]
    grams: int = Field(ge=1)
    basis: Literal["as_sold", "dry", "cooked"] = Field(default="as_sold", exclude_if=lambda value: value == "as_sold")
    purchase_grams: int | None = Field(default=None, ge=1, le=5000, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def check_purchase_mass(self):
        if re.search(r"\b(?:салат|рагу)\s+из\s+.+\s+и\s+", self.name, re.I):
            raise PydanticCustomError("compound_ingredient", "Разложите составное блюдо на отдельные продукты")
        if self.basis == "cooked" and self.purchase_grams is None:
            raise PydanticCustomError("missing_purchase_grams", "Для приготовленной порции укажите массу сырого продукта")
        return self

    @property
    def shopping_grams(self):
        return self.purchase_grams or self.grams

    def render(self):
        if re.search(r"\b(?:салат|рагу)\s+из\s+.+\s+и\s+", self.name, re.I):
            raise ValueError("Разложите составное блюдо на отдельные продукты")
        if self.basis == "cooked":
            return f"{self.name} — {self.grams} г готового, для покупки {self.shopping_grams} г"
        return f"{self.name} — {self.grams} г" + (" сухого" if self.basis == "dry" else "")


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
    target_kcal: float | None = Field(default=None, gt=0)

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
                    totals[name] = original, grams + item.shopping_grams * len(group.days)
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
        return MealBasketPlan(answer=updated.answer, menu=menu, target_kcal=updated.target_kcal or self.target_kcal)

    def render(self):
        blocks = [self.answer]
        for group in sorted(self.menu, key=lambda group: min(group.days)):
            days = ", ".join(map(str, sorted(group.days)))
            label = "День" if len(group.days) == 1 else "Дни"
            meals = []
            for meal in group.meals:
                portions = ", ".join(item.render() for item in meal.ingredients)
                meals.append(f"- {meal.title}: {portions}")
            blocks.append(f"**{label} {days}**\n" + "\n".join(meals))
        return "\n\n".join(blocks)

    def nutrition_review(self, known):
        lines = []
        for group in self.menu:
            ingredients = [item for meal in group.meals for item in meal.ingredients]
            missing = sorted({item.name for item in ingredients if item.name not in known})
            totals = [sum(known[item.name][index] * item.shopping_grams / 100
                          for item in ingredients if item.name in known) for index in range(4)]
            days = ", ".join(map(str, group.days))
            if missing:
                lines.append(f"- Дни {days}: неполные данные КБЖУ. Нет данных для: {', '.join(missing)}.")
            else:
                energy, protein, fat, carbs = totals
                detail = f"{energy:.0f} ккал, Б {protein:.0f} г, Ж {fat:.0f} г, У {carbs:.0f} г"
                if self.target_kcal:
                    deviation = (energy / self.target_kcal - 1) * 100
                    detail += f". Ориентир {self.target_kcal:.0f} ккал, отклонение {deviation:+.0f}%"
                lines.append(f"- Дни {days}: {detail}.")
        return ("Оценка КБЖУ по карточкам продуктов без учёта потерь при приготовлении. "
                "Достаточность микронутриентов не оценивалась.\n" + "\n".join(lines))

    def prompt_menu(self):
        return [[group.days, [[meal.title, [[part.name, part.grams, part.basis, part.purchase_grams] for part in meal.ingredients]]
                              for meal in group.meals]] for group in self.menu]


class MealPlanState(BaseModel):
    plan: MealBasketPlan
    version: int = Field(ge=1)
    account_revision: int = Field(ge=0)
    products: dict[str, list[Product]] = Field(default_factory=dict)


NUMBERS = {"один": 1, "одна": 1, "одну": 1, "одной": 1, "одного": 1, "два": 2, "две": 2, "двух": 2, "три": 3,
           "трёх": 3, "трех": 3, "трое": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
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


QUANTITY = r"(?:\d{1,4}(?:[.,]\d{1,3})?|" + "|".join(NUMBERS) + r")"
UNIT = r"(?:кг|килограмм\w*|г|грамм\w*|упаков\w*|штук\w*)"
AMOUNT = re.compile(rf"(?<![\d.,])({QUANTITY})\s*({UNIT})\b", re.I)


def parse_amount(match):
    value, unit = match.groups()
    value = Decimal(NUMBERS[value.lower()]) if value.lower() in NUMBERS else Decimal(value.replace(",", "."))
    if unit.lower().startswith(("упаков", "штук")):
        return (0, int(value)) if value == int(value) and 1 <= value <= 40 else None
    mass = value * 1000 if unit.lower().startswith(("кг", "кило")) else value
    return (int(mass), 0) if mass == int(mass) and 1 <= mass <= 2000 else None


def manual_quantities(text):
    portions = re.split(r"\s*(?:;|,(?=\s+)|\n|\s+и\s+(?=" + QUANTITY + r"\s*" + UNIT + r"\b))\s*", text, flags=re.I)
    if not 1 <= len(portions) <= BASKET_LIMIT:
        return []
    rows = []
    for portion in portions:
        amounts = list(AMOUNT.finditer(portion))
        if len(amounts) != 1 or not (quantity := parse_amount(amounts[0])):
            return []
        match = amounts[0]
        before, after = portion[:match.start()].strip(), portion[match.end():].strip(" .")
        if bool(before) == bool(after):
            return []
        rows.append((before or after, *quantity))
    return rows


def normalized_name(name):
    name = unicodedata.normalize("NFKC", name).casefold().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", name))


def search_term(name):
    return PACK_SIZE.sub("", name).strip() or name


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


PROCESSED = re.compile(r"\b(?:варень\w*|джем\w*|зефир\w*|йогурт\w*|сок\w*|напит\w*|морс\w*|"
                       r"десерт\w*|сырок\w*|фарш\w*|котлет\w*|паниров\w*|маринад\w*|соус\w*|"
                       r"со вкусом|с начинкой|с сахаром|с медом|с фруктами|с изюмом|с ягодами|наполнител\w*|ванил\w*|консерв\w*|гарнир\w*|закуск\w*|готов\w*|микс|смесь)\b")
FAT_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
PLAIN = re.compile(r"\b(?:обычн\w*|натуральн\w*|без добавок)\b")
FORMS = {"яблок": "яблоки", "яблока": "яблоки", "яблоко": "яблоки", "творога": "творог",
         "куриного": "куриное", "огурцов": "огурцы", "помидоров": "помидоры",
         "батончики": "батончик", "батончиков": "батончик", "протеиновые": "протеиновый",
         "рыбу": "рыба", "рыбы": "рыба", "рыбное": "рыба"}
MATCH_FORMS = FORMS | {"томат": "помидоры", "томаты": "помидоры", "томатов": "помидоры",
                       "груша": "груши", "груш": "груши", "груши": "груши",
                       "быстрозамороженная": "замороженная", "быстрозамороженные": "замороженные"}
RAW_GROUPS = re.compile(r"ягод|яблок|творог|кефир|треск|филе|греч|хлоп|овес|брокколи|помидор|томат|чечевиц|нут\b|черник|клубник|малин|груш")

def shopping_name(name):
    name = search_term(name)
    return re.sub(r"[а-яё]+", lambda m: FORMS.get(m[0].lower(), m[0]), name, flags=re.I)


def matching_name(name):
    return " ".join(MATCH_FORMS.get(word, word) for word in normalized_name(name).split())


def alternate_search_term(name):
    term = normalized_name(name)
    if term == "филе трески":
        return "треска"
    if re.search(r"\bзамороженн\w*\b", term):
        return re.sub(r"\bзамороженн\w*\b", "", term).strip()
    return None


def suitable_product(name, label):
    wanted = normalized_name(PLAIN.sub("", shopping_name(name).lower()))
    actual = normalized_name(label)
    if RAW_GROUPS.search(wanted) and PROCESSED.search(actual) and not PROCESSED.search(wanted):
        return 0
    if percent := FAT_PERCENT.search(name):
        actual_percent = FAT_PERCENT.search(label) or re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s+(?=\d+\s*(?:г|кг)\b)", label)
        if not actual_percent or Decimal(actual_percent[1].replace(",", ".")) != Decimal(percent[1].replace(",", ".")):
            return 0
    if re.search(r"треск", wanted):
        if not re.search(r"\bтреск[аиу]\b", actual) or "филе" in wanted and "филе" not in actual.split():
            return 0
    stripped = PLAIN.sub("", name.lower()).strip()
    if score := product_match_score(shopping_name(stripped), label):
        return score + 2
    if wanted in {"рыба", "рыбное филе", "филе рыбы", "ягоды"}:
        return 0
    wanted_words = set(re.findall(r"[а-яё]+", matching_name(shopping_name(stripped))))
    actual_words = set(matching_name(shopping_name(label)).split())
    if not wanted_words or not wanted_words <= actual_words:
        return 0
    if ("творог" in wanted_words or "кефир" in wanted_words) and (
            not actual.startswith(("творог ", "кефир ")) and actual not in {"творог", "кефир"}
            or re.search(r"ванил|сладк|шоколад|наполнител|фруктов|клубнич|малинов|глазир", actual)):
        return 0
    if "яблоки" in wanted_words and not actual.startswith(("яблоко", "яблоки")):
        return 0
    return 1


def basket_item_matches(name, label):
    return bool(suitable_product(name, label) or excluded_ingredient("убери " + name, label))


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
