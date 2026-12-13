import asyncio
import logging
from contextvars import ContextVar
from datetime import UTC, datetime, time, timedelta
from math import ceil
from time import monotonic

from fastapi import HTTPException, Request
from openai import APIError, APITimeoutError

from .schemas import ChatResponse, ErrorResponse
from .storage import reserve_live_chat


logger = logging.getLogger(__name__)
chat_deadline: ContextVar[float] = ContextVar("chat_deadline", default=float("inf"))


def check_chat_deadline() -> None:
    if monotonic() >= chat_deadline.get():
        raise TimeoutError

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

    token = chat_deadline.set(monotonic() + state.chat_timeout)
    try:
        task = asyncio.create_task(asyncio.to_thread(state.agent.respond, message, **context))
    finally:
        chat_deadline.reset(token)
    # Retrieve late failures even if the request times out or is cancelled.
    task.add_done_callback(retrieve_task_error)
    state.chat_task = task
    try:
        result = await asyncio.wait_for(asyncio.shield(task), state.chat_timeout)
        return ChatResponse.model_validate(result)
    except (TimeoutError, APITimeoutError):
        logger.warning("Chat request timed out")
        raise HTTPException(504, "Агент не успел ответить") from None
    except (APIError, ProviderResponseError) as error:
        logger.warning("LLM request failed: %s", type(error).__name__)
        raise HTTPException(502, "Не удалось получить ответ от модели") from None
    except Exception as error:
        logger.error("Chat request failed: %s", type(error).__name__)
        raise HTTPException(500, "Ошибка при обработке сообщения") from None
