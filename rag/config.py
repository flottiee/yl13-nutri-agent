# -*- coding: utf-8 -*-
"""
config.py — единая карта документов базы знаний.

Это ЕДИНСТВЕННЫЙ источник правды о документах: имя PDF-файла в data/docs/ →
карточка. Из неё берут данные и ingest.py (название источника для ссылок), и
metadata.py (тема, режим, аудитория, приоритет). Раньше эти данные были
размазаны по DISPLAY_NAMES и DOC_META в ingest.py — теперь они здесь.

Канонические режимы (mode) — четыре вида тренировок агента плюс питание,
восстановление и общее:
    home       — дом (упражнения без инвентаря)
    gym        — зал (тренажёры, свободные веса)
    outdoor    — улица (воркаут, турники)
    cardio     — кардио (бег, ходьба, интервалы)
    nutrition  — питание
    recovery   — восстановление / отдых после нагрузок
    general    — общее (не привязано к одному режиму)

Поля карточки документа:
    title       — человекочитаемое название (идёт в ссылки [Источник, стр. N]);
    mode        — канонический режим (см. MODES);
    topic       — training | nutrition | recovery (маршрутизация поиска);
    activity    — категория тренировки для буста (home|gym|outdoor|cardio|
                  general); для питания и восстановления не задаётся;
    audience    — general (здоровые люди) | athlete | clinical;
    source_type — handbook | guideline | norm | reference | clinical (опц.);
    priority    — 2 — нормативный документ, 1 — методичка/пособие;
    is_table    — True для таблиц (обрабатываются отдельным скриптом).

priority: при противоречии побеждает чанк с большим приоритетом.
"""

# Канонические режимы: slug -> человекочитаемая метка.
MODES = {
    "home": "дом",
    "gym": "зал",
    "outdoor": "улица",
    "cardio": "кардио",
    "nutrition": "питание",
    "recovery": "восстановление",
    "general": "общее",
}

DOCS = {
    # --- Питание (nutrition) ---
    "1.-mr-2.3.1.0253_21-normy-pishchevykh-veshchestv.pdf": {
        "title": "МР 2.3.1.0253-21. Нормы физиологических потребностей в энергии "
                 "и пищевых веществах для различных групп населения РФ "
                 "(Роспотребнадзор, 2021)",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "general",
        "source_type": "norm",
        "priority": 2,
    },
    "КР28_3.pdf": {
        "title": "Клинические рекомендации. Ожирение (Минздрав РФ)",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "clinical",
        "source_type": "clinical",
        "priority": 2,
    },
    "zdorovoe_pitanie_VOZ.pdf": {
        "title": "ВОЗ. Рекомендации по здоровому питанию",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "general",
        "source_type": "guideline",
        "priority": 2,
    },
    "Prikaz_Ob_utverzhdenii_poryadka_obespecheniya_patsientov_lechebnym_pitaniem.pdf": {
        "title": "Приказ об утверждении порядка обеспечения пациентов лечебным "
                 "питанием",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "clinical",
        "source_type": "clinical",
        "priority": 2,
    },
    "tabliza_kaloriinosti.pdf": {
        "title": "Таблица калорийности и пищевой ценности продуктов (на 100 г)",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "general",
        "source_type": "reference",
        "priority": 2,
        "is_table": True,
    },
    "1762414686_Nutritciologiia_Polnoe_rukovodstvo.pdf": {
        "title": "Тутельян В.А., Никитюк Д.Б., Погожева А.В. Нутрициология: "
                 "полное руководство для практикующих специалистов по питанию "
                 "(Эксмо, 2025)",
        "mode": "nutrition",
        "topic": "nutrition",
        "audience": "general",
        "source_type": "handbook",
        "priority": 1,
    },

    # --- Кардио / бег (cardio) ---
    "9789240014909-rus.pdf": {
        "title": "ВОЗ. Рекомендации по вопросам физической активности и "
                 "малоподвижного образа жизни (2020)",
        "mode": "general",
        "topic": "training",
        "activity": "general",
        "audience": "general",
        "source_type": "guideline",
        "priority": 2,
    },
    "11739.pdf": {
        "title": "Сизоненко К.Н. Обучение бегу на короткие дистанции на занятиях "
                 "по физической культуре в вузе (АмГУ, 2022)",
        "mode": "cardio",
        "topic": "training",
        "activity": "cardio",
        "audience": "general",
        "priority": 1,
    },
    "Polunin A.I. Sportivno-ozdorovitel'nyj beg.pdf": {
        "title": "Полунин А.И. Спортивно-оздоровительный бег: рекомендации для "
                 "тренирующихся самостоятельно (2004)",
        "mode": "cardio",
        "topic": "training",
        "activity": "cardio",
        "audience": "general",
        "priority": 1,
    },
    "Гончарова Оздоровительный бег.pdf": {
        "title": "Гончарова И.Г., Бородина Е.О. Оздоровительный бег (ДВФУ, 2019)",
        "mode": "cardio",
        "topic": "training",
        "activity": "cardio",
        "audience": "general",
        "priority": 1,
    },
    "metodichka_funkc.trening.pdf": {
        "title": "Методические рекомендации. Функциональный тренинг",
        "mode": "cardio",
        "topic": "training",
        "activity": "cardio",
        "audience": "general",
        "priority": 1,
    },
    "posobie_ozdorovitelnye.pdf": {
        "title": "Оздоровительные программы по физической культуре и спорту "
                 "(СПбГУ, 2014)",
        "mode": "general",
        "topic": "training",
        "activity": "general",
        "audience": "general",
        "priority": 1,
    },

    # --- Зал (gym) ---
    "Kamalieva_Fazleeva__Shalavina._Azbuka_trenazhernogo_zala..pdf": {
        "title": "Камалеева, Фазлеева, Шалавина. Азбука тренажёрного зала",
        "mode": "gym",
        "topic": "training",
        "activity": "gym",
        "audience": "general",
        "priority": 1,
    },
    "V_D_Fiskalov_Sport_i_sistema_podgotovki_sportsmenov.pdf": {
        "title": "Фискалов В.Д. Спорт и система подготовки спортсменов",
        "mode": "general",
        "topic": "training",
        "activity": "general",
        "audience": "athlete",
        "priority": 1,
    },

    # --- Улица (outdoor) ---
    "Воркаут методические рекомендации.pdf": {
        "title": "Воркаут: методические рекомендации",
        "mode": "outdoor",
        "topic": "training",
        "activity": "outdoor",
        "audience": "general",
        "priority": 1,
    },

    # --- Дом (home) ---
    "fitnes_ekspert_210216_9cn.pdf": {
        "title": "Контрерас Б. Анатомия силовых упражнений с использованием "
                 "собственного веса (Попурри, 2015)",
        "mode": "home",
        "topic": "training",
        "activity": "home",
        "audience": "general",
        "priority": 1,
    },
    "Упражнения, рекомендуемые для включения в физкультурные минутки.pdf": {
        "title": "Комплексы упражнений для физкультурных минуток",
        "mode": "home",
        "topic": "training",
        "activity": "home",
        "audience": "general",
        "priority": 1,
    },

    # --- Восстановление / отдых после нагрузок (recovery) ---
    # audience=general: это единственный источник по теме recovery, а отдых
    # после нагрузок нужен всем здоровым тренирующимся, не только спортсменам.
    # С audience=athlete эти чанки отсекались фильтром search(audience=general).
    "SREDSTVA-VOSSTANOVLENIYA.pdf": {
        "title": "Средства восстановления работоспособности спортсмена "
                 "после физических нагрузок (ННГУ, 2019)",
        "mode": "recovery",
        "topic": "recovery",
        "audience": "general",
        "priority": 1,
    },
}


def display_name(doc_file: str) -> str:
    """Человекочитаемое название источника (для ссылок [Источник, стр. N])."""
    return DOCS.get(doc_file, {}).get("title", doc_file)


def chunk_meta(doc_file: str) -> dict:
    """Маршрутные поля чанка: topic / activity / audience / source_type."""
    info = DOCS.get(doc_file, {})
    meta = {
        "topic": info.get("topic"),
        "audience": info.get("audience"),
    }
    if info.get("activity") is not None:
        meta["activity"] = info["activity"]
    if info.get("source_type") is not None:
        meta["source_type"] = info["source_type"]
    return meta


def doc_meta(doc_file: str) -> dict:
    """Карточка meta чанка: mode / priority / is_table."""
    info = DOCS.get(doc_file, {})
    return {
        "mode": info.get("mode"),
        "priority": info.get("priority"),
        "is_table": bool(info.get("is_table", False)),
    }
