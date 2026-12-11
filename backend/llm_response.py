"""Validate responses in the Chat Completions format."""

from typing import Any


def read_field(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        value = source.get(name, default)
    else:
        value = getattr(source, name, default)
    return default if value is None else value


class IncompleteResponseError(ValueError):
    def __init__(self, finish_reason):
        self.finish_reason = finish_reason
        super().__init__(f"Незавершённый ответ: {finish_reason}")


def checked_message(response, *, allow_tools=False):
    choices = read_field(response, "choices")
    if not choices:
        raise ValueError("API не вернул choices")
    choice = choices[0]
    message = read_field(choice, "message")
    reason = read_field(choice, "finish_reason")
    if reason not in ({"stop", "tool_calls"} if allow_tools else {"stop"}):
        raise IncompleteResponseError(reason)
    if read_field(message, "refusal"):
        raise ValueError("Модель отказалась отвечать")
    calls = read_field(message, "tool_calls") or []
    if calls:
        if not allow_tools or reason != "tool_calls":
            raise ValueError("Несогласованный ответ с tool_calls")
    elif not read_field(message, "content") or reason != "stop":
        raise ValueError("В ответе нет завершённого текста")
    return message
