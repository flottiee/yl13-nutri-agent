# -*- coding: utf-8 -*-
"""
tools.py — инструменты агента-нутрициолога.

NutritionCalculator / parse_and_calc — детерминированный расчёт КБЖУ,
базового метаболизма (BMR), суточной калорийности (TDEE), норм белка, воды
и клетчатки. Считается по формуле Миффлина–Сан Жеора. Это НЕ медицинская
рекомендация — общий ориентир для здоровых взрослых.
"""
import re

# ---------------------------------------------------------------------------
# Расчёт КБЖУ и метаболизма
# ---------------------------------------------------------------------------
class NutritionCalculator:
    """Расчёты по формулам Миффлина–Сан Жеора (ориентир для здоровых взрослых)."""

    ACTIVITY_FACTORS = {"low": 1.375, "mid": 1.55, "high": 1.725}
    GOAL_FACTORS = {"loss": 0.8, "keep": 1.0, "gain": 1.15}
    PROTEIN_PER_KG = {"loss": 1.8, "keep": 1.6, "gain": 1.8}
    FAT_PER_KG = 0.9
    WATER_ML_PER_KG = 30

    def bmr(self, sex, weight, height, age):
        """Базовый метаболизм (ккал/сут), формула Миффлина–Сан Жеора."""
        base = 10 * weight + 6.25 * height - 5 * age
        return base + (5 if sex == "m" else -161)

    def water_ml(self, weight):
        return round(weight * self.WATER_ML_PER_KG)

    def fiber_g(self, sex):
        return 30 if sex == "m" else 25

    def protein_g(self, weight, goal):
        return round(weight * self.PROTEIN_PER_KG.get(goal, 1.6))


def parse_params(text):
    """Вытащить из текста вес/рост/возраст/пол/цель/активность."""
    t = (text or "").lower().replace(",", ".")
    params = {}
    match = re.search(r"(\d{2,3})\s*кг", t)
    if match:
        params["weight"] = int(match.group(1))
    match = re.search(r"(\d{3})\s*см", t)
    if match:
        params["height"] = int(match.group(1))
    match = re.search(r"(\d{1,2})\s*(?:лет|год|года)", t)
    if match:
        params["age"] = int(match.group(1))
    # Пол ловим по нескольким словоформам: «мужчина/мужчине/мужчину»,
    # «мужской/мужского», «парень/парня» — иначе BMR считается по женской
    # формуле для мужского запроса в родительном падеже.
    if re.search(r"\bмужчин|\bмужско|\bмужчину|\bпарн", t):
        params["sex"] = "m"
    elif re.search(r"\bженщин|\bженско|\bдевушк|\bжен[ауы]\b", t):
        params["sex"] = "f"
    if "похуд" in t or "снижен" in t:
        params["goal"] = "loss"
    elif "набор" in t or "масс" in t or "набрать" in t:
        params["goal"] = "gain"
    else:
        params["goal"] = "keep"
    if "интенсив" in t or "высок" in t:
        params["activity"] = "high"
    elif "сидяч" in t or "низк" in t:
        params["activity"] = "low"
    else:
        params["activity"] = "mid"
    return params


def calc_kbju(params):
    """Полный расчёт КБЖУ по распознанным параметрам."""
    calc = NutritionCalculator()
    weight = params.get("weight")
    height = params.get("height")
    age = params.get("age")
    sex = params.get("sex", "f")
    goal = params.get("goal", "keep")
    activity = params.get("activity", "mid")

    bmr = tdee = None
    if weight and height and age:
        bmr = round(calc.bmr(sex, weight, height, age))
        tdee = round(bmr * calc.ACTIVITY_FACTORS[activity])
    elif weight:
        tdee = round(weight * 33)  # грубая оценка без роста/возраста

    calories = round(tdee * calc.GOAL_FACTORS[goal]) if tdee else None
    protein = round(weight * calc.PROTEIN_PER_KG[goal]) if weight else None
    fat = round(weight * calc.FAT_PER_KG) if weight else None
    carbs = None
    if calories and protein is not None and fat is not None:
        carbs = max(0, round((calories - protein * 4 - fat * 9) / 4))

    return {
        "kind": "kbju", "formula": "Миффлина–Сан Жеора",
        "bmr": bmr, "tdee": tdee, "calories": calories,
        "protein_g": protein, "fat_g": fat, "carbs_g": carbs,
        "water_ml": calc.water_ml(weight) if weight else None,
        "params": params,
    }


def parse_and_calc(query):
    """Распознать расчётный запрос и посчитать. Вернуть dict или None."""
    q = (query or "").lower()
    calc = NutritionCalculator()
    wants = any(k in q for k in (
        "кбжу", "калори", "метаболизм", "бмр", "bmr", "белк", "жир",
        "углевод", "воды", "пить", "клетчатк", "рацион", "похуд", "масс",
    ))
    if not wants:
        return None
    params = parse_params(q)

    if "клетчатк" in q:
        return {"kind": "fiber", "fiber_g": calc.fiber_g(params.get("sex", "f")),
                "params": params}
    if "вод" in q and ("пить" in q or "воды" in q):
        if params.get("weight"):
            return {"kind": "water", "water_ml": calc.water_ml(params["weight"]),
                    "params": params}
    # Полный расчёт КБЖУ важнее частных норм: в запросе «рассчитай КБЖУ и
    # норму белка ...» нужны все показатели, а не только белок. calc_kbju
    # уже включает protein_g/fat_g/carbs_g/water_ml.
    if params.get("weight") and any(k in q for k in ("кбжу", "калори",
                                                    "метаболизм", "бмр", "bmr")):
        return calc_kbju(params)
    if "белк" in q:
        if params.get("weight"):
            return {"kind": "protein",
                    "protein_g": calc.protein_g(params["weight"],
                                                params.get("goal", "keep")),
                    "params": params}
        return {"kind": "protein_norm", "protein_per_kg": "1.6–1.8",
                "params": params}
    return None

