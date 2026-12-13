# -*- coding: utf-8 -*-
"""
search.py — гибридный поиск по базе знаний для агента тренера-нутрициолога.

Особенности под задачу «тренер-нутрициолог, 4 режима, только здоровые»:
- маршрутизация по режиму тренировки (home / gym / outdoor / cardio) через
  поле `activity` чанка;
- маршрутизация по теме (training / nutrition / recovery) через поле `topic`;
- фильтр по `audience` (по умолчанию general — только здоровые люди);
- буст приоритета: нормативные документы (priority=2) важнее методичек;
- гибрид: dense (эмбеддинги) + lexical (BM25) — устойчиво к терминам и
  числам («белки 1.6 г/кг», «МПК», «зона пульса»), где чистые эмбеддинги
  могут промахиваться.

Данные берутся из data/chunks_meta.jsonl (результат metadata.py). Эмбеддинги
считаются один раз и кэшируются в data/cache/ (ключ — имя и размерность
модели), чтобы повторные запуски были мгновенными.
"""
import hashlib
import json
import math
import os
import pickle
import re

try:  # запуск как скрипта из папки rag/
    from embeddings import Encoder, get_encoder
except ImportError:  # импорт как пакета
    from .embeddings import Encoder, get_encoder

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CHUNKS_META = os.path.join(BASE_DIR, "data", "chunks_meta.jsonl")
CACHE_DIR = os.path.join(BASE_DIR, "data", "cache")

TOKEN_RE = re.compile(r"[а-яёa-z0-9]+")

# Канонический режим -> значения поля activity в чанках.
MODE_ACTIVITIES = {
    "home": {"home"},
    "gym": {"gym"},
    "outdoor": {"outdoor"},
    "cardio": {"cardio"},
}

# Маркеры клинического/лечебного контента: штрафуем при режиме «только здоровые».
CLINICAL_MARKERS = (
    "лечебн", "диет", "заболеван", "беременн", "детск", "ожирени",
    "патолог", "терапевт", "больн", "пациент",
)
CLINICAL_GUIDANCE = re.compile(
    r"\b(?:пациент|лечебн|стационар|парентерал|зондов|передозиров|медикамент)"
)


def tokenize(text: str) -> list:
    return TOKEN_RE.findall((text or "").lower())


def load_chunks(path: str = CHUNKS_META) -> list:
    chunks = []
    with open(path, encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if line:
                chunks.append(json.loads(line))
    return chunks


class BM25:
    """Классический BM25 для лексической части гибридного поиска."""

    def __init__(self, docs: list, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.doc_len = []
        self.freqs = []
        self.df = {}
        for doc in docs:
            self.doc_len.append(len(doc))
            freq = {}
            for term in doc:
                freq[term] = freq.get(term, 0) + 1
            self.freqs.append(freq)
            for term in freq:
                self.df[term] = self.df.get(term, 0) + 1
        self.avg = (sum(self.doc_len) / self.n) if self.n else 0.0

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1.0 + (self.n - df + 0.5) / (df + 0.5))

    def scores(self, query_tokens: list) -> list:
        out = [0.0] * self.n
        for term in query_tokens:
            if term not in self.df:
                continue
            idf = self._idf(term)
            for i in range(self.n):
                tf = self.freqs[i].get(term, 0)
                if not tf:
                    continue
                denom = tf + self.k1 * (
                    1.0 - self.b + self.b * self.doc_len[i] / (self.avg or 1.0)
                )
                out[i] += idf * tf * (self.k1 + 1.0) / denom
        return out


def _dot(a: list, b: list) -> float:
    if len(a) != len(b):
        raise ValueError(
            "Размерность эмбеддингов не совпадает: "
            f"{len(a)} != {len(b)}. Удалите кэш в data/cache/ и повторите поиск."
        )
    return sum(x * y for x, y in zip(a, b))


class Retriever:
    """Поиск по базе знаний: эмбеддинги + BM25 + метаданные."""

    def __init__(self, chunks_path: str = CHUNKS_META,
                 encoder: Encoder = None, cache_dir: str = CACHE_DIR):
        self.chunks = load_chunks(chunks_path)
        self.encoder = encoder or get_encoder()
        self.texts = [c.get("text", "") for c in self.chunks]
        self.bm25 = BM25([tokenize(t) for t in self.texts])
        self.embeddings = self._load_embeddings(cache_dir)

    def _cache_key(self) -> str:
        base = re.sub(r"[^0-9a-zA-Z]+", "_", self.encoder.name)[:60]
        return "emb_" + base + "_" + str(self.encoder.dim) + ".pkl"

    def _content_hash(self) -> str:
        """Хеш текстов чанков: кэш привязан к содержимому, а не к числу строк."""
        digest = hashlib.md5()
        for text in self.texts:
            digest.update(text.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()

    def _load_embeddings(self, cache_dir: str) -> list:
        path = os.path.join(cache_dir, self._cache_key())
        content_hash = self._content_hash()
        if os.path.isfile(path):
            try:
                with open(path, "rb") as handle:
                    data = pickle.load(handle)
                # Кэш валиден, только если совпадают и содержимое, и длина:
                # иначе старые векторы молча разошлись бы с новыми чанками.
                if (isinstance(data, dict)
                        and data.get("content_hash") == content_hash
                        and len(data.get("vectors") or []) == len(self.texts)):
                    return data["vectors"]
            except Exception:
                pass  # повреждённый или устаревший кэш пересчитываем
        vectors = self.encoder.encode_passages(self.texts)
        os.makedirs(cache_dir, exist_ok=True)
        with open(path, "wb") as handle:
            pickle.dump({"content_hash": content_hash, "vectors": vectors}, handle)
        return vectors

    def search(self, query: str, mode=None, topic=None, audience="general",
               k: int = 6, w_dense: float = 0.6, w_lex: float = 0.4,
               safe_only: bool = True, mode_boost: float = 0.15,
               topic_boost: float = 0.08, *, eligible_topics=None, exclude_clinical=False) -> list:
        """Найти k наиболее релевантных чанков.

        mode:     "home" | "gym" | "outdoor" | "cardio" | список | None.
        topic:    "training" | "nutrition" | "recovery" | None.
        audience: "general" (только здоровые) | строка | набор | None (без фильтра).
        eligible_topics: допустимые темы для выборки специализированного агента.
        exclude_clinical: отсеять фрагменты с маркерами клинических назначений.
        """
        q_vec = self.encoder.encode_query(query)
        dense = [max(0.0, _dot(q_vec, vec)) for vec in self.embeddings]
        lex = self.bm25.scores(tokenize(query))
        lex_max = max(lex) if lex else 0.0
        lex_norm = [(x / lex_max) if lex_max else 0.0 for x in lex]

        if isinstance(mode, str):
            activities = MODE_ACTIVITIES.get(mode, {mode})
        elif mode:
            activities = set(mode)
        else:
            activities = None

        if audience is None:
            allowed = None
        elif isinstance(audience, str):
            allowed = {audience}
        else:
            allowed = set(audience)

        scored = []
        for i, chunk in enumerate(self.chunks):
            if allowed is not None and chunk.get("audience") not in allowed:
                continue
            if eligible_topics is not None and chunk.get("topic") not in eligible_topics:
                continue
            section = chunk.get("meta", {}).get("section") or ""
            if exclude_clinical and CLINICAL_GUIDANCE.search((section + " " + self.texts[i]).lower()):
                continue
            score = w_dense * dense[i] + w_lex * lex_norm[i]
            if activities and chunk.get("activity") in activities:
                score += mode_boost
            if topic and chunk.get("topic") == topic:
                score += topic_boost
            score += 0.03 * (chunk.get("meta", {}).get("priority") or 0)
            if safe_only and topic in (None, "nutrition"):
                haystack = (section + " " + chunk.get("text", "")[:300]).lower()
                if any(marker in haystack for marker in CLINICAL_MARKERS):
                    score -= 0.10
            scored.append((score, dense[i], lex_norm[i], i))

        scored.sort(key=lambda row: row[0], reverse=True)
        results = []
        for score, dense_score, lex_score, i in scored[:k]:
            chunk = self.chunks[i]
            meta = chunk.get("meta", {})
            results.append({
                "id": chunk.get("id"),
                "score": round(score, 4),
                "dense": round(dense_score, 4),
                "lexical": round(lex_score, 4),
                "text": chunk.get("text", ""),
                "source": chunk.get("source"),
                "pages": chunk.get("pages"),
                "page": meta.get("page"),
                "section": (meta.get("section") or chunk.get("chapter")
                            or chunk.get("category") or ""),
                "mode": meta.get("mode"),
                "topic": chunk.get("topic"),
                "activity": chunk.get("activity"),
                "audience": chunk.get("audience"),
                "priority": meta.get("priority"),
                "doc_file": meta.get("doc_file"),
                "doc_title": meta.get("doc_title"),
            })
        return results


if __name__ == "__main__":  # быстрый ручной прогон поиска
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    query = " ".join(sys.argv[1:]) or "программа тренировок дома без инвентаря"
    retriever = Retriever()
    for rank, item in enumerate(retriever.search(query, k=5), 1):
        print(f"{rank}. [{item['score']}] {item['source']}, стр. {item['pages']}")
        print("   " + item["text"][:160].replace("\n", " "))
