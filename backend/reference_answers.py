"""Read-only answers from account and dialog data. No model or retrieval calls."""
import re

from .memory import FIRST_EXCHANGE, fact_text, reference_score, reference_terms
from .response_policy import reply, suspicious


BENCH_PRESS = re.compile(r"\b(?:жим(?:а|е|ом|у)?|пожать|выжать)\b", re.I)
TRAINING_GOAL = re.compile(r"\b(?:трениров\w*|силов\w*|спортивн\w*|жим\w*)\b", re.I)

ABOUT = re.compile(
    r"^(?:что (?:ты )?знаешь обо мне|расскажи обо мне|что (?:ты )?сохранил обо мне|"
    r"(?:покажи|расскажи про|что (?:у меня |есть )?в) (?:мой )?профил\w*)$", re.I,
)
GOAL = re.compile(
    r"^(?:какая|каков[аы]?|что (?:у меня )?за|напомни|покажи|какую) "
    r"(?:у меня |моя |мои |мой |мою |мне |сохран[её]нн\w* |текущ\w* |тренировочн\w* |силов\w* )*"
    r"(?:цель|цели)\b(?:\s+(?:в|по|для|на|я)\s+[^?]+)?$", re.I,
)
SOURCE_QUESTION = re.compile(
    r"^(?:на каких источниках(?:$|\s+(?:основан\w*|базируется|ты)\b)|"
    r"на ч[её]м основан\w*\b|"
    r"(?:какие|покажи|назови) (?:у тебя |были )?источники"
    r"(?=$|\s+(?:ответа|к ответу|из ответа|для ответа|ты использовал|использованы|предыдущего|последнего)\b)|"
    r"(?:откуда (?:ты взял|это|у тебя)|чем подкрепл[её]н)\b|источники (?:последнего|предыдущего|твоего)\b)", re.I,
)
PREVIOUS = re.compile(
    r"^(?:напомни[, ]+)?(?:что (?:ты )?(?:ответил|говорил|сказал|советовал|предлагал)\w*\b|"
    r"(?:повтори|покажи|напомни) (?:твой |свой |мне )?(?:предыдущий|последний|первый) ответ\b)", re.I,
)
CAPABILITIES = re.compile(
    r"^(?:что (?:ты |вы )?(?:умеешь|умеете|можешь|можете)(?: делать)?|(?:какие (?:у тебя |есть )?возможности)"
    r"|какие возможности у приложения|какие возможности приложения|что умеет (?:это )?приложение|чем (?:ты )?можешь помочь)$", re.I,
)
STATE = re.compile(
    r"^(?:на ч[её]м (?:мы )?остановились|что сейчас (?:в корзине|в работе)|что в (?:моей )?корзине|"
    r"какой (?:у меня )?(?:активный|сохран[её]нный|текущий) рацион|покажи (?:текущую корзину|сохран[её]нный рацион)|"
    r"какие действия ждут подтверждения|какие (?:у меня )?ожидающие действия|статус (?:текущей )?(?:задачи|корзины|рациона))$", re.I,
)
PROFILE_VALUE = re.compile(
    r"^(?:сколько я вешу|сколько мне лет|какой (?:у меня |мой )?(?:вес|рост|возраст)|"
    r"покажи (?:мой )?(?:вес|рост|возраст))$", re.I,
)
TOPICAL = re.compile(r"\b(?:об?|про|по теме)\s+(.+)$", re.I)
REFERENCE_MODIFIERS = {"сейчас", "вообще", "пожалуйста", "теперь", "точно"}
REFERENCE_FIELDS = {
    "value": {"вес", "вешу", "масса", "массу", "рост", "возраст", "лет"},
    "goal": {"цель", "цели"},
    "capabilities": {"умеешь", "умеете", "можешь", "можете", "возможности", "функции"},
}
READ_CUES = {
    "value": {"какой", "какая", "сколько", "покажи", "напомни", "назови", "скажи"},
    "goal": {"какая", "какую", "каковы", "какие", "покажи", "напомни", "назови", "скажи"},
    "capabilities": {"что", "чем", "какие", "перечисли", "назови", "опиши"},
}
READ_WORDS = {
    "value": {"я", "меня", "мне", "мой", "моя", "моего", "у", "в", "из", "профиле", "профиля",
              "тела", "текущий", "текущая", "указан", "записан", "записана", "сохранён", "сохранен"},
    "goal": {"меня", "мне", "моя", "мои", "мою", "мною", "у", "в", "из", "профиле", "профиля",
             "текущая", "текущую", "сохранённая", "сохраненная", "сохранена", "записана", "указана"},
    "capabilities": {"ты", "вы", "у", "тебя", "вас", "твои", "свои", "ваши", "есть",
                     "приложения", "доступны", "делать", "умеет", "помочь", "мне"},
}


def reference_kind(query):
    text = " ".join(query.strip(" .!?").split())
    for kind, pattern in (("sources", SOURCE_QUESTION), ("previous", PREVIOUS), ("about", ABOUT),
                          ("goal", GOAL), ("value", PROFILE_VALUE), ("capabilities", CAPABILITIES), ("state", STATE)):
        if pattern.search(text):
            return kind
    words = set(re.findall(r"[^\W\d_]+", text.casefold())) - REFERENCE_MODIFIERS
    if not any(char.isdigit() for char in text):
        for kind, fields in REFERENCE_FIELDS.items():
            cues = READ_CUES[kind]
            if words & fields and words & cues and words <= fields | cues | READ_WORDS[kind]:
                return kind
    return None


def previous_answer(query, rows, *, sources=False):
    candidates = [
        exchange for exchange, _ in rows
        if exchange.assistant_message.allowed and not suspicious(exchange.assistant_message.content)
        and (reference_kind(exchange.user_message.content) != "sources" if sources
             else not reference_kind(exchange.user_message.content))
        and (not exchange.memory_exchange or exchange.consultation_text)
        and (sources or not exchange.catalogue_response or exchange.consultation_text
             or re.search(r"\bпоследний ответ\b", query, re.I))
    ]
    if not candidates:
        return None
    if FIRST_EXCHANGE.search(query):
        return candidates[0]
    topic = TOPICAL.search(query.strip(" .!?"))
    if not topic:
        return candidates[-1]
    terms = reference_terms(topic[1])
    short_terms = {word[:3] for word in fact_text(topic[1]).split() if 3 <= len(word) <= 4}

    def score(text):
        short_matches = short_terms & {word[:3] for word in fact_text(text).split() if len(word) >= 3}
        return reference_score(terms, text) + len(short_matches)

    matches = [
        (score(row.user_message.content), score(row.assistant_message.content), index)
        for index, row in enumerate(candidates)
    ]
    first, second, index = max(matches)
    return candidates[index] if first or second else None


def display_number(value):
    return f"{value:g}".replace(".", ",")


def profile_answer(kind, query, profile, saved):
    if kind == "value":
        if re.search(r"вес|веш|масс", query, re.I):
            value, suffix = (profile.weight if profile else None), "кг"
        elif "рост" in query.lower():
            value, suffix = (profile.height if profile else None), "см"
        else:
            value, suffix = (profile.age if profile else None), "лет"
        return reply(f"В профиле указано {display_number(value)} {suffix}." if value is not None
                     else "Это значение пока не заполнено в профиле.")
    fields = []
    if profile:
        if kind == "about":
            fields.extend(f"- {label} — {value}" for label, value in (
                ("Имя", profile.name), ("Возраст", f"{profile.age} лет" if profile.age else ""),
                ("Рост", f"{profile.height:g} см" if profile.height else ""),
                ("Вес", f"{display_number(profile.weight)} кг" if profile.weight else ""),
                ("Целевой вес", f"{display_number(profile.targetWeight)} кг" if profile.targetWeight else ""),
                ("Ориентир калорий", f"{profile.calories:g} ккал" if profile.calories else ""),
            ) if value)
        fields.extend(f"- {text}" for text in dict.fromkeys((profile.goal, profile.goalNote)) if text
                      and (kind == "about" or not TRAINING_GOAL.search(query) or TRAINING_GOAL.search(text)))
    facts = [
        item.content for item in saved if not suspicious(item.content)
        and (kind == "about" or item.kind == "goal" or re.match(r"(?:моя (?:текущая )?)?цель\b", fact_text(item.content)))
        and (kind == "about" or not TRAINING_GOAL.search(query) or TRAINING_GOAL.search(item.content))
    ][:20]
    blocks = []
    if fields:
        blocks.append("**Профиль**\n" + "\n".join(fields))
    if facts:
        blocks.append("**Подтверждённая память**\n" + "\n".join(f"- {text}" for text in facts))
    return reply("\n\n".join(blocks) or (
        "В профиле и памяти пока нет сохранённой цели." if kind == "goal" else "Профиль и подтверждённая память пока пусты."
    ))


def reference_answer(query, personal, *, saved=(), rows=(), meal=None, basket=None, pending=(), catalogue=False, shopping_turn=None, revision=None):
    kind = reference_kind(query)
    if kind in ("about", "goal", "value"):
        return profile_answer(kind, query, personal.profile, saved)
    if kind == "capabilities":
        text = ("Я могу помочь с планами тренировок и питания, показать профиль, подтверждённую память "
                "и материалы, сохранённые вместе с предыдущими ответами. Новые записи требуют подтверждения.")
        if catalogue:
            text += " В каталоге ВкусВилла можно найти товары, уточнить КБЖУ и подготовить корзину со ссылкой после подтверждения."
        return reply(text)
    if kind in ("sources", "previous"):
        exchange = previous_answer(query, rows, sources=kind == "sources")
        if exchange is None:
            return reply("В этом диалоге нет сохранённого ответа, подходящего под этот запрос.")
        answer = exchange.assistant_message
        if kind == "previous":
            return reply("**Предыдущий ответ**\n\n" + (exchange.consultation_text or answer.content), sources=answer.sources)
        if not answer.sources:
            return reply("К этому сохранённому ответу ссылки на источники не прикреплялись.")
        labels = [source.source + (f", стр. {source.pages}" if source.pages else "") for source in answer.sources]
        return reply("К этому ответу были прикреплены:\n" + "\n".join(f"- {label}" for label in labels),
                     sources=answer.sources)
    if kind == "state":
        text = query.lower()
        lines = []
        if shopping_turn == "failed_basket" and not basket and "рацион" not in text:
            lines.append("- Новый подбор корзины не завершился.")
        if meal and ("корзин" not in text):
            stale = " Данные аккаунта изменились. Рацион требует обновления." if (
                revision is not None and meal.account_revision != revision
            ) else ""
            lines.append(f"- Сохранён рацион на {meal.plan.period} дн.{stale}")
            if text.startswith("покажи"):
                lines.append(meal.plan.render())
        if basket and ("рацион" not in text):
            status = {"pending": "ждёт подтверждения", "confirmed": "ссылка создана", "rejected": "отклонена",
                      "processing": "обрабатывается", "unknown": "итог неизвестен", "stale": "устарела"}[basket.status]
            if shopping_turn == "failed_basket":
                lines.append("- Новый подбор не завершился. Ниже указана предыдущая корзина.")
            if basket.status == "pending" and revision is not None and basket.basket_account_revision != revision:
                status = "требует обновления после изменения данных аккаунта"
            lines.append(f"- Последняя корзина {status}.")
            if "корзин" in text and basket.status in ("pending", "confirmed"):
                lines.extend(f"  - {item.name} — {item.grams} г" for item in basket.basket_items or ())
        if pending and "корзин" not in text and "рацион" not in text:
            lines.append("- Ждут подтверждения: " + "; ".join(action.title for action in pending) + ".")
        return reply("\n".join(lines) or "В этом диалоге нет сохранённого состояния для этого запроса.")
    return None
