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


def checked_message(response):
    choices = read_field(response, "choices")
    if not choices:
        raise ValueError("API не вернул choices")
    choice = choices[0]
    message = read_field(choice, "message")
    reason = read_field(choice, "finish_reason")
    if reason != "stop":
        raise IncompleteResponseError(reason)
    if read_field(message, "role") != "assistant":
        raise ValueError("Ожидается ответ ассистента")
    if read_field(message, "refusal"):
        raise ValueError("Модель отказалась отвечать")
    if read_field(message, "tool_calls") or read_field(message, "function_call") is not None:
        raise ValueError("Вызовы инструментов запрещены")
    if not read_field(message, "content"):
        raise ValueError("В ответе нет завершённого текста")
    return message
