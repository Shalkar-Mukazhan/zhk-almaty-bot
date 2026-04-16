"""
Актуальные цены квартир с Krisha.kz — главный портал недвижимости Казахстана.

Стратегия поиска (каскадная — пробуем пока не найдём достаточно объявлений):
  1. По полному названию ЖК
  2. По очищенному названию (без "жилой комплекс", "ЖК" и т.д.)
  3. По первым двум словам названия (более широкий поиск)

После получения списка:
  - Фильтруем выбросы (цены выходящие за 2.5 медианных отклонения)
  - Возвращаем уровень достоверности: low / medium / high
"""
import httpx
import re
from statistics import mean, median

SEARCH_URL = "https://krisha.kz/prodazha/kvartiry/almaty/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://krisha.kz/",
}


def _clean_name(name: str) -> str:
    """Убирает типовые суффиксы из названия ЖК для поиска."""
    cleaned = re.sub(
        r"\b(жилой\s+комплекс|жилой\s+дом|жк|residential|complex)\b",
        "", name, flags=re.IGNORECASE,
    )
    return re.sub(r"\s{2,}", " ", cleaned).strip().strip(",—–-")


def _short_name(name: str) -> str:
    """Берёт первые 1-2 значимых слова для широкого поиска."""
    clean = _clean_name(name)
    words = [w for w in clean.split() if len(w) > 2]
    return " ".join(words[:2]) if words else clean


def _filter_outliers(prices: list[int]) -> list[int]:
    """
    Удаляет ценовые выбросы через медианное абсолютное отклонение (MAD).
    Устойчив к малым выборкам и не симметричным распределениям.
    """
    if len(prices) < 3:
        return prices

    med = median(prices)
    mad = median([abs(p - med) for p in prices])

    # Если все цены одинаковы — нет выбросов
    if mad == 0:
        return prices

    threshold = 3.5  # стандартный порог для недвижимости
    return [p for p in prices if abs(p - med) / mad <= threshold]


async def _fetch_listings(query: str) -> list[dict]:
    """Делает один запрос к Krisha и возвращает спарсенные объявления."""
    try:
        async with httpx.AsyncClient(
            timeout=15,
            follow_redirects=True,
            headers=HEADERS,
        ) as client:
            resp = await client.get(SEARCH_URL, params={"text": query})
            if resp.status_code != 200:
                return []
            return _parse_listings(resp.text)
    except Exception:
        return []


async def get_prices(zhk_name: str) -> dict:
    """
    Ищет цены квартир в ЖК на Krisha.kz.

    Возвращает:
    {
      "by_rooms": {
        "1": {"count": N, "avg": M, "min": X, "max": Y, "avg_sqm": Z},
        "2": {...}, ...
      },
      "avg_sqm_overall": 750000,
      "total_listings": 12,
      "confidence": "high" / "medium" / "low",
      "search_query": "Гаухартас",
      "source_url": "https://krisha.kz/...",
    }
    Если ничего не найдено — возвращает {}.
    """
    # Каскадный поиск: пробуем разные варианты запроса
    strategies = [
        zhk_name,            # "ЖК Гаухартас"
        _clean_name(zhk_name),  # "Гаухартас"
        _short_name(zhk_name),  # "Гаухартас" (первые слова)
    ]
    # Убираем дубли
    seen = set()
    unique_strategies = []
    for s in strategies:
        if s and s.lower() not in seen:
            seen.add(s.lower())
            unique_strategies.append(s)

    listings = []
    used_query = unique_strategies[0]

    for query in unique_strategies:
        raw = await _fetch_listings(query)
        if len(raw) >= 3:   # считаем достаточным
            listings = raw
            used_query = query
            break
        if len(raw) > len(listings):
            listings = raw
            used_query = query

    if not listings:
        return {}

    # Группируем по комнатам
    by_rooms_raw: dict[str, list] = {}
    all_prices: list[int] = []

    for item in listings:
        rooms = item.get("rooms")
        price = item.get("price")
        if not rooms or not price:
            continue
        key = str(rooms) if rooms <= 3 else "4+"
        by_rooms_raw.setdefault(key, []).append(item)
        all_prices.append(price)

    if not by_rooms_raw:
        return {}

    # Строим итоговую статистику с фильтрацией выбросов
    result_rooms = {}
    all_sqm_prices: list[float] = []

    for key in sorted(by_rooms_raw.keys()):
        items = by_rooms_raw[key]
        raw_prices = [i["price"] for i in items if i.get("price")]
        clean_prices = _filter_outliers(raw_prices)

        sqm_list = [
            i["price"] / i["area"]
            for i in items
            if i.get("price") and i.get("area") and i["area"] > 0
        ]
        clean_sqm = _filter_outliers([int(x) for x in sqm_list])
        all_sqm_prices.extend(clean_sqm)

        if not clean_prices:
            continue

        result_rooms[key] = {
            "count":    len(clean_prices),
            "avg":      int(mean(clean_prices)),
            "min":      int(min(clean_prices)),
            "max":      int(max(clean_prices)),
            "avg_sqm":  int(mean(clean_sqm)) if clean_sqm else 0,
            "filtered": len(raw_prices) - len(clean_prices),  # сколько выбросов убрали
        }

    if not result_rooms:
        return {}

    total = sum(v["count"] for v in result_rooms.values())
    confidence = "high" if total >= 10 else "medium" if total >= 4 else "low"

    return {
        "by_rooms":        result_rooms,
        "avg_sqm_overall": int(mean(all_sqm_prices)) if all_sqm_prices else 0,
        "total_listings":  total,
        "confidence":      confidence,
        "search_query":    used_query,
        "source_url":      f"{SEARCH_URL}?text={used_query}",
    }


def _parse_listings(html: str) -> list[dict]:
    """Парсит карточки объявлений из HTML Krisha.kz."""
    listings = []

    # Два варианта разметки которые использует Krisha
    # Вариант 1: <div id="id-XXXXXXX">
    card_blocks = re.findall(
        r'id="id-\d+"[^>]*>(.*?)(?=id="id-\d+"|class="pagination|$)',
        html, re.DOTALL,
    )

    # Вариант 2: если Krisha поменяла разметку — ищем по data-id
    if not card_blocks:
        card_blocks = re.findall(
            r'data-id="\d+"[^>]*>(.*?)(?=data-id="\d+"|class="pagination|$)',
            html, re.DOTALL,
        )

    for block in card_blocks[:60]:
        item = _extract_item(block)
        if item:
            listings.append(item)

    return listings


def _extract_item(block: str) -> dict | None:
    """Извлекает цену, комнаты и площадь из блока одного объявления."""

    # ── Заголовок ──
    title = ""
    for pattern in [
        r'a-card__title[^"]*"[^>]*>([^<]+)',   # старый вариант
        r'"title"\s*:\s*"([^"]+)',               # JSON в тексте
        r'<h2[^>]*>([^<]+)',                     # h2 заголовок
    ]:
        m = re.search(pattern, block)
        if m:
            title = m.group(1).strip()
            break

    # Комнаты
    rooms = None
    if re.search(r'[Сс]туди[яи]', title):
        rooms = 1
    else:
        m = re.search(r'(\d+)[- ]комнат', title)
        if m:
            rooms = int(m.group(1))

    if not rooms:
        return None

    # Площадь
    area = None
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*м²', title)
    if m:
        try:
            area = float(m.group(1).replace(",", "."))
        except ValueError:
            pass

    # ── Цена — несколько паттернов ──
    price = None
    price_patterns = [
        r'a-card__price[^>]*>(.*?)</div>',
        r'"price"\s*:\s*(\d+)',
        r'class="price[^"]*"[^>]*>([^<]+)',
    ]
    for pattern in price_patterns:
        m = re.search(pattern, block, re.DOTALL)
        if m:
            raw = re.sub(r'[^\d]', '', m.group(1))
            if raw:
                try:
                    price = int(raw)
                    break
                except ValueError:
                    continue

    if not price:
        return None

    # Санитарный диапазон: 3 млн – 5 млрд тенге
    if price < 3_000_000 or price > 5_000_000_000:
        return None

    return {"rooms": rooms, "price": price, "area": area}


def format_prices(prices: dict) -> str:
    """Форматирует блок цен для Telegram (HTML)."""
    if not prices or not prices.get("by_rooms"):
        return ""

    by_rooms   = prices["by_rooms"]
    avg_sqm    = prices.get("avg_sqm_overall", 0)
    total      = prices.get("total_listings", 0)
    confidence = prices.get("confidence", "medium")
    source_url = prices.get("source_url", "")

    def fmt_m(n: int) -> str:
        if n >= 1_000_000:
            val = n / 1_000_000
            return f"{val:.0f} млн ₸" if val == int(val) else f"{val:.1f} млн ₸"
        return f"{n:,} ₸".replace(",", " ")

    def fmt_sqm(n: int) -> str:
        return f"{n:,} ₸/м²".replace(",", " ")

    conf_icon = {"high": "✅", "medium": "⚠️", "low": "❓"}.get(confidence, "")
    conf_note = {
        "high":   f"~{total} объявл.",
        "medium": f"~{total} объявл., данные ориентировочные",
        "low":    f"мало данных ({total} объявл.), возможна погрешность",
    }.get(confidence, "")

    lines = [f'💰 <b>Цены на квартиры</b> {conf_icon} <i>({conf_note} · Krisha.kz)</i>']

    room_labels = {"1": "1-комн.", "2": "2-комн.", "3": "3-комн.", "4+": "4+-комн."}
    for key in ["1", "2", "3", "4+"]:
        if key not in by_rooms:
            continue
        d = by_rooms[key]
        sqm_line = f", ~{fmt_sqm(d['avg_sqm'])}" if d["avg_sqm"] else ""
        filtered_note = f" <i>(-{d['filtered']} выбр.)</i>" if d.get("filtered") else ""
        lines.append(
            f"  🏠 {room_labels[key]}: <b>{fmt_m(d['avg'])}</b>"
            f" (от {fmt_m(d['min'])} до {fmt_m(d['max'])}){sqm_line}{filtered_note}"
        )

    if avg_sqm:
        lines.append(f"  📐 Ср. цена за м²: <b>{fmt_sqm(avg_sqm)}</b>")

    if source_url:
        lines.append(f'  <a href="{source_url}">Все объявления на Krisha.kz →</a>')

    return "\n".join(lines)
