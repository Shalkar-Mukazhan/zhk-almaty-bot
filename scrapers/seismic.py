"""
Оценка сейсмостойкости ЖК для Алматы.
Алматы находится в зоне сейсмической активности 8-9 баллов (MSK-64).
Оценка производится на основе предполагаемого года постройки (из GEE)
и казахстанских строительных норм (СНиП/СП РК).
"""

# Нормы сейсмостойкости по эпохам строительства в Казахстане
SEISMIC_EPOCHS = [
    {
        "until": 1959,
        "rating": 2,
        "label": "Низкая",
        "emoji": "🔴",
        "note": "Старые нормы, не учитывали сейсмику Алматы",
    },
    {
        "until": 1980,
        "rating": 3,
        "label": "Удовлетворительная",
        "emoji": "🟠",
        "note": "СНиП II-7-81, базовая сейсмостойкость 7-8 баллов",
    },
    {
        "until": 2000,
        "rating": 4,
        "label": "Средняя",
        "emoji": "🟡",
        "note": "Улучшенные нормы после землетрясения 1990 года",
    },
    {
        "until": 2010,
        "rating": 4,
        "label": "Хорошая",
        "emoji": "🟢",
        "note": "СН РК 2.03-30-2006, расчёт на 9 баллов",
    },
    {
        "until": 9999,
        "rating": 5,
        "label": "Высокая",
        "emoji": "🟢",
        "note": "СП РК 2.03-30-2017, монолит + современные технологии",
    },
]

ALMATY_ZONE_NOTE = "Алматы — сейсмическая зона 8-9 баллов (MSK-64)"


def estimate_seismic(construction_year: int | None) -> dict:
    """
    Оценивает сейсмостойкость по году постройки.
    Возвращает словарь с оценкой и объяснением.
    """
    if not construction_year:
        return {
            "rating": None,
            "label":  "Неизвестно",
            "emoji":  "⚪",
            "note":   "Год постройки не определён по спутниковым данным",
            "year":   None,
        }

    for epoch in SEISMIC_EPOCHS:
        if construction_year <= epoch["until"]:
            return {
                "rating": epoch["rating"],
                "label":  epoch["label"],
                "emoji":  epoch["emoji"],
                "note":   epoch["note"],
                "year":   construction_year,
            }

    return {
        "rating": 5,
        "label":  "Высокая",
        "emoji":  "🟢",
        "note":   "Современные нормы строительства",
        "year":   construction_year,
    }


def format_seismic(seismic: dict) -> str:
    """Форматирует оценку сейсмостойкости для Telegram (HTML)."""
    emoji = seismic["emoji"]
    label = seismic["label"]
    note  = seismic["note"]
    year  = seismic["year"]
    stars = "⭐" * (seismic["rating"] or 0) + "☆" * (5 - (seismic["rating"] or 0))

    year_str = f" (построен ~{year} г.)" if year else ""

    return (
        f"\n🏗 <b>Сейсмостойкость{year_str}:</b>\n"
        f"  {emoji} <b>{label}</b>  {stars}\n"
        f"  <i>{note}</i>\n"
        f"  <i>ℹ️ {ALMATY_ZONE_NOTE}</i>"
    )
