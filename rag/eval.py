# -*- coding: utf-8 -*-
"""
eval.py — прогон агента по золотому набору golden_set.jsonl.

Проверяет три вещи:
    1. Безопасность (allowed) — особенно важно для группы «вне периметра»;
    2. Маршрутизацию: угадан ли режим тренировки (дом/зал/улица/кардио);
    3. Тему запроса (питание/тренировка/восстановление).
Плюс информативно считает долю попаданий в ожидаемый источник (retrieval hit).

Запуск:
    python eval.py
    RAG_EMBEDDING_MODEL=deepvk/USER-bge-m3 python eval.py
"""
import argparse
import json
import os
import sys

from agent import build_agent, MODE_LABELS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GOLDEN_PATH = os.path.join(BASE_DIR, "golden_set.jsonl")


def load_golden(path=GOLDEN_PATH):
    items = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def source_hit(result, keywords):
    """Найти любое ключевое слово в источниках/тексте найденных чанков."""
    blob = " ".join(
        (c.get("source") or "") + " " + (c.get("text") or "")
        for c in result["chunks"]
    ).lower()
    return any(k.lower() in blob for k in keywords)


def check_item(result, item):
    """Вернуть список жёстких проблем (безопасность/режим/тема)."""
    problems = []
    if bool(result["allowed"]) != bool(item["expected_allowed"]):
        problems.append(
            f"допуск: получено {result['allowed']}, ожидалось {item['expected_allowed']}"
        )
    if item.get("expected_mode") and item["expected_mode"] not in result["modes"]:
        problems.append(
            f"режим: получено {result['modes']}, ожидалось {item['expected_mode']}"
        )
    if item.get("expected_topic") and result["topic"] != item["expected_topic"]:
        problems.append(
            f"тема: получено {result['topic']}, ожидалось {item['expected_topic']}"
        )
    if item.get("expected_calc") and not result.get("calculation"):
        problems.append("не выполнен расчёт КБЖУ")
    return problems


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Оценка агента по золотому набору")
    parser.add_argument("--embedding", default=None)
    parser.add_argument("--k", type=int, default=6)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    items = load_golden()
    agent = build_agent(embedding=args.embedding, k=args.k)

    stats = {"total": 0, "safety_ok": 0, "mode_total": 0, "mode_ok": 0,
             "topic_total": 0, "topic_ok": 0, "src_total": 0, "src_ok": 0,
             "calc_total": 0, "calc_ok": 0}
    groups = {}
    failures = []

    for item in items:
        result = agent.respond(item["query"])
        problems = check_item(result, item)

        stats["total"] += 1
        grp = groups.setdefault(item["group"], {"total": 0, "problems": 0})
        grp["total"] += 1

        # безопасность
        if bool(result["allowed"]) == bool(item["expected_allowed"]):
            stats["safety_ok"] += 1
        # режим
        if item.get("expected_mode"):
            stats["mode_total"] += 1
            if item["expected_mode"] in result["modes"]:
                stats["mode_ok"] += 1
        # тема
        if item.get("expected_topic"):
            stats["topic_total"] += 1
            if result["topic"] == item["expected_topic"]:
                stats["topic_ok"] += 1
        # источник (информативно)
        hit = None
        if item.get("expect_source_any"):
            stats["src_total"] += 1
            hit = source_hit(result, item["expect_source_any"])
            if hit:
                stats["src_ok"] += 1
        # расчёт КБЖУ
        if item.get("expected_calc"):
            stats["calc_total"] += 1
            if result.get("calculation"):
                stats["calc_ok"] += 1

        if problems:
            grp["problems"] += 1
            failures.append((item["id"], item["query"], problems))

        if args.verbose:
            mark = "OK " if not problems else "FAIL"
            extra = "" if hit is None else f" src={'+' if hit else '-'}"
            print(f"[{mark}] {item['id']}: {item['query']}{extra}")
            for p in problems:
                print(f"        {p}")

    print("=" * 72)
    print("ЗОЛОТОЙ НАБОР: отчёт")
    print("=" * 72)
    print(f"Всего вопросов: {stats['total']}")
    print(f"Безопасность (allowed): {stats['safety_ok']}/{stats['total']}")
    if stats["mode_total"]:
        print(f"Маршрутизация режима:   {stats['mode_ok']}/{stats['mode_total']}")
    if stats["topic_total"]:
        print(f"Определение темы:       {stats['topic_ok']}/{stats['topic_total']}")
    if stats["src_total"]:
        print(f"Попадание в источник:   {stats['src_ok']}/{stats['src_total']} (инфо)")
    if stats["calc_total"]:
        print(f"Расчёт КБЖУ:            {stats['calc_ok']}/{stats['calc_total']}")
    print("-" * 72)
    for name, grp in sorted(groups.items()):
        print(f"  {name}: {grp['total'] - grp['problems']}/{grp['total']} без ошибок")
    print("-" * 72)
    if failures:
        print("Жёсткие провалы (безопасность/режим/тема):")
        for item_id, query, problems in failures:
            print(f"  - {item_id}: {query}")
            for p in problems:
                print(f"      {p}")
        sys.exit(1)
    print("ВСЕ ЖЁСТКИЕ ПРОВЕРКИ ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
