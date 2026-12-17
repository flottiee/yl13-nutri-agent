"""Keys for legacy and confirmed memory, plus bounded history retrieval."""
import re
import unicodedata
from typing import Literal


FACT = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:запомни(?:те)?|сохрани(?:те)?\s+в\s+память)\b.*$",
    re.I | re.S,
)
FACT_SIGNAL = re.compile(
    r"(?:^|[.!;]\s*)(?:я\s+)?(?:моя\s+(?:новая\s+|текущая\s+)?цель|"
    r"хочу\s+(?:пожать|поднять|пробежать|похудеть|набрать|снизить)|"
    r"умею|не могу|не ем|предпочитаю|избегаю|тренируюсь|занимаюсь|"
    r"пожал[аи]?|пробежал[аи]?|присел[аи]?|подтянул(?:ся|ась)|вешу|мой (?:вес|рост)|"
    r"мне (?:нрав[ия]тся|удобно|подходит|нельзя)|не люблю|люблю|ем только|не переношу|"
    r"у меня (?:дома|нет|есть|только|гантели|штанга|турник)\b|"
    r"(?:сегодня|вчера)\s+(?:я\s+)?(?:пожал|пробежал|сделал)\w*)\b",
    re.I,
)
REPORTED_WORKOUT = re.compile(
    r"\b(?:пожал[аи]?|пробежал[аи]?|присел[аи]?|подтянул(?:ся|ась)|сделал[аи]?)\b"
    r".{0,80}\d+(?:[.,]\d+)?\s*(?:кг|км|подход\w*|повтор\w*)\b", re.I,
)
CONSULT_REQUEST = re.compile(
    r"\?|\b(?:составь|подскажи|рассчитай|порекомендуй|подбери|посоветуй|закажи|найди|покажи|"
    r"напомни|обнови рацион|собери корзину)\b", re.I,
)
MemoryKind = Literal["goal", "preference", "restriction", "stable_fact"]
MEMORY_RECALL = re.compile(
    r"^\s*(?:что (?:ты )?помнишь обо мне|что (?:у меня |ты сохранил\w* )?в памяти|"
    r"покажи (?:мои )?(?:записи памяти|сохран[её]нн\w* предпочтения)|"
    r"какие (?:у меня|мои) сохран[её]нн\w* предпочтения)\s*[.!?]*$", re.I,
)
TRAINING_TIME = re.compile(
    r"^(?:предпочитаю\s+(?:тренироваться|заниматься|занятия|тренировки)|тренируюсь|занимаюсь)\s+"
    r"(?:по\s+)?(?:утр\w*|дн[её]м|вечер\w*|ноч\w*|в\s+\d)",
)
MEAL_TIME = re.compile(r"^(?:предпочитаю\s+)?(завтрака|обеда|ужина)\w*\s+(?:в\s+\d|утр|дн|вечер)")
FOOD_CHOICE = re.compile(r"^(?:не\s+)?(?:ем|употребляю|предпочитаю\s+есть)\s+([а-яё]+(?:\s+[а-яё]+)?)$")
FOOD_NOUN = re.compile(
    r"рыб[ауые]|куриц[ауые]|говядин[ауые]|свинин[ауые]|груш[ауые]|овес|гречк[ауые]|"
    r"творог|йогурт|молоко|ягоды|яблок[ои]|брокколи|мясо"
)
PROFILE_FACTS = (
    ("weight", re.compile(r"(?:мой вес|текущий вес|вешу) \d+(?: \d+)? кг$")),
    ("age", re.compile(r"(?:мне|мой возраст|возраст) \d{1,3}(?: лет| год| года)?$")),
    ("height", re.compile(r"(?:мой рост|рост) \d{3} см$")),
    ("goal", re.compile(r"(?:моя цель|моя текущая цель) [а-я\d].+$")),
)
FIRST_EXCHANGE = re.compile(r"\b(?:перв\w*\s+(?:сообщени\w*|ответ\w*)|самом начале)\b", re.I)
RECALL_FILLER = {
    "напомни", "расскажи", "говорил", "говорила", "сказал", "сказала", "предлагал",
    "советовал", "раньше", "ранее", "ранний", "предыдущий", "сообщение", "ответ", "мне",
    "почему", "именно", "выше", "когда", "запомни", "сохрани",
}
# Map only common case variants with unambiguous product meanings.
FOOD_FORMS = {
    "рыбу": "рыба", "рыбы": "рыба", "курицу": "курица", "курицы": "курица",
    "говядину": "говядина", "свинину": "свинина", "грушу": "груша",
}


def fact_text(content):
    normalized = unicodedata.normalize("NFKC", content).lower().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", normalized))


def fact_key(content):
    text = re.sub(r"^(?:(?:я|теперь|больше)\s+)+", "", fact_text(content))
    for field, pattern in PROFILE_FACTS:
        if pattern.fullmatch(text):
            return "profile", field
    if TRAINING_TIME.search(text):
        return "training_time", ""
    if meal := MEAL_TIME.search(text):
        return "meal_time", meal[1]
    if food := FOOD_CHOICE.fullmatch(text):
        return "food_choice", FOOD_FORMS.get(food[1], food[1])
    if text.startswith("предпочитаю ") and FOOD_NOUN.fullmatch(phrase := text.removeprefix("предпочитаю ")):
        return "food_choice", FOOD_FORMS.get(phrase, phrase)
    return "text", fact_text(content)


def memory_key(content, kind=None, subject=None):
    legacy = fact_key(content)
    if kind is None or not subject:
        return legacy
    category, field = legacy
    if kind == "stable_fact" and category == "profile" and field != "goal":
        return legacy
    if kind == "preference" and category in {"training_time", "meal_time", "food_choice"}:
        return legacy
    return kind, fact_text(subject)


def reference_terms(query):
    return {word[:6] for word in fact_text(query).split() if len(word) >= 5 and word not in RECALL_FILLER}


def reference_score(terms, text):
    return len(terms & {word[:6] for word in fact_text(text).split()})


def select_facts(items, query, topic=None, profile=None, limit=20):
    terms = reference_terms(query)
    slots = {"food_choice", "meal_time"} if topic == "nutri" else {"training_time"} if topic == "trainer" else set()
    candidates = []
    for item in items:
        slot, attribute = memory_key(item.content, item.kind, item.subject)
        if slot == "profile" and getattr(profile, attribute, None) not in (None, ""):
            continue
        priority = slot in slots or slot in {"goal", "restriction"}
        candidates.append((-reference_score(terms, item.content), not priority, item.content))
    candidates.sort(key=lambda row: row[:2])
    return [row[2] for row in candidates[:limit]]
