"""Prepare user-scoped evidence and translate extraction into existing actions."""
import re
from datetime import UTC
from uuid import uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from .chat import check_chat_deadline
from .response_policy import ORDER, reply, suspicious
from .memory import (CONSULT_REQUEST, FACT, FACT_SIGNAL, MEMORY_RECALL, FIRST_EXCHANGE, REPORTED_WORKOUT,
                     fact_text, memory_key, reference_score, reference_terms)
from .memory_extraction import extract_memory, is_weight_reply, unsafe
from .schemas import ActionProposal, JournalEntry
from .storage import same_workout


CORRECTION = re.compile(r"\b(?:поправ\w*|исправ\w*|уточн\w*|ошиб\w*|вместо|на самом деле)\b", re.I)
GOAL = re.compile(r"\b(?:цель|хочу|стремлюсь|планирую)\b", re.I)
UNRESOLVED = re.compile(r"^(?:что|сколько|то что|это|моя новая цель)\b", re.I)
CLARIFY = "Уточните, какое конкретно сведение сохранить."


def memory_request(message, recent):
    if FACT.fullmatch(message):
        return True
    if CONSULT_REQUEST.search(message) or ORDER.fullmatch(message):
        return False
    return bool(FACT_SIGNAL.search(message) or REPORTED_WORKOUT.search(message)
                or recent and recent[-1][0].memory_clarification)


def memory_history(store, dialog_id, query, recent):
    older = []
    if FIRST_EXCHANGE.search(query):
        older = store.recent(dialog_id, limit=1, oldest=True)
    elif FACT.fullmatch(query) and len(recent) == 16:
        terms = reference_terms(query)
        if terms:
            candidates = store.recent(dialog_id, limit=64)[:-len(recent)]
            scored = [(reference_score(terms, exchange.user_message.content), exchange, revision)
                      for exchange, revision in candidates if exchange.assistant_message.allowed]
            ranked = sorted(scored, key=lambda row: (row[0], row[1].user_message.created_at), reverse=True)
            older = [(exchange, revision) for score, exchange, revision in ranked[:3] if score]
    ids = {exchange.user_message.id for exchange, _ in recent}
    return [(exchange, revision) for exchange, revision in older if exchange.user_message.id not in ids] + recent


def memory_evidence(current, history, timezone, saved, journal):
    try:
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        zone = UTC
    sources = [exchange.user_message for exchange, _ in history
               if exchange.assistant_message.allowed and not unsafe(exchange.user_message.content, suspicious)]
    sources.append(current)
    messages = [{"text": source.content[:550] if source != current else source.content,
                 "date": source.created_at.astimezone(zone).date().isoformat()} for source in sources]
    indexes = {source.id: index for index, source in enumerate(sources)}
    clarifications = []
    for exchange, _ in reversed(history):
        if not exchange.memory_clarification:
            break
        index = indexes.get(exchange.user_message.id)
        question = exchange.assistant_message.content
        if index is not None and not unsafe(question, suspicious):
            clarifications.append({"after": index, "question": question})
    clarifications.reverse()
    followup = bool(clarifications)
    prompt = {
        "messages": messages,
        "followup": followup,
        "clarification": clarifications[-1]["question"] if followup else None,
        "clarifications": clarifications,
        "saved": [{"kind": item.kind, "subject": item.subject, "content": item.content[:250]} for item in saved],
        "journal": [row.model_dump(mode="json", exclude={"id", "comment"}) for row in journal],
    }
    return prompt, sources


def memory_change(item, content=None, *, kind=None, subject=None):
    return ActionProposal(
        id=uuid4(), kind="edit_memory" if content else "delete_memory",
        title="Обновить запись в памяти?" if content else "Удалить запись?",
        description=content or item.content, memory_id=item.id, previous_update=item.updated_at,
        memory_kind=kind or item.kind, memory_subject=subject or item.subject,
        status="pending", is_demo=False,
    )


def propose_fact(store, fact, saved):
    content = fact.content
    if not content or FACT.fullmatch(content) or UNRESOLVED.search(fact_text(content)):
        return None, CLARIFY
    if REPORTED_WORKOUT.search(fact.quote) and not (fact.kind == "goal" and GOAL.search(fact.quote)):
        return None, "Укажите упражнение и дату, чтобы сохранить результат в журнале."
    current = store.same_preference(content, fact.kind, fact.subject)
    matched = saved[fact.existing] if fact.existing is not None else None
    if matched and (matched.kind is None or matched.kind == fact.kind):
        if current and current.id != matched.id:
            return None, "Уточните, какую из сохранённых записей нужно обновить."
        current = matched
    if current:
        if fact_text(current.content) == fact_text(content) or fact.relation == "duplicate" and current == matched:
            return None, "Такая запись уже есть в памяти."
        same_slot = memory_key(content, fact.kind, fact.subject) == memory_key(
            current.content, current.kind, current.subject
        )
        if not same_slot and current != matched:
            return None, CLARIFY
        action = memory_change(current, content, kind=fact.kind, subject=current.subject or fact.subject)
        return action, f"Предлагаю обновить запись «{current.content}» на «{content}». Подтвердите действие."
    action = ActionProposal(
        id=uuid4(), kind="save_memory", title="Сохранить в память?", description=content,
        memory_kind=fact.kind, memory_subject=fact.subject, status="pending", is_demo=False,
    )
    return action, f"Предлагаю сохранить «{content}». Подтвердите действие."


def workout_summary(entry):
    unit = "кг" if entry.kind == "strength" else "км"
    secondary = f", {entry.secondary}" if entry.secondary else ""
    return f"{entry.date:%d.%m.%Y} — {entry.name}, {entry.value:g} {unit}{secondary}"


def propose_workout(fact, sources, journal):
    workout = fact.workout
    source = sources[fact.source]
    entry = JournalEntry(
        id=uuid5(source.id, f"{workout.kind}:{fact_text(fact.subject)}"), kind=workout.kind,
        date=workout.date, name=fact.subject, value=workout.value, secondary=workout.secondary(),
    )
    if any(same_workout(row, entry) for row in journal):
        return None, "Такой результат уже есть в журнале тренировок."
    previous = journal[fact.existing] if fact.existing is not None else None
    if previous:
        correction = any(CORRECTION.search(message.content) for message in (source, sources[-1]))
        if (fact.relation != "update" or not correction or previous.kind != entry.kind
                or fact_text(previous.name) != fact_text(entry.name)):
            return None, "Уточните, это отдельная тренировка или исправление записи в журнале?"
        entry = entry.model_copy(update={"id": previous.id, "comment": previous.comment})
    summary = workout_summary(entry)
    action = ActionProposal(
        id=uuid4(), kind="edit_workout" if previous else "save_workout",
        title="Обновить тренировку?" if previous else "Добавить тренировку в журнал?",
        description=summary, journal_entry=entry, previous_journal=previous, status="pending", is_demo=False,
    )
    answer = (f"Предлагаю обновить запись «{workout_summary(previous)}» на «{summary}»."
              if previous else f"Предлагаю добавить в журнал «{summary}».")
    return action, f"{answer} Подтвердите действие."


def existing_proposal(actions, proposal):
    if not proposal:
        return None
    for action in reversed(actions):
        if (action.status == "pending" and action.kind == proposal.kind
                and action.memory_id == proposal.memory_id and action.previous_update == proposal.previous_update
                and action.memory_kind == proposal.memory_kind and action.memory_subject == proposal.memory_subject
                and action.description == proposal.description and action.previous_journal == proposal.previous_journal
                and action.journal_entry == proposal.journal_entry):
            return action.id
    return None


class MemoryManager:
    def __init__(self, llm):
        self.llm = llm

    def extract(self, query, memory_input, *, explicit):
        if unsafe(query, suspicious):
            return reply("Запрос на сохранение не прошёл проверку.", allowed=False)
        if self.llm is None:
            if explicit or memory_input["followup"]:
                return dict(reply("Для извлечения сведений из диалога нужна модель."), memory_exchange=True)
        else:
            check_chat_deadline()
            extraction = extract_memory(self.llm, memory_input, suspicious)
            check_chat_deadline()
            if extraction and extraction.question and memory_input["followup"]:
                earlier = memory_input["clarifications"]
                if any(
                    fact_text(row["question"]) == fact_text(extraction.question) for row in earlier
                ):
                    extraction.question = "Добавьте недостающую деталь к уже указанным сведениям."
            if explicit or memory_input["followup"] or extraction and (extraction.fact or extraction.question):
                answer = "Уточните, какое конкретно сведение сохранить."
                if extraction and extraction.question:
                    answer = extraction.question
                elif extraction and extraction.fact:
                    answer = "Проверьте предлагаемую запись в разделе действий."
                return dict(reply(answer), memory_extraction=extraction, memory_exchange=True)

    @staticmethod
    def prepare(current, recent, timezone, saved, account, store, dialog_id, query=None):
        query = query or current.content
        if not memory_request(query, recent):
            return None, ([], [], [])
        terms = reference_terms(" ".join([query, *(exchange.user_message.content for exchange, _ in recent[-3:])]))
        facts = sorted((item for item in saved if not unsafe(item.content, suspicious)),
                       key=lambda item: -reference_score(terms, item.content))[:16]
        journal = [row for row in account.journal(limit=16) if not unsafe(row.name, suspicious)
                   and not unsafe(row.secondary, suspicious)]
        history = memory_history(store, dialog_id, query, recent)
        payload, evidence = memory_evidence(current, history, timezone, facts, journal)
        if query != current.content:
            payload["request"] = query
        return payload, (facts, journal, evidence)

    @staticmethod
    def immediate(query, recent, store, dialog_id):
        if MEMORY_RECALL.fullmatch(query):
            answer = "\n".join(f"- {item.content}" for item in store.profile(limit=20))
            return reply(answer or "В памяти пока нет подтверждённых записей."), None
        if recent and is_weight_reply(query):
            previous, _ = recent[-1]
            if previous.memory_exchange and previous.pending_action_id:
                action = store.get_action(dialog_id, previous.pending_action_id)
                if (action and action.status == "pending" and action.memory_kind == "goal"
                        and action.memory_subject == "Жим штанги лёжа"):
                    result = reply(f"«{action.description}» уже ждёт подтверждения в разделе действий.")
                    return dict(result, memory_exchange=True), action.id
        return None, None

    @staticmethod
    def proposal(store, dialog_id, result, context):
        facts, journal, evidence = context
        extraction = result.memory_extraction
        if not extraction or not extraction.fact:
            return None, None, bool(extraction and extraction.question) or result.answer.startswith("Уточните")
        fact = extraction.fact
        if fact.workout:
            action, answer = propose_workout(fact, evidence, journal)
        else:
            action, answer = propose_fact(store, fact, facts)
        if result.agents or result.catalogue_response:
            result.answer += "\n\n" + answer
        else:
            result.answer = answer
        if action:
            pending = existing_proposal(store.list_actions(dialog_id), action)
            return (None if pending else action), pending, False
        return None, None, answer.endswith("?") or answer.startswith("Уточните")

    @staticmethod
    def propose_change(store, dialog_id, memory_id, content=None):
        item = next((i for i in store.profile() if i.id == memory_id), None)
        if item is None:
            raise HTTPException(404, "Запись памяти не найдена")
        if content and unsafe(content, suspicious):
            raise HTTPException(422, "Текст записи не прошёл проверку")
        if (content and memory_key(content, item.kind, item.subject) != memory_key(item.content, item.kind, item.subject)
                and store.same_preference(content, item.kind, item.subject)):
            raise HTTPException(409, "Такое предпочтение уже сохранено. Отредактируйте его запись.")
        action = memory_change(item, content)
        with store.connection:
            store.insert_action(dialog_id, action)
        return action
