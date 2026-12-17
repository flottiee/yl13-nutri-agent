import asyncio
import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime, time, timedelta
from math import ceil
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException, Request
from openai import APIError, APITimeoutError

from .schemas import ChatResponse, ErrorResponse
from .storage import reserve_live_chat


logger = logging.getLogger("uvicorn.error.chat")
chat_deadline: ContextVar[float] = ContextVar("chat_deadline", default=float("inf"))
chat_id: ContextVar[str | None] = ContextVar("chat_id", default=None)
chat_agent: ContextVar[str | None] = ContextVar("chat_agent", default=None)


def check_chat_deadline() -> None:
    remaining_chat_time()


def remaining_chat_time() -> float:
    remaining = chat_deadline.get() - monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def chat_event(event: str, *, level=logging.INFO, **fields) -> None:
    logger.log(level, "%s", json.dumps({
        "event": event, "request_id": chat_id.get(), "agent": chat_agent.get(), **fields,
    }))


def schema_errors(error, fields):
    # Unknown keys can contain user text. Log only known schema fields and error codes.
    return sorted({
        (".".join(part if part in fields else "*" for part in entry["loc"] if isinstance(part, str))
         or "$") + ":" + entry["type"]
        for entry in error.errors(include_input=False, include_context=False, include_url=False)
    })


CHAT_ERRORS = {
    429: {"model": ErrorResponse, "description": "Исчерпан лимит запросов"},
    500: {"model": ErrorResponse, "description": "Ошибка обработки сообщения"},
    502: {"model": ErrorResponse, "description": "Ошибка провайдера модели"},
    503: {"model": ErrorResponse, "description": "Агент занят"},
    504: {"model": ErrorResponse, "description": "Истёк таймаут ответа"},
}


class ProviderResponseError(Exception):
    pass


def retrieve_task_error(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


async def run_chat(request: Request, message: str, **context) -> ChatResponse:
    state = request.app.state
    if state.chat_task is not None and not state.chat_task.done():
        raise HTTPException(503, "Агент уже обрабатывает запрос")

    if state.settings.use_llm:
        now = datetime.now(UTC)
        if not reserve_live_chat(state.db, now.date().isoformat(),
                                 state.settings.live_chat_requests_per_day):
            reset = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=UTC)
            raise HTTPException(
                429, "Дневной лимит чата исчерпан",
                headers={"Retry-After": str(ceil((reset - now).total_seconds()))},
            )

    started = monotonic()
    trace = chat_id.set(uuid4().hex)
    deadline = chat_deadline.set(started + state.chat_timeout)
    try:
        task = asyncio.create_task(asyncio.to_thread(state.agent.respond, message, **context))
        # Retrieve late failures even if the request times out or is cancelled.
        task.add_done_callback(retrieve_task_error)
        state.chat_task = task
        result = await asyncio.wait_for(asyncio.shield(task), remaining_chat_time())
        check_chat_deadline()
        return ChatResponse.model_validate(result)
    except (TimeoutError, APITimeoutError):
        chat_event("chat_timeout", level=logging.WARNING, duration_ms=round((monotonic() - started) * 1000))
        raise HTTPException(504, "Агент не успел ответить") from None
    except (APIError, ProviderResponseError) as error:
        chat_event("chat_provider_error", level=logging.WARNING, error=type(error).__name__)
        raise HTTPException(502, "Не удалось получить ответ от модели") from None
    except Exception as error:
        chat_event("chat_error", level=logging.ERROR, error=type(error).__name__)
        raise HTTPException(500, "Ошибка при обработке сообщения") from None
    finally:
        chat_deadline.reset(deadline)
        chat_id.reset(trace)
