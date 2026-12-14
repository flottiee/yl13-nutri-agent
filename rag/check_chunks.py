# -*- coding: utf-8 -*-
"""
check_chunks.py — проверка чанков по каждой книге.

Сверяет исходные PDF в data/docs/ с нарезанными чанками в data/chunks/:
- для каждого PDF находит ожидаемый *.jsonl;
- проверяет целостность каждой записи (валидный JSON, обязательные поля,
  непустой текст, корректный префикс-ссылка на источник, уникальность id);
- ищет «осиротевшие» jsonl без PDF и PDF без чанков;
- печатает итоговый отчёт по каждой книге.

Ошибки — жёсткие нарушения (чанк нельзя безопасно использовать).
Предупреждения — мягкие сигналы качества (например, слишком крупный чанк).

Запуск:  python check_chunks.py
"""

import json
import os
import re
import sys

# Windows-консоль по умолчанию cp1252 — принудительно включаем UTF-8,
# иначе русский текст в print() падает с UnicodeEncodeError.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(BASE_DIR, "data", "docs")
CHUNKS_DIR = os.path.join(BASE_DIR, "data", "chunks")

# PDF -> имя jsonl, если оно отличается от «одноимённого» (stem.jsonl).
SPECIAL_MAP = {
    "tabliza_kaloriinosti.pdf": "kaloriinost_chunks.jsonl",
}

# Дополнительные jsonl, которые не соответствуют отдельному PDF.
EXTRA_CHUNKS = {
    "nutri_glava_22_sport.jsonl": "1762414686_Nutritciologiia_Polnoe_rukovodstvo.pdf",
}

# Ожидаемый префикс id, если он отличается от имени файла.
SPECIAL_ID_PREFIX = {
    "kaloriinost_chunks.jsonl": "kaloriinost",
}

REQUIRED_FIELDS = ("id", "source", "pages", "text")
MIN_TEXT_LEN = 30     # чанк короче — подозрение на мусор
SOFT_MAX_CHARS = 1500  # чанк длиннее — превышает целевой размер (warning)
PAGES_RE = re.compile(r"^(\d+(-\d+)?)(,\s*\d+(-\d+)?)*$|^-$")


def load_jsonl(path):
    """Возвращает (records, errors). Строка без валидного JSON — в errors."""
    records, errors = [], []
    with open(path, encoding="utf-8-sig") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                errors.append((line_no, "пустая строка"))
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                errors.append((line_no, "невалидный JSON: " + str(exc)))
    return records, errors


def check_records(expected_prefix, records):
    """Проверяет записи. Возвращает (problems, warnings)."""
    problems, warnings = [], []
    seen_ids = set()
    for i, rec in enumerate(records, start=1):
        missing = [f for f in REQUIRED_FIELDS if not rec.get(f)]
        if missing:
            problems.append(f"запись #{i}: нет полей {missing}")
            continue

        rid = str(rec["id"])
        if rid in seen_ids:
            problems.append(f"запись #{i}: дубликат id {rid!r}")
        seen_ids.add(rid)

        if not rid.startswith(expected_prefix + "::"):
            warnings.append(
                f"запись #{i}: id {rid!r} не начинается с {expected_prefix + '::'!r}"
            )

        text = rec["text"]
        if not text.startswith("["):
            problems.append(f"запись #{i}: текст без префикса-ссылки [..]")
        if len(text) < MIN_TEXT_LEN:
            problems.append(f"запись #{i}: слишком короткий текст ({len(text)} симв.)")
        elif len(text) > SOFT_MAX_CHARS:
            warnings.append(
                f"запись #{i}: крупный чанк ({len(text)} симв. > {SOFT_MAX_CHARS})"
            )

        pages = str(rec["pages"])
        if not PAGES_RE.match(pages):
            problems.append(f"запись #{i}: странные pages={pages!r}")
        elif expected_prefix == "kaloriinost" and pages == "-":
            problems.append(f"запись #{i}: нет страницы таблицы калорийности")

        source = str(rec["source"])
        if source[:20] not in text:
            warnings.append(f"запись #{i}: source не найден в тексте-префиксе")
    return problems, warnings


def main():
    if not os.path.isdir(DOCS_DIR) or not os.path.isdir(CHUNKS_DIR):
        print("Не найдены папки:", DOCS_DIR, "или", CHUNKS_DIR)
        return

    pdfs = sorted(f for f in os.listdir(DOCS_DIR) if f.lower().endswith(".pdf"))
    jsonls = sorted(f for f in os.listdir(CHUNKS_DIR) if f.lower().endswith(".jsonl"))

    expected = {}  # jsonl -> pdf
    for pdf in pdfs:
        jsonl = SPECIAL_MAP.get(pdf, os.path.splitext(pdf)[0] + ".jsonl")
        expected[jsonl] = pdf
    for jsonl, pdf in EXTRA_CHUNKS.items():
        expected[jsonl] = pdf

    print("=" * 70)
    print("ПРОВЕРКА ЧАНКОВ ПО КНИГАМ")
    print("=" * 70)
    print(f"PDF в data/docs: {len(pdfs)} | jsonl в data/chunks: {len(jsonls)}")
    print()

    total_chunks = 0
    total_problems = 0
    total_warnings = 0
    used_jsonls = set()

    for jsonl in sorted(expected):
        pdf = expected[jsonl]
        path = os.path.join(CHUNKS_DIR, jsonl)
        used_jsonls.add(jsonl)
        print(f"• {pdf}")
        print(f"  -> {jsonl}")

        if not os.path.isfile(path):
            print("  ОШИБКА: файл чанков не найден\n")
            total_problems += 1
            continue

        records, errors = load_jsonl(path)
        stem = os.path.splitext(jsonl)[0]
        prefix = SPECIAL_ID_PREFIX.get(jsonl, stem)
        problems = [f"строка {ln}: {msg}" for ln, msg in errors]
        rec_problems, warnings = check_records(prefix, records)
        problems += rec_problems

        total_chunks += len(records)
        total_problems += len(problems)
        total_warnings += len(warnings)

        status = "OK" if not problems else f"ПРОБЛЕМ: {len(problems)}"
        if warnings:
            status += f", предупр.: {len(warnings)}"
        print(f"  чанков: {len(records)}  [{status}]")
        if records:
            sizes = [len(r.get("text", "")) for r in records]
            no_pages = sum(1 for r in records if str(r.get("pages")) == "-")
            print(
                f"  размер текста: min {min(sizes)}, avg {sum(sizes) // len(sizes)}, "
                f"max {max(sizes)}"
            )
            if no_pages:
                print(f"  без номера страницы (pages='-'): {no_pages}")
        for p in problems[:10]:
            print(f"    - {p}")
        if len(problems) > 10:
            print(f"    ... и ещё {len(problems) - 10} ошибок")
        for w in warnings[:10]:
            print(f"    ! {w}")
        if len(warnings) > 10:
            print(f"    ... и ещё {len(warnings) - 10} предупреждений")
        print()

    orphan = [j for j in jsonls if j not in used_jsonls]
    if orphan:
        print("jsonl без соответствующего PDF:")
        for j in orphan:
            print("  -", j)
        print()

    print("=" * 70)
    print(
        f"ИТОГО чанков: {total_chunks} | ошибок: {total_problems} "
        f"| предупреждений: {total_warnings}"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()
