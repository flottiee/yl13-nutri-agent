"""Select consultation roles from the request and its own dialog."""

import re
from dataclasses import dataclass

from rag.agent import detect_modes, detect_topic

from .personalization import PROGRESS, WEIGHT_GOAL
from .schemas import AgentName, PersonaName
from .reference_answers import BENCH_PRESS


# Split only coordinated commands with their own verb. Names and ingredients may contain «и».
COMMAND_BOUNDARY = re.compile(
    r"(?:[;\n]+|[,.]?\s+(?:и\s+затем|а\s+затем|а\s+также|и|затем)\s+)"
    r"(?=(?:запомни|сохрани\s+в\s+память|найди|поищи|составь|объясни|посоветуй|"
    r"рассчитай|собери\s+корзину|добавь)\b)", re.I,
)
MEMORY_COMMAND = re.compile(r"^(?:запомни|сохрани\s+в\s+память)\b", re.I)
CATALOGUE_SEARCH = re.compile(r"^(?:найди|поищи)\b", re.I)
CATALOGUE_WRITE = re.compile(r"^(?:собери\s+корзину|добавь|закажи)\b", re.I)


def split_execution(query):
    commands = COMMAND_BOUNDARY.split(query, maxsplit=1)
    if len(commands) != 2:
        return None
    if any((MEMORY_COMMAND.match(command) or CATALOGUE_SEARCH.match(command)) for command in commands):
        return tuple(command.strip() for command in commands)
    return None


TRAINING = re.compile(
    r"\b(?:тренир|тренинг|упражнен|нагрузк|восстановлен|разминк|растяжк|"
    r"кардио|бег|воркаут|жим\w*\b|присед|подтягиван|отжиман|силов|заняти|"
    r"физическ\w*\s+активност)"
)
NUTRITION = re.compile(
    r"\b(?:питан|пита[тьй]|рацион|меню|кбжу|калори|ккал|диет|белк|углевод|"
    r"жир[ыо]|при[её]м\w*\s+пищ|продукт|завтрак|обед|ужин|перекус|ед[ыуеа]|порци|"
    r"съест|поест|что\s+есть\b|метаболизм|бмр|bmr\b)"
)
TASK_BOUNDARY = re.compile(r"[.!?;,:\n]+|\b(?:и|а также|затем|плюс|а потом|вместе с)\b")
CONTEXT_CLAUSE = re.compile(r"^\s*(?:после|перед|во время|на фоне|с уч[её]том)\b")
REVISION = re.compile(
    r"\b(?:измени|сократи|замени|скорректируй|обнови|добавь|убери|увеличь|поменяй|"
    r"снизь|повысь|перенеси|пересчитай|уменьши|вместо|теперь|новая цель|цель изменилась)\b"
)
RECALL = re.compile(
    r"\b(?:ранее|прежн\w*|предыдущ\w*|до этого|выше)\b|"
    r"\b(?:что|как)\s+(?:ты\s+)?(?:говорил\w*|советовал\w*|предложил\w*)\b|"
    r"\b(?:почему|зачем)\s+(?:ты\s+)?(?:это\s+)?(?:предложил\w*|посоветовал\w*|выбрал\w*)\b"
    r"|\bнапомни\b", re.I,
)
FOLLOWUP = re.compile(r"^\s*(?:а если|а что если|без\s+|а на\s+|на сколько|почему|и на\s+)", re.I)
PROFILE_QUERY = re.compile(
    r"\b(?:мой|моя|мо[еёюи]|у меня|я)\b.{0,30}\b(?:профил|вес|рост|возраст|цел|кбжу|калори|активност)"
    r"|\b(?:сколько я вешу|какой у меня рост|сколько мне лет)\b", re.I,
)
NARROW = re.compile(r"\bтолько\s+(?:(?:мой|план)\s+)*(?:рацион|питани|меню|кбжу|тренир|упражнен|нагрузк)")


@dataclass(frozen=True)
class Route:
    agents: tuple[AgentName, ...]
    search_query: str


def requested_agents(query: str) -> tuple[AgentName, ...]:
    # Separate coordinated asks. A reference such as «белок после тренировок»
    # belongs to one domain unless there is a second task.
    agents: list[AgentName] = []
    for clause in TASK_BOUNDARY.split(query):
        if CONTEXT_CLAUSE.match(clause):
            continue
        training = TRAINING.search(clause)
        nutrition = NUTRITION.search(clause)
        if nutrition and (not training or nutrition.start() < training.start()):
            agents.append("nutri")
        elif training:
            agents.append("trainer")
    if agents:
        return tuple(dict.fromkeys(agents))
    if WEIGHT_GOAL.search(query):
        return ("nutri",)
    if PROGRESS.search(query):
        return ("trainer",)
    if detect_modes(query):
        return ("trainer",)
    topic = detect_topic(query)
    if topic:
        return ("nutri",) if topic == "nutrition" else ("trainer",)
    return ()


def route_request(query: str, previous: Route) -> Route:
    search = query.lower()
    agents = requested_agents(search)
    contextual = REVISION.search(search) or FOLLOWUP.search(search) or RECALL.search(search)
    if previous.agents and contextual and not NARROW.search(search):
        if len(previous.agents) == 2 or not agents:
            agents = agents if len(agents) == 2 else previous.agents
            search += " " + previous.search_query[:1500]
    return Route(agents, search)


def select_route(query: str, persona: PersonaName | None, history: list[dict]) -> Route:
    previous = Route((), "")
    if REVISION.search(query.lower()) or FOLLOWUP.search(query) or RECALL.search(query):
        for item in history:
            if item["role"] == "user":
                candidate = route_request(item["content"], previous)
                if candidate.agents:
                    previous = candidate
            elif item.get("agents"):
                previous = Route(tuple(item["agents"]), previous.search_query)
    route = route_request(query, previous)
    agents = route.agents or (("nutri",) if PROFILE_QUERY.search(query) else ())
    if BENCH_PRESS.search(query) and len(agents) <= 1:
        agents = ("trainer",)
    elif persona in ("trainer", "nutri"):
        if len(agents) == 2:
            agents = (persona, "nutri" if persona == "trainer" else "trainer")
        else:
            agents = (persona,)
    search_query = route.search_query
    if WEIGHT_GOAL.search(search_query):
        search_query += " масса тела индекс массы тела"
    return Route(agents, search_query)
