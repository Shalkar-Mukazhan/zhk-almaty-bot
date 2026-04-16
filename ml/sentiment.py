"""
ML модуль — анализ тональности отзывов на русском языке.
Модель: rubert-base-cased-sentiment (обучена на русских отзывах).
Загружается один раз при старте, потом быстро работает.
"""
from transformers import pipeline
from functools import lru_cache

# Метки модели → человекочитаемые
LABEL_MAP = {
    "POSITIVE": "позитивный",
    "NEGATIVE": "негативный",
    "NEUTRAL":  "нейтральный",
    "LABEL_0":  "негативный",
    "LABEL_1":  "нейтральный",
    "LABEL_2":  "позитивный",
}

EMOJI_MAP = {
    "позитивный": "👍",
    "негативный": "👎",
    "нейтральный": "😐",
}


@lru_cache(maxsize=1)
def _load_model():
    """Загружает модель один раз и кешируёт. local_files_only=True — не идёт в HuggingFace Hub."""
    print("Загружаю ML модель sentiment analysis...")
    try:
        # Быстро: только из локального кэша, без проверки Hub
        return pipeline(
            "text-classification",
            model="blanchefort/rubert-base-cased-sentiment-rurewiews",
            truncation=True,
            max_length=512,
            local_files_only=True,
        )
    except Exception:
        # Если модель ещё не скачана — скачиваем один раз
        return pipeline(
            "text-classification",
            model="blanchefort/rubert-base-cased-sentiment-rurewiews",
            truncation=True,
            max_length=512,
        )


def analyze_reviews(reviews: list[str]) -> dict:
    """
    Анализирует список отзывов и возвращает статистику.

    Args:
        reviews: список текстов отзывов

    Returns:
        dict с количеством позитивных/негативных/нейтральных
        и итоговым score от 0 до 5
    """
    if not reviews:
        return {
            "positive": 0,
            "negative": 0,
            "neutral": 0,
            "total": 0,
            "score": 0.0,
            "details": [],
        }

    model = _load_model()

    # Обрезаем длинные отзывы
    texts = [t[:512] for t in reviews]

    # Батч-предсказание (быстрее чем по одному)
    results = model(texts, batch_size=16)

    counts = {"позитивный": 0, "негативный": 0, "нейтральный": 0}
    details = []

    for text, result in zip(reviews, results):
        label = LABEL_MAP.get(result["label"], "нейтральный")
        counts[label] += 1
        details.append({
            "text":       text[:100] + "..." if len(text) > 100 else text,
            "sentiment":  label,
            "confidence": round(result["score"], 3),
            "emoji":      EMOJI_MAP[label],
        })

    total = len(reviews)
    pos   = counts["позитивный"]
    neg   = counts["негативный"]

    # Score: от 1 (всё негативно) до 5 (всё позитивно)
    score = 1.0 + (pos / total) * 4.0 if total > 0 else 3.0

    return {
        "positive":   pos,
        "negative":   counts["негативный"],
        "neutral":    counts["нейтральный"],
        "total":      total,
        "score":      round(score, 1),
        "pos_pct":    round(pos / total * 100) if total > 0 else 0,
        "neg_pct":    round(neg / total * 100) if total > 0 else 0,
        "details":    details,
    }


def get_stars(score: float) -> str:
    """Возвращает строку со звёздами по score (1-5)."""
    full  = int(round(score))
    full  = max(1, min(5, full))
    return "⭐" * full + "☆" * (5 - full)


# --- Быстрый тест ---
if __name__ == "__main__":
    test_reviews = [
        "Отличный жилой комплекс, тихий двор, хорошая охрана, рекомендую!",
        "Ужасная управляющая компания, лифты ломаются каждую неделю.",
        "Нормально, ничего особенного. Парковка маловата.",
        "Очень доволен покупкой, красивый вид из окна, развитая инфраструктура.",
        "Шум с дороги постоянный, стены тонкие, слышно всех соседей.",
    ]

    result = analyze_reviews(test_reviews)
    print(f"Позитивных: {result['positive']} ({result['pos_pct']}%)")
    print(f"Негативных: {result['negative']} ({result['neg_pct']}%)")
    print(f"Нейтральных: {result['neutral']}")
    print(f"Итоговый score: {result['score']}/5 {get_stars(result['score'])}")
