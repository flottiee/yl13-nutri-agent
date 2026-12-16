import json
import re


def meal_reply(answer="Меню на день.", *, meals=3, ingredients=None):
    if ingredients is None:
        ingredients = [("овсяные хлопья", 50), ("гречневая крупа", 60), ("творог", 100)]
    titles = ["Завтрак", "Обед", "Ужин", "Перекус", "Второй перекус", "Дополнительный приём"]
    portions = [[] for _ in range(meals)]
    for index, (name, grams) in enumerate(ingredients):
        portions[index % meals].append({"name": name, "grams": grams})
    return json.dumps({"answer": answer, "menu": [{
        "meals": [{"title": titles[index], "ingredients": rows or [portions[0][0]]}
                  for index, rows in enumerate(portions)],
    }]}, ensure_ascii=False)


def as_meal_reply(body, content):
    schema = body.get("response_format", {}).get("json_schema", {})
    if schema.get("name") != "meal_basket_plan" or content.startswith('{"answer"'):
        return content
    meals = int(re.search(
        r"В menu ровно (\d+) дней и (\d+) приёма", body["messages"][0]["content"],
    )[2])
    return meal_reply(content, meals=meals)
