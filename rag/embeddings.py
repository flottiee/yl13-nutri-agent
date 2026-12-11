# -*- coding: utf-8 -*-
"""
embeddings.py — провайдеры эмбеддингов для RAG-агента тренера-нутрициолога.

Зачем отдельный модуль: качество поиска по русскоязычной базе знаний
(методички по фитнесу, нутрициология, нормативы) напрямую зависит от модели
эмбеддингов. Здесь модель подключается через единый интерфейс `Encoder`,
чтобы её можно было заменить, не меняя код поиска (`search.py`) и агента
(`agent.py`).

Провайдеры:
    HashingEncoder             — офлайн-фолбэк без зависимостей (тесты, CI);
    SentenceTransformerEncoder — локальные модели Hugging Face (e5, bge, rubert).

Для моделей семейства e5 нужны префиксы "query: " / "passage: ", для
Qwen3-Embedding — инструкция перед запросом. Они заданы в MODEL_PRESETS,
чтобы модель использовалась корректно.

Выбор модели:
    RAG_EMBEDDING_MODEL=deepvk/USER-bge-m3 python agent.py "..."
или
    get_encoder("intfloat/multilingual-e5-large")

Подробное сравнение моделей — в embedding_models.md.
"""
import hashlib
import math
import os
import re
from typing import List, Optional

# Слово/число на кириллице или латинице (для офлайн-токенизации).
TOKEN_RE = re.compile(r"[а-яёa-z0-9]+")


class Encoder:
    """Единый интерфейс модели эмбеддингов."""

    name = "base"
    dim = 0

    def encode_passages(self, texts: List[str]) -> List[List[float]]:
        """Векторизовать документы/чанки (пассажи)."""
        raise NotImplementedError

    def encode_query(self, text: str) -> List[float]:
        """Векторизовать поисковый запрос."""
        return self.encode_passages([text])[0]


class HashingEncoder(Encoder):
    """Офлайн-фолбэк без внешних зависимостей.

    Хеширует слова и биграммы слов в вектор фиксированной размерности. Не
    даёт семантического качества нейросетевых моделей, но позволяет полностью
    прогнать пайплайн поиска/агента без интернета, GPU и тяжёлых библиотек
    (удобно для тестов и демонстрации).
    """

    name = "hashing"

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _vec(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        tokens = TOKEN_RE.findall((text or "").lower())
        features = list(tokens)
        features += [tokens[i] + "_" + tokens[i + 1]
                     for i in range(len(tokens) - 1)]
        for feature in features:
            digest = hashlib.md5(feature.encode("utf-8")).hexdigest()[:8]
            vec[int(digest, 16) % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if norm:
            vec = [x / norm for x in vec]
        return vec

    def encode_passages(self, texts: List[str]) -> List[List[float]]:
        return [self._vec(t) for t in texts]


class SentenceTransformerEncoder(Encoder):
    """Локальные модели Hugging Face через sentence-transformers.

    Кодирует с нормализацией (тогда косинус = скалярное произведение).
    Префиксы (query/passage) берутся из MODEL_PRESETS или задаются вручную.
    """

    def __init__(self, model_name: str, query_prefix: str = "",
                 passage_prefix: str = ""):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover
            raise ImportError(
                "Не установлен sentence-transformers. Установите "
                "'pip install sentence-transformers' или задайте "
                "RAG_EMBEDDING_MODEL=hashing (офлайн-фолбэк)."
            ) from exc
        self.model = SentenceTransformer(model_name)
        self.name = model_name
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self.dim = int(self.model.get_sentence_embedding_dimension())

    def encode_passages(self, texts: List[str]) -> List[List[float]]:
        prepared = [self.passage_prefix + t for t in texts]
        vectors = self.model.encode(
            prepared, normalize_embeddings=True,
            show_progress_bar=len(prepared) > 64,
        )
        return vectors.tolist()

    def encode_query(self, text: str) -> List[float]:
        vector = self.model.encode(
            [self.query_prefix + text], normalize_embeddings=True
        )
        return vector[0].tolist()


# Рекомендуемые модели: префиксы обязательны для корректной работы.
MODEL_PRESETS = {
    "intfloat/multilingual-e5-large": {
        "query_prefix": "query: ", "passage_prefix": "passage: ",
        "note": "Многоязычная, сильна на русском, ~560M параметров.",
    },
    "intfloat/multilingual-e5-base": {
        "query_prefix": "query: ", "passage_prefix": "passage: ",
        "note": "Баланс качество/скорость, ~278M.",
    },
    "intfloat/multilingual-e5-small": {
        "query_prefix": "query: ", "passage_prefix": "passage: ",
        "note": "Быстрая и лёгкая, ~118M, для CPU.",
    },
    "BAAI/bge-m3": {
        "query_prefix": "", "passage_prefix": "",
        "note": "Многоязычная SOTA, гибрид dense+sparse+colbert, 8192 токена.",
    },
    "deepvk/USER-bge-m3": {
        "query_prefix": "", "passage_prefix": "",
        "note": "Дообучена на русском поверх bge-m3 — лучший выбор для ru-домена.",
    },
    "ai-forever/ru-en-RoSBERTa": {
        "query_prefix": "", "passage_prefix": "",
        "note": "Русская/английская SBERT, сильна на ru-бенчмарках.",
    },
    "sergeyzh/rubert-tiny-turbo": {
        "query_prefix": "", "passage_prefix": "",
        "note": "Очень быстрая (tiny), для CPU и больших объёмов.",
    },
    "cointegrated/rubert-tiny2": {
        "query_prefix": "", "passage_prefix": "",
        "note": "Компактная ru-модель (~29M), для слабого железа.",
    },
    "Qwen/Qwen3-Embedding-0.6B": {
        "query_prefix": "Instruct: Given a web search query, retrieve relevant passages\nQuery: ",
        "passage_prefix": "",
        "note": "SOTA MTEB multilingual, компактная, нужна инструкция для запроса.",
    },
    "Qwen/Qwen3-Embedding-4B": {
        "query_prefix": "Instruct: Given a web search query, retrieve relevant passages\nQuery: ",
        "passage_prefix": "",
        "note": "Топ по качеству среди мультиязычных, требует GPU.",
    },
}


def get_encoder(spec: Optional[str] = None) -> Encoder:
    """Создать энкодер по спецификации.

    spec:
        None              -> из RAG_EMBEDDING_MODEL или "hashing";
        "hashing"         -> офлайн-фолбэк;
        "<hf-model-name>" -> локальная модель sentence-transformers.
    """
    spec = spec or os.environ.get("RAG_EMBEDDING_MODEL") or "hashing"
    if spec == "hashing":
        return HashingEncoder()
    preset = MODEL_PRESETS.get(spec, {})
    return SentenceTransformerEncoder(
        spec,
        query_prefix=preset.get("query_prefix", ""),
        passage_prefix=preset.get("passage_prefix", ""),
    )
