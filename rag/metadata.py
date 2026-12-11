# -*- coding: utf-8 -*-
"""
metadata.py — вешает карточку meta на каждый чанк.

Работает поверх того, что уже лежит в data/chunks/*.jsonl (результат
шагов 1–2: ingest.py + parse_table.py). Карточка нужна в трёх местах:
буст режима при поиске, сноски [Название, стр. N] и отладка.

Имена jsonl-файлов и PDF иногда не совпадают (таблица калорийности и
отдельная выжимка главы 22 «Нутрициологии») — это решается маппингом
JSONL_TO_DOC ниже. Документы, для которых нет описания в config.py,
пропускаются с предупреждением (а не роняют пайплайн).

Запуск:
    python metadata.py
Пишет обогащённые чанки в data/chunks_meta.jsonl, печатает 5 случайных
чанков с карточкой и статистику «чанки / страницы» по документам.
"""
import json
import os
import random
import re
import sys
from collections import Counter

from config import DOCS

# Windows-консоль по умолчанию cp1252 — принудительно включаем UTF-8.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CHUNKS_DIR = os.path.join(BASE_DIR, "data", "chunks")
OUT_PATH = os.path.join(BASE_DIR, "data", "chunks_meta.jsonl")

# jsonl-файлы, чьё имя не совпадает с именем PDF-документа.
JSONL_TO_DOC = {
    "kaloriinost_chunks.jsonl": "tabliza_kaloriinosti.pdf",
    "nutri_glava_22_sport.jsonl": "1762414686_Nutritciologiia_Polnoe_rukovodstvo.pdf",
}

# Файлы, в которых аудиторию "athlete" проставляет ingest.py (глава 22
# «Нутрициологии» — питание спортсменов). Во всех прочих аудиторию задаёт
# config.py: застарелое поле audience в jsonl не должно перекрывать карту
# документов (иначе, например, recovery-документ навсегда останется athlete
# и будет отсечён фильтром audience=general при поиске).
INGEST_AUDIENCE_FILES = {"nutri_glava_22_sport.jsonl"}


def doc_key_for(jsonl_name):
    """Имя PDF-документа для jsonl-файла с чанками."""
    return JSONL_TO_DOC.get(jsonl_name, os.path.splitext(jsonl_name)[0] + ".pdf")


def first_page(pages):
    """'1' -> 1, '3-5' -> 3, '1,2' -> 1, '-' -> None."""
    match = re.search(r"\d+", str(pages or ""))
    return int(match.group()) if match else None


def load_chunks_by_doc():
    """Читает все data/chunks/*.jsonl -> {имя_jsonl: [chunk, ...]}."""
    result = {}
    if not os.path.isdir(CHUNKS_DIR):
        return result
    for name in sorted(os.listdir(CHUNKS_DIR)):
        if not name.endswith(".jsonl"):
            continue
        path = os.path.join(CHUNKS_DIR, name)
        chunks = []
        with open(path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    chunks.append(json.loads(line))
        result[name] = chunks
    return result


def build_metadata(chunks_by_doc, *, strict=False):
    """chunks_by_doc: {имя_jsonl: [chunk, ...]} -> (чанки с meta, пропущенные).

    strict=True — документ без описания в config.py считается ошибкой.
    """
    result, skipped = [], []
    for jsonl_name, chunks in chunks_by_doc.items():
        doc_file = doc_key_for(jsonl_name)
        info = DOCS.get(doc_file)
        if info is None:
            if strict:
                raise ValueError(
                    f"Нет описания для файла: {doc_file} (jsonl: {jsonl_name})"
                )
            skipped.append(jsonl_name)
            continue
        # Аудиторию "athlete", проставленную ingest.py (глава 22), сохраняем;
        # для остальных файлов источник правды — config.py.
        keep_ingest_audience = jsonl_name in INGEST_AUDIENCE_FILES
        for chunk in chunks:
            section = chunk.get("chapter") or chunk.get("category") or ""
            # Маршрутные поля чанка берём из единой карты config.DOCS
            # (config — источник правды; перекрывает старые значения в jsonl).
            chunk["topic"] = info["topic"]
            if info.get("activity") is not None:
                chunk["activity"] = info["activity"]
            else:
                chunk.pop("activity", None)
            if not (keep_ingest_audience and chunk.get("audience") == "athlete"):
                chunk["audience"] = info["audience"]
            if info.get("source_type"):
                chunk["source_type"] = info["source_type"]
            else:
                chunk.pop("source_type", None)
            chunk["meta"] = {
                "doc_title": info["title"],
                "doc_file": doc_file,
                "page": first_page(chunk.get("pages")),
                "section": section,
                "mode": info["mode"],
                "priority": info["priority"],
                "is_table": bool(info.get("is_table", False)),
            }
            result.append(chunk)
    return result, skipped


def print_sample(chunks, n=5):
    print("=== 5 случайных чанков ===")
    random.seed(42)
    for chunk in random.sample(chunks, min(n, len(chunks))):
        text = chunk["text"][:200].replace("\n", " ")
        print(f"• {text}")
        print(f"  meta: {chunk['meta']}")
    print()


def print_stats(chunks):
    counts, pages = Counter(), {}
    for chunk in chunks:
        doc = chunk["meta"]["doc_file"]
        counts[doc] += 1
        pages[doc] = max(pages.get(doc, 0), chunk["meta"]["page"] or 0)
    print("=== Статистика по документам ===")
    for doc, n in counts.most_common():
        print(f"{doc}: {n} чанков, {pages[doc]} стр.")
    print("Всего чанков:", sum(counts.values()))
    print("Всего страниц:", sum(pages.values()))
    print()


def main():
    chunks_by_doc = load_chunks_by_doc()
    if not chunks_by_doc:
        print("Нет чанков в", CHUNKS_DIR)
        return
    enriched, skipped = build_metadata(chunks_by_doc)
    if skipped:
        print("Пропущены (нет описания в config.py):")
        for name in skipped:
            print("  -", name)
        print()
    print_sample(enriched)
    print_stats(enriched)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        for chunk in enriched:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    print("Сохранено:", OUT_PATH, f"({len(enriched)} чанков)")


if __name__ == "__main__":
    main()
