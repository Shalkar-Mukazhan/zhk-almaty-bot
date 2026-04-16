"""
AI Агент — разбор намерений, поиск ЖК по критериям, сравнение и рекомендации.
Мозг: Groq llama-3.3-70b (уже есть в проекте, бесплатный)

Флоу:
  1. parse_intent()     — понимает "Хочу 2-комн до 45 млн рядом со школой"
  2. find_complexes()   — находит подходящие ЖК из кандидатов
  3. generate_comparison() — Groq сравнивает и рекомендует лучший
"""
import json
import asyncio
from dataclasses import dataclass, field
from groq import AsyncGroq
from config import GROQ_API_KEY
from scrapers.twogis import get_complex_info
from scrapers.prices import get_prices
from scrapers.infrastructure import get_infrastructure
from ml.sentiment import analyze_reviews

_client = AsyncGroq(api_key=GROQ_API_KEY)


@dataclass
class UserIntent:
    rooms: int | None = None
    budget_max: int | None = None
    budget_min: int | None = None
    near: list[str] = field(default_factory=list)   # ["школа", "метро", "парк"]
    district: str | None = None
    raw_query: str = ""
    is_agent_query: bool = False   # True = запрос с критериями, False = название ЖК


_INTENT_SYSTEM = """
Ты ассистент по недвижимости в Алматы. Извлеки параметры поиска из запроса.

Верни ТОЛЬКО JSON (без пояснений):
{
  "is_agent_query": true/false,
  "rooms": 1/2/3/4/null,
  "budget_max": число_тенге_или_null,
  "budget_min": число_тенге_или_null,
  "near": ["школа"/"метро"/"парк"/"детсад"/"больница"/"магазин"],
  "district": "Алмалинский"/"Медеуский"/"Бостандыкский"/"Ауэзовский"/"Алатауский"/null
}

Правила:
- is_agent_query=true только если есть критерии (комнаты, бюджет, инфра, район)
- is_agent_query=false если это просто название ЖК ("Гаухартас", "Нурлы Тау")
- "45 млн" → 45000000, "80к" → 80000, цифры без валюты считать тенге
- "рядом со школой" → near: ["школа"]
- "близко к метро" → near: ["метро"]

Примеры:
"Хочу 2-комнатную до 45 млн рядом со школой" → {"is_agent_query":true,"rooms":2,"budget_max":45000000,"budget_min":null,"near":["школа"],"district":null}
"Гаухартас" → {"is_agent_query":false,"rooms":null,"budget_max":null,"budget_min":null,"near":[],"district":null}
"3-комн в Бостандыке до 80 млн" → {"is_agent_query":true,"rooms":3,"budget_max":80000000,"budget_min":null,"near":[],"district":"Бостандыкский"}
"""

# Маппинг "near" критериев → ключи из get_infrastructure()
_NEAR_TO_INFRA = {
    "школа":    "Школы",
    "метро":    "Метро",
    "парк":     "Парки",
    "детсад":   "Детсады",
    "больница": "Медицина",
    "магазин":  "Магазины",
    "транспорт": "Автобус",
}

# Кандидаты для поиска — популярные ЖК Алматы
ZHK_CANDIDATES = [
    "Гаухартас",
    "Esentai Park",
    "Нурлы Тау",
    "Highvill",
    "Alatau City",
    "ЖК Весновка",
    "Grand Nurly",
    "ЖК Орбита",
    "Comfort City",
    "ЖК Самал",
    "ЖК Арай",
    "ЖК Думан",
    "ЖК Алатау",
    "ЖК Медеу",
    "ЖК Бостандык",
]


async def parse_intent(text: str) -> UserIntent:
    """Разбирает запрос пользователя через Groq → структурированные критерии."""
    try:
        resp = await _client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            max_tokens=256,
            temperature=0,
            messages=[
                {"role": "system", "content": _INTENT_SYSTEM},
                {"role": "user",   "content": text},
            ],
        )
        raw = resp.choices[0].message.content.strip()

        # LLM иногда оборачивает в ```json ... ```
        if "```" in raw:
            parts = raw.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("json"):
                    part = part[4:].strip()
                if part.startswith("{"):
                    raw = part
                    break

        data = json.loads(raw.strip())
        return UserIntent(
            rooms=data.get("rooms"),
            budget_max=data.get("budget_max"),
            budget_min=data.get("budget_min"),
            near=data.get("near") or [],
            district=data.get("district"),
            raw_query=text,
            is_agent_query=bool(data.get("is_agent_query")),
        )
    except Exception:
        # Фолбек: считаем запрос названием ЖК
        return UserIntent(raw_query=text, is_agent_query=False)


async def _load_zhk_full(name: str) -> dict | None:
    """
    Загружает полные данные одного ЖК: 2GIS + цены + инфра + sentiment.
    Возвращает None если ЖК не найден.
    """
    try:
        info = await get_complex_info(name)
        if "error" in info:
            return None

        lat, lon = info.get("lat"), info.get("lon")
        review_texts = [r["text"] for r in info.get("reviews", []) if r.get("text")]

        async def _empty():
            return {}

        prices, infra, sentiment = await asyncio.gather(
            get_prices(info["name"]),
            get_infrastructure(lat, lon) if lat and lon else _empty(),
            asyncio.to_thread(analyze_reviews, review_texts),
        )

        return {
            **info,
            "prices":    prices,
            "infra":     infra,
            "sentiment": sentiment,
            "score":     sentiment.get("score", 0),
            "pos_pct":   sentiment.get("pos_pct", 0),
            "neg_pct":   sentiment.get("neg_pct", 0),
        }
    except Exception:
        return None


def _score_zhk(zhk: dict, intent: UserIntent, strict: bool = True) -> tuple[bool, float]:
    """
    Проверяет ЖК на соответствие критериям.
    Возвращает (подходит?, итоговый_балл).

    strict=True  — жёсткий фильтр (нет комнат → отбросить)
    strict=False — мягкий фильтр (нет данных по комнатам → пропустить, но не отбросить)
    """
    prices   = zhk.get("prices", {})
    infra    = zhk.get("infra", {})
    by_rooms = prices.get("by_rooms", {})
    base     = zhk.get("score", 0)
    bonus    = 0.0

    # ── Фильтрация по комнатам + бюджету ──
    if intent.rooms:
        room_key  = str(intent.rooms) if intent.rooms <= 3 else "4+"
        room_data = by_rooms.get(room_key)

        if not room_data:
            # Нет данных по нужным комнатам на Krisha
            if strict and by_rooms:
                return False, 0   # жёсткий режим: данные есть, но комнат нет → не подходит
            # Мягкий режим или вообще нет данных — не штрафуем, просто нет бонуса
        else:
            avg_price = room_data.get("avg", 0)
            min_price = room_data.get("min", 0)
            max_price = room_data.get("max", 0)

            # Фильтр по budget_max (до X млн)
            if intent.budget_max:
                if min_price > intent.budget_max:
                    return False, 0   # дешевле нет → не подходит
                if avg_price <= intent.budget_max:
                    bonus += 2

            # Фильтр по budget_min (от X млн)
            if intent.budget_min:
                if max_price > 0 and max_price < intent.budget_min * 0.5:
                    # Все квартиры сильно дешевле минимума → ЖК не того класса
                    if strict:
                        return False, 0
                if avg_price >= intent.budget_min:
                    bonus += 1   # средняя цена соответствует диапазону

            # Если оба: от X до Y
            if intent.budget_min and intent.budget_max and avg_price:
                if intent.budget_min <= avg_price <= intent.budget_max:
                    bonus += 2   # попадание в диапазон

    else:
        # Комнаты не указаны, только бюджет
        if intent.budget_max and by_rooms:
            any_ok = any(v.get("min", 0) <= intent.budget_max for v in by_rooms.values())
            if not any_ok and strict:
                return False, 0

        if intent.budget_min and by_rooms:
            any_ok = any(v.get("avg", 0) >= intent.budget_min * 0.7 for v in by_rooms.values())
            if any_ok:
                bonus += 1

    # ── Бонус за инфраструктуру ──
    for req in intent.near:
        key = _NEAR_TO_INFRA.get(req.lower())
        if key and key in infra:
            dist = infra[key].get("dist_m", 9999)
            if dist < 300:
                bonus += 3
            elif dist < 700:
                bonus += 2
            elif dist < 1500:
                bonus += 1

    return True, base + bonus


async def find_complexes(intent: UserIntent, top_n: int = 3) -> list[dict]:
    """
    Загружает данные всех кандидатов параллельно,
    фильтрует по критериям и возвращает топ-N.

    Логика каскадного поиска:
      1. Жёсткий фильтр (strict=True)  — точные совпадения
      2. Мягкий фильтр (strict=False)  — если строгих нет, ослабляем условия
      3. Фолбек по рейтингу            — если совсем ничего, топ по отзывам
    """
    tasks   = [_load_zhk_full(name) for name in ZHK_CANDIDATES]
    results = await asyncio.gather(*tasks)
    loaded  = [zhk for zhk in results if zhk]

    # Шаг 1: строгий фильтр
    scored = []
    for zhk in loaded:
        ok, total_score = _score_zhk(zhk, intent, strict=True)
        if ok:
            scored.append((total_score, zhk))

    # Шаг 2: мягкий фильтр (нет данных по комнатам на Krisha — не отбрасываем)
    if not scored:
        for zhk in loaded:
            ok, total_score = _score_zhk(zhk, intent, strict=False)
            if ok:
                scored.append((total_score, zhk))

    # Шаг 3: фолбек — просто лучшие по рейтингу отзывов
    if not scored:
        for zhk in loaded:
            scored.append((zhk.get("score", 0), zhk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [zhk for _, zhk in scored[:top_n]]


_COMPARE_SYSTEM = """
Ты агент по недвижимости в Алматы. Твоя задача — помочь клиенту выбрать ЖК.
Тебе дали данные о нескольких жилых комплексах: рейтинг отзывов, цены, инфраструктура.

Напиши:
1. Краткое сравнение (2-3 предложения про каждый вариант)
2. Чёткую рекомендацию: КАКОЙ ЛУЧШЕ и почему (1-2 предложения)

Используй только факты из данных. Не придумывай. Отвечай на русском. Будь конкретным.
"""


def _format_zhk_for_compare(zhk: dict, intent: UserIntent) -> str:
    """Форматирует данные ЖК в текст для Groq."""
    name     = zhk.get("name", "")
    score    = zhk.get("score", 0)
    pos_pct  = zhk.get("pos_pct", 0)
    prices   = zhk.get("prices", {})
    infra    = zhk.get("infra", {})
    by_rooms = prices.get("by_rooms", {})

    price_line = ""
    if intent.rooms:
        key = str(intent.rooms) if intent.rooms <= 3 else "4+"
        rd  = by_rooms.get(key, {})
        if rd.get("avg"):
            price_line = (
                f"Цена {intent.rooms}-комн.: от {rd['min']//1_000_000} "
                f"до {rd['max']//1_000_000} млн ₸ "
                f"(ср. {rd['avg']//1_000_000} млн ₸). "
            )
    elif by_rooms:
        mins = [v["min"] for v in by_rooms.values() if v.get("min")]
        if mins:
            price_line = f"Мин. цена: {min(mins)//1_000_000} млн ₸. "

    infra_parts = []
    for req in intent.near:
        key = _NEAR_TO_INFRA.get(req.lower())
        if key and key in infra:
            dist = infra[key]["dist_m"]
            infra_parts.append(f"{key} — {dist}м")
    for lbl, data in list(infra.items())[:4]:
        infra_parts.append(f"{data['emoji']}{lbl} {data['dist_m']}м")

    infra_line = ", ".join(infra_parts[:5]) if infra_parts else "данные недоступны"

    return (
        f"ЖК «{name}»: рейтинг отзывов {score}/5 ({pos_pct}% положительных). "
        f"{price_line}"
        f"Инфраструктура: {infra_line}."
    )


async def generate_comparison(complexes: list[dict], intent: UserIntent) -> str:
    """Groq сравнивает ЖК и даёт рекомендацию."""
    if not complexes:
        return "К сожалению, подходящих вариантов не найдено по вашим критериям."

    zhk_texts = "\n\n".join(
        f"Вариант {i+1}: {_format_zhk_for_compare(z, intent)}"
        for i, z in enumerate(complexes)
    )

    criteria_parts = []
    if intent.rooms:
        criteria_parts.append(f"{intent.rooms}-комнатная квартира")
    if intent.budget_max:
        criteria_parts.append(f"бюджет до {intent.budget_max//1_000_000} млн ₸")
    if intent.near:
        criteria_parts.append(f"рядом: {', '.join(intent.near)}")
    if intent.district:
        criteria_parts.append(f"район: {intent.district}")

    criteria_str = "; ".join(criteria_parts) if criteria_parts else intent.raw_query

    user_msg = (
        f"Запрос клиента: {criteria_str}\n\n"
        f"Найденные варианты:\n{zhk_texts}\n\n"
        "Сравни варианты и дай чёткую рекомендацию."
    )

    try:
        resp = await _client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            max_tokens=500,
            temperature=0.3,
            messages=[
                {"role": "system", "content": _COMPARE_SYSTEM},
                {"role": "user",   "content": user_msg},
            ],
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        return f"Анализ временно недоступен: {e}"
