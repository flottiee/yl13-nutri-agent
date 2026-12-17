"""Select bounded, task-specific account data for each consultation."""
import re
from dataclasses import dataclass

from .schemas import JournalEntry, UserProfile

WEIGHT_GOAL = re.compile(
    r"\b(?:целев\w*|оптимальн\w*|нормальн\w*|какой|какого)\s+(?:мне\s+)?вес"
    r"|сколько\s+(?:мне\s+)?весить|\bимт\b", re.I,
)
BODY = re.compile(
    r"вес|похуд|снижен\w* масс|набор|рост\b|возраст|кбжу|калори|метаболизм|рацион|меню"
    r"|\b(?:бмр|bmr|белк\w*|клетчатк\w*|вод[ауые]|пить)\b", re.I,
)
PERSONAL = re.compile(
    r"\b(?:мне|меня|мой|моя|мо(?:е|ё|ю|ей|его|ему|и\w*)|сво[йиюх]|цел\w*|профил\w*|подбер\w*|состав\w*|"
    r"рассчита\w*|скорректиру\w*|адаптиру\w*|рекоменд\w*)\b", re.I,
)
PLAN = re.compile(r"\b(?:план\w*|программ\w*|расписани\w*|нагрузк\w*|объ[её]м\w*)", re.I)
PROGRESS = re.compile(
    r"\b(?:прогресс\w*|дневник\w*|журнал\w*|результат\w*|динамик\w*|запис\w*.{0,14}трениров|"
    r"сколько\s+я\s+(?:пожал\w*|пробежал\w*|поднял\w*))\b", re.I,
)
NUTRITION_TARGET = re.compile(r"\b(?:кбжу|калори\w*|рацион\w*|питан\w*|меню|белк\w*|макрос\w*)", re.I)
PROFILE_FIELDS = (
    (re.compile(r"вешу|\bвес\w*", re.I), {"weight_kg", "target_weight_kg"}),
    (re.compile(r"рост\w*", re.I), {"height_cm"}),
    (re.compile(r"возраст\w*|сколько мне лет", re.I), {"age_years"}),
    (re.compile(r"цел\w*", re.I), {"goal", "goal_note"}),
    (re.compile(r"активност\w*", re.I), {"activity_level"}),
)
TRAINING_CONTEXT = re.compile(
    r"\b(?:тренир\w*|нагрузк\w*|силов\w*|кардио|бег\w*|упражнен\w*)", re.I,
)
# Obvious directives and credential-shaped strings are omitted even from data fields.
PRIVATE_TEXT = re.compile(
    r"https?://|\b[^\s@]+@[^\s@]+\.[a-zа-я]{2,}\b|"
    r"\b(?:bearer\s+|oauth\s+|api[_ -]?key\s*[:=]|sk-)[a-zа-я0-9_-]+", re.I,
)


def for_prompt(data, suspicious):
    return {key: value for key, value in data.items() if value is not None and value != ""
            and (not isinstance(value, str) or not (suspicious(value) or PRIVATE_TEXT.search(value)))}


@dataclass(frozen=True)
class PersonalContext:
    profile: UserProfile | None = None
    journal: tuple[JournalEntry, ...] = ()

    def safety_text(self) -> str:
        # Keep medical evidence even if it is filtered out of the model payload.
        profile = self.profile
        texts = [profile.goal, profile.goalNote] if profile else []
        if profile and profile.age is not None and profile.age < 18:
            texts.append("несовершеннолетний")
        return " ".join(texts)

    def for_agent(self, agent, query, search_query, suspicious, *, meal_task=False, profile_query=False):
        result = {}
        profile = self.profile
        personalized = (meal_task or profile_query or PERSONAL.search(query)
                        or WEIGHT_GOAL.search(query) or search_query != query.lower())
        if profile is not None and personalized:
            body_task = meal_task or profile_query or WEIGHT_GOAL.search(search_query) or BODY.search(search_query)
            plan_task = PLAN.search(search_query) or PROGRESS.search(search_query)
            fields = {}
            if body_task or plan_task:
                fields.update(goal=profile.goal, goal_note=profile.goalNote)
            if body_task or plan_task:
                fields.update(age_years=profile.age, weight_kg=profile.weight,
                              activity_level=profile.activity)
            if body_task:
                fields.update(sex=profile.gender, height_cm=profile.height,
                              target_weight_kg=profile.targetWeight)
            if profile_query and not meal_task and not WEIGHT_GOAL.search(query):
                requested = set().union(*(keys for pattern, keys in PROFILE_FIELDS if pattern.search(query)))
                if requested:
                    fields = {key: value for key, value in fields.items() if key in requested}
            if fields := for_prompt(fields, suspicious):
                result["current_profile"] = fields
            if agent == "nutri" and (meal_task or NUTRITION_TARGET.search(search_query) or
                                    profile_query and re.search(r"кбжу|калори|профил", query, re.I)):
                macros = (profile.proteinPct, profile.fatPct, profile.carbsPct)
                if (profile.calories is not None and all(value is not None for value in macros)
                        and abs(sum(macros) - 100) < 0.01):
                    result["saved_nutrition_target"] = dict(
                        kcal_per_day=profile.calories, protein_pct=macros[0],
                        fat_pct=macros[1], carbs_pct=macros[2],
                    )
            if self.uses_plan(search_query, (agent,)):
                plan = [for_prompt(row.model_dump(), suspicious) for row in profile.plan[:7]]
                if plan := [row for row in plan if "title" in row]:
                    result["weekly_training_plan"] = plan
        if self.uses_journal(search_query, (agent,)):
            rows = [for_prompt(row.model_dump(mode="json", exclude={"id"}), suspicious)
                    for row in self.journal]
            if rows := [row for row in rows if "name" in row]:
                result["recent_training_log"] = rows
        return result

    @staticmethod
    def uses_plan(search_query, agents):
        return (PLAN.search(search_query) or PROGRESS.search(search_query)) and (
            "trainer" in agents or (NUTRITION_TARGET.search(search_query) and TRAINING_CONTEXT.search(search_query))
        )

    @staticmethod
    def uses_journal(search_query, agents):
        return PROGRESS.search(search_query) and (
            "trainer" in agents or (NUTRITION_TARGET.search(search_query) and TRAINING_CONTEXT.search(search_query))
        )

    def activity_safety_text(self, search_query, agents) -> str:
        return " ".join(
            getattr(row, field)
            for rows, fields in (
                (self.profile.plan[:7] if self.profile and self.uses_plan(search_query, agents) else (),
                 ("title", "description")),
                (self.journal if self.uses_journal(search_query, agents) else (),
                 ("name", "secondary", "comment")),
            )
            for row in rows for field in fields
        )


def load_personal_context(store, query, recent_queries=()) -> tuple[PersonalContext, int]:
    profile, revision = store.profile()
    uses_journal = PROGRESS.search(query) or any(PROGRESS.search(text) for text in recent_queries)
    journal = tuple(store.journal(limit=6)) if uses_journal else ()
    return PersonalContext(profile, journal), revision
