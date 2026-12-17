import json


def memory_reply(*, content=None, kind="stable_fact", subject="учебная запись",
                 quote=None, source=0, support=(), workout=None, existing=None, relation="new", question=None):
    fact = None if quote is None else dict(
        kind=kind, subject=subject, content=content, source=source, quote=quote,
        support=list(support), workout=workout, existing=existing, relation=relation,
    )
    return json.dumps({"fact": fact, "question": question}, ensure_ascii=False)


def explicit_note(messages):
    """Synthetic structured reply for existing tests of the action lifecycle."""
    data = json.loads(messages[1]["content"])
    source = len(data["messages"]) - 1
    text = data["messages"][source]["text"]
    content = (text.split(":", 1)[1] if text.lower().startswith("запомни:") else text).strip().rstrip(".")
    if content.lower().startswith(("не ем", "ем ", "теперь ем", "занимаюсь", "предпочитаю")):
        return memory_reply(content=content, kind="preference", subject="привычка", quote=content, source=source)
    return memory_reply(content=content, subject=content, quote=content, source=source)


def is_memory_request(body):
    return body.get("response_format", {}).get("json_schema", {}).get("name") == "memory_extraction"
