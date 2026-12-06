# -*- coding: utf-8 -*-
"""
benchmark.py — оценка качества поиска на золотом наборе (Recall@k, MRR).

Релевантность считается на уровне документа: найденный чанк релевантен, если
его источник (название документа) содержит одно из эталонных ключевых слов
вопроса (поле expect_source_any в golden_set.jsonl). Маршрутизация берётся из
золотого набора (expected_mode/expected_topic) — так измеряем именно поиск.

Запуск:
    python benchmark.py
    python benchmark.py --models hashing,intfloat/multilingual-e5-small
"""
import argparse
import json
import os
import sys
import time

try:
    from embeddings import get_encoder
    from search import Retriever
except ImportError:  # импорт как пакета
    from .embeddings import get_encoder
    from .search import Retriever

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GOLDEN_PATH = os.path.join(BASE_DIR, "golden_set.jsonl")
RESULTS_PATH = os.path.join(BASE_DIR, "data", "benchmark_results.json")

DEFAULT_MODELS = [
    "hashing",
    "cointegrated/rubert-tiny2",
    "intfloat/multilingual-e5-small",
]
K_LIST = (1, 3, 5, 10)


def load_queries(path=GOLDEN_PATH):
    items = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return [it for it in items if it.get("expect_source_any")]


def is_relevant(chunk, gold):
    source = (chunk.get("source") or "").lower()
    return any(keyword.lower() in source for keyword in gold)


def evaluate(retriever, queries, k_list=K_LIST, verbose=False):
    hits = {k: 0 for k in k_list}
    rr_sum, n = 0.0, 0
    k_max = max(k_list)
    for item in queries:
        results = retriever.search(
            item["query"], mode=item.get("expected_mode"),
            topic=item.get("expected_topic"), k=k_max,
        )
        gold = item["expect_source_any"]
        n += 1
        first = None
        for rank, chunk in enumerate(results, 1):
            if is_relevant(chunk, gold):
                first = rank
                break
        for k in k_list:
            if first is not None and first <= k:
                hits[k] += 1
        if first is not None:
            rr_sum += 1.0 / first
        elif verbose:
            print("  MISS:", item["id"], "|", item["query"])
    recall = {k: (hits[k] / n if n else 0.0) for k in k_list}
    mrr = (rr_sum / n) if n else 0.0
    return recall, mrr


def format_metrics(recall, mrr, k_list):
    parts = [f"R@{k} {recall[k]:.3f}" for k in k_list]
    parts.append(f"MRR {mrr:.3f}")
    return " | ".join(parts)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Бенчмарк поиска (Recall@k, MRR)")
    parser.add_argument("--models", default="",
                        help="список моделей через запятую (по умолчанию набор)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    queries = load_queries()
    models = ([m.strip() for m in args.models.split(",") if m.strip()]
              or DEFAULT_MODELS)
    print("=" * 78)
    print(f"БЕНЧМАРК ПОИСКА | вопросов с эталоном: {len(queries)}")
    print("=" * 78)

    report = {"queries": len(queries), "k_list": list(K_LIST), "models": {}}
    print(f"{'модель':38} метрики")
    print("-" * 78)

    for spec in models:
        try:
            retriever = Retriever(encoder=get_encoder(spec))
        except Exception as exc:
            print(f"{spec:38} ПРОПУЩЕНО: {exc}")
            continue
        started = time.time()
        recall, mrr = evaluate(retriever, queries, verbose=args.verbose)
        line = f"{spec:38} {format_metrics(recall, mrr, K_LIST)}"
        entry = {f"R@{k}": recall[k] for k in K_LIST}
        entry["mrr"] = mrr
        print(line)
        entry["seconds"] = round(time.time() - started, 1)
        report["models"][spec] = entry

    print("-" * 78)
    os.makedirs(os.path.dirname(RESULTS_PATH), exist_ok=True)
    with open(RESULTS_PATH, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print("Результаты сохранены:", RESULTS_PATH)


if __name__ == "__main__":
    main()
