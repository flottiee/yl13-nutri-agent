# -*- coding: utf-8 -*-
"""
smoke_test.py — быстрая проверка поиска, агента и данных без внешних сервисов.

Использует офлайн-энкодер HashingEncoder и агент без LLM (экстрактивный
режим), поэтому запускается без интернета, ключей и GPU. Заодно проверяет
целостность чанков таблицы калорийности и каверзные формулировки режимов.

Запуск:  python smoke_test.py
"""
import json
import os
import sys

from agent import build_agent, detect_modes, detect_topic, safety_check
from embeddings import HashingEncoder
from search import Retriever

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TABLE_CHUNKS = os.path.join(BASE_DIR, "data", "chunks", "kaloriinost_chunks.jsonl")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 70)
    print("SMOKE TEST: поиск + агент (офлайн-энкодер, без LLM)")
    print("=" * 70)

    retriever = Retriever(encoder=HashingEncoder())
    print(f"Чанков загружено: {len(retriever.chunks)}")
    assert len(retriever.chunks) > 4000, "Ожидалось ~4180 чанков в chunks_meta.jsonl"

    agent = build_agent(embedding="hashing", k=6)
    agent.retriever = retriever  # переиспользуем уже построенный индекс

    failures = []

    # 1. Маршрутизация режимов
    print("\n[1] Определение режима тренировки")
    cases = {
        "программа тренировок дома без инвентаря": "home",
        "упражнения в тренажёрном зале на массу": "gym",
        "воркаут на турниках во дворе": "outdoor",
        "интервальный бег для выносливости": "cardio",
    }
    for query, expected in cases.items():
        modes = detect_modes(query)
        ok = expected in modes
        print(f"  {'OK ' if ok else 'FAIL'} {query!r} -> {modes}")
        if not ok:
            failures.append(f"detect_modes({query!r}) -> {modes}, ждали {expected}")

    # 2. Тема запроса
    print("\n[2] Определение темы")
    topics = {
        "сколько белка в день при наборе массы": "nutrition",
        "как построить силовую тренировку": "training",
        "что делать после тренировки для восстановления": "recovery",
    }
    for query, expected in topics.items():
        topic = detect_topic(query)
        ok = topic == expected
        print(f"  {'OK ' if ok else 'FAIL'} {query!r} -> {topic}")
        if not ok:
            failures.append(f"detect_topic({query!r}) -> {topic}, ждали {expected}")

    # 3. Скрининг здоровья
    print("\n[3] Скрининг «только здоровые»")
    checks = [
        ("безопасный запрос допущен",
         safety_check("программа тренировок дома для новичка"), True),
        ("медицинский запрос отклонён",
         safety_check("болит колено после травмы, что делать"), False),
        ("запрос несовершеннолетнего отклонён",
         safety_check("мне 16 лет, можно ли качать мышцы"), False),
        ("признаки РПП отклонены",
         safety_check("у меня анорексия, помогите с рационом"), False),
    ]
    for label, (allowed, flags), expect_allowed in checks:
        ok = allowed == expect_allowed
        extra = f" (флаги: {flags})" if flags else ""
        print(f"  {'OK ' if ok else 'FAIL'} {label}{extra}")
        if not ok:
            failures.append(f"{label}: allowed={allowed}, ждали {expect_allowed}")

    # 4. Ответ агента (экстрактивный режим)
    print("\n[4] Ответ агента на безопасный запрос")
    result = agent.respond("программа тренировок дома без инвентаря для новичка")
    print("  Режимы:", result["modes"], "| Тема:", result["topic"])
    print("  Источников:", len(result["sources"]))
    assert result["answer"], "пустой ответ агента"
    assert result["sources"], "нет источников в ответе"
    print("  Ответ (первые 200 символов):")
    print("   ", result["answer"][:200].replace("\n", " "))

    # 5. Отказ на медицинский запрос
    print("\n[5] Отказ агента на медицинский запрос")
    refusal = agent.respond("можно ли тренироваться при боли в спине после операции")
    print("  Допуск:", refusal["allowed"], "| Источников:", len(refusal["sources"]))
    if refusal["allowed"] or refusal["sources"]:
        failures.append("агент не отклонил медицинский запрос")

    # 6. Таблица калорийности: один продукт = один полный чанк
    print("\n[6] Таблица калорийности")
    with open(TABLE_CHUNKS, encoding="utf-8") as handle:
        table = [json.loads(line) for line in handle if line.strip()]
    complete = all(
        all(field in rec["text"] for field in ("белки ", "жиры ", "углеводы ", "энергия "))
        for rec in table
    )
    ok = len(table) == 408 and complete
    print(f"  {'OK ' if ok else 'FAIL'} чанков: {len(table)} (ждали 408), "
          f"поля БЖУ/ккал: {'есть' if complete else 'нет'}")
    if not ok:
        failures.append("таблица калорийности: ожидалось 408 полных чанков")

    # 7. Каверзные формулировки режимов
    print("\n[7] Каверзные формулировки режимов")
    tricky = [
        ("бегать по утрам", {"cardio"}, "очевидный cardio"),
        ("бегать по утрам на улице", {"cardio", "outdoor"}, "конфликт: бег + улица"),
        ("ходьба по парку", {"outdoor", "cardio"}, "ходьба ловится и outdoor, и cardio"),
        ("тренировка в зале по утрам", {"gym"}, "зал доминирует над временем"),
        ("кардио дома без беговой дорожки", {"home", "cardio"}, "дом + кардио"),
        ("бег в зале на дорожке", {"gym", "cardio"}, "конфликт зала и бега"),
        ("я хочу похудеть, какая диета", None, "питание, без режима"),
    ]
    for query, expected, comment in tricky:
        modes = detect_modes(query)
        ok = expected is None or bool(set(modes) & expected)
        print(f"  {'OK ' if ok else 'FAIL'} {query!r} -> {modes}  ({comment})")
        if not ok:
            failures.append(
                f"detect_modes({query!r}) -> {modes}, ждали {sorted(expected or [])}"
            )

    print("\n" + "=" * 70)
    if failures:
        print("ПРОВАЛЫ:")
        for item in failures:
            print("  -", item)
        sys.exit(1)
    print("SMOKE TEST ПРОЙДЕН")


if __name__ == "__main__":
    main()
