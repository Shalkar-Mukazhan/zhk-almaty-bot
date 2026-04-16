"""
2GIS scraper — поиск ЖК и получение отзывов по Алмате.
Использует официальный 2GIS Catalog API v3 + веб-скрапинг отзывов.

Архитектура:
  - Поиск ЖК → Catalog API (region_id=67, Алматы)
  - Рейтинг    → из поля items.reviews (general_rating)
  - Отзывы     → скрапинг страницы 2gis.kz/almaty/firm/{id}/tab/reviews
"""
import httpx
import asyncio
import re
from typing import Optional
from config import TWOGIS_API_KEY

SEARCH_URL   = "https://catalog.api.2gis.com/3.0/items"
REVIEWS_URL  = "https://public-api.reviews.2gis.com/2.0/branches/{branch_id}/reviews"
WEB_REVIEWS  = "https://2gis.kz/almaty/firm/{obj_id}/tab/reviews"

_SCRAPE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9",
}

# Минимальная длина текста для отзыва
_MIN_LEN = 25

# Паттерны спама/рекламы — такие тексты отбрасываем
_SPAM_RE = re.compile(
    r"(\+7[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}|"   # телефоны
    r"@\w+|"                                    # @mentions
    r"https?://|"                               # ссылки
    r"Дарим \d+|"                               # акции
    r"Быстрая доставка)",
    re.IGNORECASE,
)


async def search_complex(name: str) -> Optional[dict]:
    """
    Ищет ЖК в 2GIS по названию в Алмате (region_id=67).
    Возвращает первый подходящий результат или None.
    """
    params = {
        "q":          name,
        "region_id":  "67",
        "type":       "building,branch",
        "fields":     "items.point,items.address,items.rating,items.reviews_count,items.reviews,items.org",
        "key":        TWOGIS_API_KEY,
        "page_size":  10,
    }

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SEARCH_URL, params=params)
        resp.raise_for_status()
        data = resp.json()

    items = data.get("result", {}).get("items", [])
    if not items:
        return None

    # Приоритет: ищем building с "жилой" в названии или purpose_name
    preferred = None
    for item in items:
        item_name_lower = item.get("name", "").lower()
        purpose         = item.get("purpose_name", "").lower()
        if any(w in item_name_lower or w in purpose for w in
               ("жилой", "жк", "residential", "комплекс")):
            preferred = item
            break

    item  = preferred or items[0]
    point = item.get("point")
    if not point:
        for i in items:
            if i.get("point"):
                item  = i
                point = i["point"]
                break

    if not point:
        return None

    # Рейтинг: у buildings — из items.reviews.general_rating, у branch — прямой
    reviews_meta  = item.get("reviews") or {}
    rating        = item.get("rating") or reviews_meta.get("general_rating") or 0
    reviews_count = item.get("reviews_count") or reviews_meta.get("general_review_count") or 0

    return {
        "id":            item.get("id", ""),
        "type":          item.get("type", "building"),
        "name":          item.get("name", name),
        "address":       item.get("address_name", ""),
        "lat":           point.get("lat"),
        "lon":           point.get("lon"),
        "rating":        rating,
        "reviews_count": reviews_count,
    }


async def get_reviews_api(branch_id: str, limit: int = 50) -> list[dict]:
    """Текстовые отзывы из Reviews API (только для branch-объектов)."""
    url    = REVIEWS_URL.format(branch_id=branch_id)
    params = {"key": TWOGIS_API_KEY, "limit": limit, "sort_by": "date_edited", "is_advertiser": "false"}

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return []
        data = resp.json()

    reviews = []
    for r in data.get("reviews", {}).get("items", []):
        text = r.get("text", "").strip()
        if text:
            reviews.append({
                "text":   text,
                "rating": r.get("rating", 0),
                "date":   r.get("date_edited", ""),
                "author": r.get("user", {}).get("name", "Аноним"),
            })
    return reviews


async def get_reviews_web(obj_id: str, limit: int = 40) -> list[dict]:
    """
    Скрапит текстовые отзывы со страницы 2gis.kz/almaty/firm/{id}/tab/reviews.
    Работает для зданий (building), у которых нет прямого Reviews API.
    """
    url = WEB_REVIEWS.format(obj_id=obj_id)

    try:
        async with httpx.AsyncClient(
            timeout=20,
            headers=_SCRAPE_HEADERS,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            html = resp.content.decode("utf-8", errors="ignore")
    except Exception:
        return []

    # Вытаскиваем тексты отзывов из JSON, встроенного в страницу
    raw_texts = re.findall(r'"text":"([^"]{' + str(_MIN_LEN) + r',500})"', html)

    reviews = []
    seen    = set()
    for raw in raw_texts:
        # Декодируем \uXXXX escapes
        try:
            text = raw.encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except Exception:
            text = raw

        text = text.replace("\\n", " ").replace("\\t", " ").strip()

        # Фильтр спама и дублей
        if text in seen:
            continue
        if _SPAM_RE.search(text):
            continue
        if len(text) < _MIN_LEN:
            continue

        seen.add(text)
        reviews.append({"text": text, "rating": 0, "date": "", "author": ""})

        if len(reviews) >= limit:
            break

    return reviews


async def get_complex_info(name: str) -> dict:
    """
    Главная функция — возвращает полную информацию о ЖК включая текстовые отзывы.
    """
    info = await search_complex(name)

    if not info:
        return {"error": f"ЖК '{name}' не найден в 2GIS"}

    obj_id    = info["id"]
    obj_type  = info.get("type", "building")

    if obj_type == "branch":
        reviews = await get_reviews_api(obj_id)
    else:
        reviews = await get_reviews_web(obj_id)

    info["reviews"] = reviews
    return info


# --- Быстрый тест ---
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")

    async def test():
        for name in ["ЖК Гаухартас", "Esentai Park", "Нурлы Тау"]:
            result = await get_complex_info(name)
            if "error" in result:
                print(f"[{name}] -> ОШИБКА: {result['error']}")
            else:
                print(
                    f"[{name}] -> {result['name']} | "
                    f"рейтинг={result['rating']} | "
                    f"отзывов_api={result['reviews_count']} | "
                    f"текст_скрапинг={len(result['reviews'])}"
                )
                for r in result["reviews"][:3]:
                    print(f"    • {r['text'][:80]}")

    asyncio.run(test())
