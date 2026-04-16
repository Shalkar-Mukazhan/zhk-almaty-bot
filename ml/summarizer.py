"""
Суммаризация отзывов через Groq API (бесплатно).
Модель: llama-3.3-70b-versatile — быстрая, бесплатный тир ~14 400 запросов/день.
Берёт список отзывов + статистику тональности → возвращает краткое резюме на русском.
"""
from groq import AsyncGroq
from config import GROQ_API_KEY

_client = AsyncGroq(api_key=GROQ_API_KEY)

_SYSTEM_PROMPT = (
    "Ты аналитик недвижимости в Казахстане. "
    "Тебе дают отзывы жильцов жилого комплекса в Алматы и статистику их тональности. "
    "Составь короткое резюме (3–5 предложений) на русском языке: "
    "что хвалят, на что жалуются, общее впечатление. "
    "Пиши нейтрально и конкретно, без воды. "
    "Не придумывай факты, которых нет в отзывах."
)


async def summarize_reviews(
    reviews: list[str],
    sentiment_stats: dict,
    zhk_name: str = "",
) -> str:
    """
    Суммаризирует отзывы о ЖК через Groq (llama-3.3-70b).

    Args:
        reviews:         список текстов отзывов (до 30 штук)
        sentiment_stats: результат ml.sentiment.analyze_reviews()
        zhk_name:        название ЖК (для контекста)

    Returns:
        Строка с резюме на русском.
    """
    if not reviews:
        return "Отзывов пока нет — оценить ЖК по мнениям жильцов не получится."

    # Берём не больше 30 отзывов, чтобы не раздувать контекст
    sample = reviews[:30]
    reviews_text = "\n".join(f"• {r}" for r in sample)

    pos_pct = sentiment_stats.get("pos_pct", 0)
    neg_pct = sentiment_stats.get("neg_pct", 0)
    total   = sentiment_stats.get("total", len(sample))
    score   = sentiment_stats.get("score", 3.0)

    user_content = (
        f"ЖК: {zhk_name or 'не указан'}\n"
        f"Проанализировано отзывов: {total}\n"
        f"Позитивных: {pos_pct}%  |  Негативных: {neg_pct}%  |  Оценка: {score}/5\n\n"
        f"Отзывы жильцов:\n{reviews_text}"
    )

    try:
        response = await _client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            max_tokens=512,
            temperature=0.3,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": user_content},
            ],
        )
        return response.choices[0].message.content.strip()

    except Exception as e:
        return f"Резюме недоступно: {e}"


# --- Быстрый тест ---
if __name__ == "__main__":
    import asyncio
    from ml.sentiment import analyze_reviews

    test_reviews = [
        "Отличный жилой комплекс, тихий двор, хорошая охрана, рекомендую!",
        "Ужасная управляющая компания, лифты ломаются каждую неделю.",
        "Нормально, ничего особенного. Парковка маловата.",
        "Очень доволен покупкой, красивый вид из окна, развитая инфраструктура.",
        "Шум с дороги постоянный, стены тонкие, слышно всех соседей.",
        "Детская площадка отличная, дети в восторге. Дворники работают хорошо.",
        "Тепло держится плохо, зимой холодно в квартире. Управляшка не реагирует.",
    ]

    async def test():
        stats = analyze_reviews(test_reviews)
        summary = await summarize_reviews(test_reviews, stats, zhk_name="ЖК Тестовый")
        print("=== Резюме (Groq) ===")
        print(summary)

    asyncio.run(test())
