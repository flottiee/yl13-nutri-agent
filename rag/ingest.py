# -*- coding: utf-8 -*-
"""
ingest.py — подготовка PDF к RAG.
Читает PDF из data/docs/, чистит текст, режет на чанки и сохраняет
в data/chunks/*.jsonl — готовые к векторизации.

Возможности:
- пути считаются от расположения этого файла (запуск из любой папки);
- файлы из IGNORE_FILES пропускаются (у них ручная нарезка);
- если чанки свежее PDF, документ пропускается;
- чистятся ватермарки сканов (БИБКОМ и т.п.) и номера страниц;
- вырезаются списки литературы (до следующего раздела «Приложение»);
- длинные абзацы дорезаются по предложениям, чтобы чанк не превышал MAX_CHARS;
- источник пишется человекочитаемым названием из config.DOCS;
- маршрутные метаданные (topic/activity/audience/source_type) добавляет
  metadata.py из той же единой карты config.DOCS;
- книга «Нутрициология» режется по главам с метаданными,
  глава 22 «Питание спортсменов» пишется ТОЛЬКО отдельным файлом
  (в основном файле дубля нет).

Запуск:  python ingest.py
"""
import json, os, re, sys
import pymupdf  # pip install pymupdf

from config import DOCS  # единая карта документов: title/mode/topic/activity/audience

# Windows-консоль по умолчанию cp1252 — принудительно включаем UTF-8.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(BASE_DIR, "data", "docs")
OUT_DIR = os.path.join(BASE_DIR, "data", "chunks")

# Файлы, которые скрипт НЕ обрабатывает (у них ручная нарезка).
# Имя должно совпадать с именем файла в data/docs/ точь-в-точь.
IGNORE_FILES = {
    "tabliza_kaloriinosti.pdf",  # нарезается отдельно: parse_table.py
}

# Если в имени файла есть эта подстрока (без учёта регистра),
# книга режется по главам с метаданными глав.
CHAPTER_MODE_KEYWORDS = ["nutritciologiia"]

MAX_CHARS = 1200   # размер чанка
MIN_CHARS = 30     # мусорные абзацы короче этого — выбрасываем

# Названия источников и маршрутные метаданные чанков
# (topic/activity/audience/source_type) берутся из единой карты config.DOCS.
# Их применяет metadata.py — см. build_metadata().

# Ватермарки сканов (библиотеки, агрегаторы)
WATERMARK_RE = re.compile(r"БИБКОМ|нига-Сервис|нига-Cервис|Copyright\s+ОАО", re.I)

# Заголовок списка литературы (без отточий — оглавление не задеваем)
BIBLIO_HEAD_RE = re.compile(r"^(Список\s.{0,40}литератур|Библиограф\w* список)", re.I)
# Начало приложения после списка литературы (выключаем фильтр)
APPENDIX_HEAD_RE = re.compile(r"^Приложение\s+[А-ЯЁ]")

# Конец предложения (для дорезки длинных абзацев)
SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")

def clean_text(text):
    text = re.sub("\u00ad", "", text)
    text = re.sub("-\n(?=[а-яё])", "", text)
    text = re.sub("(?<!\n)\n(?!\n)", " ", text)
    text = re.sub("[ \t]+", " ", text)
    return text.strip()

def is_page_number(line):
    return bool(re.fullmatch(r"\d{1,4}", line.strip()))

def read_pdf(path):
    """Читает PDF постранично: убирает ватермарки и номера страниц.
    Возвращает сырые страницы (строки не склеены)."""
    doc = pymupdf.open(path)
    pages = []
    for page in doc:
        lines = page.get_text("text").split("\n")
        lines = [l for l in lines
                 if not is_page_number(l) and not WATERMARK_RE.search(l)]
        pages.append("\n".join(lines))
    doc.close()
    return pages

def strip_bibliography(pages):
    """Вырезает списки литературы: от заголовка до строки «Приложение А…»
    или до конца документа. Строки-заголовки с отточиями (оглавление)
    не задевает."""
    out, in_biblio = [], False
    for text in pages:
        kept = []
        for line in text.split("\n"):
            s = line.strip()
            if in_biblio:
                if APPENDIX_HEAD_RE.match(s):
                    in_biblio = False
                    kept.append(line)
                continue
            if BIBLIO_HEAD_RE.match(s) and ".." not in s and "\u2026" not in s:
                in_biblio = True
                continue
            kept.append(line)
        out.append("\n".join(kept))
    return out

def split_long(text, max_chars):
    """Делит текст длиннее max_chars на куски по предложениям,
    а слишком длинное предложение — по словам. Каждый кусок <= max_chars."""
    if len(text) <= max_chars:
        return [text]
    parts, buf = [], ""
    for sentence in SENTENCE_RE.split(text):
        if len(sentence) > max_chars:
            if buf:
                parts.append(buf)
                buf = ""
            wbuf = ""
            for word in sentence.split(" "):
                if wbuf and len(wbuf) + 1 + len(word) > max_chars:
                    parts.append(wbuf)
                    wbuf = word
                else:
                    wbuf = (wbuf + " " + word).strip()
            if wbuf:
                parts.append(wbuf)
            continue
        if buf and len(buf) + 1 + len(sentence) > max_chars:
            parts.append(buf)
            buf = sentence
        else:
            buf = (buf + " " + sentence).strip()
    if buf:
        parts.append(buf)
    return parts

def make_chunks(pages_texts, max_chars=MAX_CHARS, min_chars=MIN_CHARS, page_offset=0):
    chunks, buf, cur = [], "", None
    for idx, ptxt in enumerate(pages_texts, start=1):
        pno = page_offset + idx  # абсолютный номер страницы в документе
        for p in re.split(r"\n\s*\n", ptxt):
            p = clean_text(p)
            if len(p) < min_chars:
                continue
            # Длинный абзац режем на куски, чтобы чанк не превышал max_chars
            for piece in split_long(p, max_chars):
                if buf and len(buf) + 1 + len(piece) > max_chars:
                    chunks.append({"text": buf, "pages": str(cur)})
                    buf, cur = piece, pno
                else:
                    buf = (buf + "\n" + piece).strip() if buf else piece
                    cur = cur if cur is not None else pno
    if buf:
        chunks.append({"text": buf, "pages": str(cur)})
    return chunks

def find_chapter_starts(pages):
    starts = {}
    for i, t in enumerate(pages):
        for line in t.split("\n"):
            s = line.strip()
            m = re.match(r"^(ГЛАВА|Глава)\s+(\d{1,2})\s*[.\u2013\u2014-]?\s*$", s)
            if m:
                n = int(m.group(2))
                if n not in starts:
                    starts[n] = i + 1
    return starts

def chapter_title(n, pstart, pages):
    for pi in (pstart - 1, pstart, pstart + 1):
        if 0 <= pi < len(pages):
            m = re.search(rf"Глава\s+{n}\s*\.\s*([А-ЯЁ][^\n.]{{3,90}})", pages[pi])
            if m:
                return m.group(1).strip(" .")
    return "Глава " + str(n)

def chunks_by_chapters(pages, source):
    starts = find_chapter_starts(pages)
    if not starts:
        return None
    nums = sorted(starts)
    records = []
    for idx, n in enumerate(nums):
        p_start = starts[n]
        p_end = (starts[nums[idx + 1]] - 1) if idx + 1 < len(nums) else len(pages)
        title = chapter_title(n, p_start, pages)
        seg = []
        for t in pages[p_start - 1:p_end]:
            t = re.sub(r"^\s*Глава\s+\d+\s*\.[^\n]*$", "", t, flags=re.M)
            seg.append(t)
        meta = "Глава " + str(n) + ". " + title
        # page_offset=p_start-1: номера страниц сквозные по книге, а не внутри главы
        for c in make_chunks(seg, page_offset=p_start - 1):
            prefix = "[" + source + ", " + meta + ", стр. " + c["pages"] + "]"
            records.append({"text": c["text"], "pages": c["pages"],
                            "chapter": meta, "prefix": prefix})
    pre = []
    for t in pages[: starts[nums[0]] - 1]:
        lines = [l for l in t.split("\n") if not re.search(r"(\s\.\s){3,}", l)]
        pre.append("\n".join(lines))
    for c in make_chunks(pre):
        prefix = "[" + source + ", введение, стр. " + c["pages"] + "]"
        records.append({"text": c["text"], "pages": c["pages"],
                        "chapter": "Титул, оглавление, введение", "prefix": prefix})
    return records

def write_jsonl(path, source, records):
    stem = os.path.splitext(os.path.basename(path))[0]
    meta_keys = ("chapter", "category", "topic", "activity", "audience", "source_type")
    with open(path, "w", encoding="utf-8") as f:
        for i, c in enumerate(records):
            prefix = c.get("prefix") or ("[" + source + ", стр. " + c["pages"] + "]")
            rec = {"id": stem + "::" + str(i), "source": source,
                   "pages": c["pages"], "text": prefix + "\n" + c["text"]}
            for key in meta_keys:
                if key in c:
                    rec[key] = c[key]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def chunks_fresh(pdf_path, out_path):
    try:
        return os.path.getmtime(out_path) >= os.path.getmtime(pdf_path)
    except OSError:
        return False

def process_book(pdf_path, out_path, source):
    pages = read_pdf(pdf_path)
    records = chunks_by_chapters(pages, source)
    if records is None:
        pages = strip_bibliography(pages)
        recs = make_chunks(pages)
        for c in recs:
            c["prefix"] = "[" + source + ", стр. " + c["pages"] + "]"
        write_jsonl(out_path, source, recs)
        return len(recs)
    # Глава 22 пишется ТОЛЬКО отдельным файлом — без дубля в основном.
    main_records = [r for r in records if not r.get("chapter", "").startswith("Глава 22")]
    sport = [r for r in records if r.get("chapter", "").startswith("Глава 22")]
    write_jsonl(out_path, source, main_records)
    if sport:
        for r in sport:
            r["audience"] = "athlete"
        sp_path = os.path.join(OUT_DIR, "nutri_glava_22_sport.jsonl")
        write_jsonl(sp_path, source + ", глава 22", sport)
        print("  дополнительно: глава 22 -> nutri_glava_22_sport.jsonl ("
              + str(len(sport)) + " чанков)")
    return len(records)

def process_plain(fname, pdf_path, out_path, source):
    pages = read_pdf(pdf_path)
    pages = strip_bibliography(pages)
    recs = make_chunks(pages)
    for c in recs:
        c["prefix"] = "[" + source + ", стр. " + c["pages"] + "]"
    write_jsonl(out_path, source, recs)
    return len(recs)

def main():
    if not os.path.isdir(DOCS_DIR):
        print("Папка не найдена:", DOCS_DIR)
        print("Создайте её и положите туда PDF-документы.")
        return
    os.makedirs(OUT_DIR, exist_ok=True)
    pdfs = [f for f in sorted(os.listdir(DOCS_DIR)) if f.lower().endswith(".pdf")]
    if not pdfs:
        print("В", DOCS_DIR, "нет PDF-файлов.")
        return
    for fname in pdfs:
        if fname in IGNORE_FILES:
            print(fname + ": skip (ручная нарезка, в списке игнора)")
            continue
        pdf_path = os.path.join(DOCS_DIR, fname)
        out_path = os.path.join(OUT_DIR, os.path.splitext(fname)[0] + ".jsonl")
        if chunks_fresh(pdf_path, out_path):
            print(fname + ": skip (актуален, чанки не менялись)")
            continue
        source = DOCS.get(fname, {}).get("title", fname)
        if any(k in fname.lower() for k in CHAPTER_MODE_KEYWORDS):
            n = process_book(pdf_path, out_path, source)
        else:
            n = process_plain(fname, pdf_path, out_path, source)
        print(fname + ": " + str(n) + " чанков -> " + os.path.basename(out_path))

if __name__ == "__main__":
    main()
