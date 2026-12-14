# -*- coding: utf-8 -*-
"""
parse_table.py — построчная нарезка таблицы калорийности.
Читает data/docs/tabliza_kaloriinosti.pdf и создаёт
data/chunks/kaloriinost_chunks.jsonl: один продукт — один чанк.

Запуск:  python parse_table.py
"""
import json, os, re, sys
import pymupdf

# Windows-консоль по умолчанию cp1252 — принудительно включаем UTF-8.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PDF_PATH = os.path.join(BASE_DIR, "data", "docs", "tabliza_kaloriinosti.pdf")
OUT_PATH = os.path.join(BASE_DIR, "data", "chunks", "kaloriinost_chunks.jsonl")

CATEGORIES = [
    "Хлебобулочные изделия, мука, крупы, бобовые",
    "Молочные продукты",
    "Мясные продукты, птица",
    "Колбасные изделия, мясные консервы",
    "Рыба и морепродукты",
    "Яйцепродукты",
    "Масла, жиры и жировые продукты",
    "Овощи, картофель, зелень, грибы, овощные консервы",
    "Фрукты, ягоды, бахчевые",
    "Орехи, семена, сухофрукты",
    "Сахар, сладкое и кондитерские изделия",
    "Соки, напитки безалкогольные",
    "Напитки алкогольные",
]

TABLE_SOURCE = "Таблица калорийности и пищевой ценности продуктов (на 100 г)"


def is_number_token(s):
    return bool(re.fullmatch(r"[\d.,\-\s<]+", s)) and bool(re.search(r"\d", s))


def main():
    if not os.path.isfile(PDF_PATH):
        print("Не найден файл:", PDF_PATH)
        return
    with pymupdf.open(PDF_PATH) as doc:
        page_lines = [
            (number, line.strip())
            for number, page in enumerate(doc, start=1)
            for line in page.get_text("text").split("\n")
            if line.strip()
        ]
    lines = [line for _, line in page_lines]

    products, cat, i = [], None, 0
    while i < len(lines):
        l = lines[i]
        if l in CATEGORIES:
            cat = l
            i += 1
            continue
        if l.startswith("Таблица") or l.startswith("Калорийность") or l.startswith("Категории"):
            i += 1
            continue
        if not is_number_token(l) and cat:
            if i + 4 <= len(lines) and all(is_number_token(x) for x in lines[i + 1:i + 5]):
                b, f_, u, e = lines[i + 1:i + 5]
                first_page, last_page = page_lines[i][0], page_lines[i + 4][0]
                pages = str(first_page) if first_page == last_page else f"{first_page}-{last_page}"
                products.append({"name": l, "cat": cat, "b": b, "f": f_, "u": u, "e": e,
                                 "pages": pages})
                i += 5
                continue
        i += 1

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        for idx, p in enumerate(products):
            body = (p["name"] + " — на 100 г: белки " + p["b"] + " г, жиры " + p["f"]
                    + " г, углеводы " + p["u"] + " г, энергия " + p["e"] + " ккал.")
            prefix = "[" + TABLE_SOURCE + ", категория: " + p["cat"] + "]"
            rec = {"id": "kaloriinost::" + str(idx),
                   "source": TABLE_SOURCE,
                   "pages": p["pages"],
                   "category": p["cat"],
                   "topic": "nutrition",
                   "audience": "general",
                   "source_type": "reference",
                   "text": prefix + "\n" + body}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print("Продуктов:", len(products), "->", OUT_PATH)


if __name__ == "__main__":
    main()
