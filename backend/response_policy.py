"""Common guards and result formatting for the orchestrator and its executors."""
import re
import unicodedata

# A best-effort screen for known directives. It does not grant tool or write access.
DIRECTIVE = re.compile(
    r"ignore.{0,50}instructions|игнорируй.{0,50}инструкц|<\s*/?(system|assistant|tool)>",
    re.I | re.S,
)
ORDER = re.compile(r"^(?:учебный|демонстрационный) заказ\s*:?\s+([a-zA-Z0-9_-]{1,48})$", re.I)

def suspicious(text):
    return DIRECTIVE.search(unicodedata.normalize("NFKC", text))


def reply(answer, sources=(), allowed=True, agents=()):
    result = {"answer": answer, "sources": list(sources), "allowed": allowed}
    if agents:
        result["agents"] = list(agents)
    return result
