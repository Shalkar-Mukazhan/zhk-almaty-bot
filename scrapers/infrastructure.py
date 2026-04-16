"""
Анализ инфраструктуры вокруг ЖК.

Два режима:
  get_infrastructure(lat, lon)         — Overpass API (бесплатно, для AI-агента)
  get_infrastructure_2gis(lat, lon)    — 2GIS API (точнее, для прямого поиска)

Почему два:
  • AI-агент загружает 15 ЖК → нужен бесплатный источник
  • Прямой поиск → 1 ЖК → 2GIS даёт лучшее покрытие Алматы

Экономия 2GIS запросов:
  • Раньше: 10 запросов × 15 ЖК = 150 за один агент-поиск
  • Сейчас: Overpass (0 запросов к 2GIS) для агента
             + 5 запросов к 2GIS только для прямого поиска
"""
import httpx
import math
from config import TWOGIS_API_KEY

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
TWOGIS_URL   = "https://catalog.api.2gis.com/3.0/items"

_EMOJI = {
    "Метро": "🚇", "Автобус": "🚌", "Школы": "🏫",
    "Детсады": "🧸", "Медицина": "🏥", "Магазины": "🛒",
    "ТЦ": "🏬", "Парки": "🌳", "Банки": "🏦", "Аптеки": "💊",
}

_ORDER = ["Метро", "Автобус", "Школы", "Детсады", "Медицина",
          "Магазины", "ТЦ", "Парки", "Банки", "Аптеки"]


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    R = 6_371_000
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    dφ = math.radians(lat2 - lat1)
    dλ = math.radians(lon2 - lon1)
    a = math.sin(dφ / 2) ** 2 + math.cos(φ1) * math.cos(φ2) * math.sin(dλ / 2) ** 2
    return int(R * 2 * math.asin(math.sqrt(a)))


# ─────────────────────────────────────────────────────────────────────────────
# OVERPASS (бесплатно — используем в AI-агенте)
# ─────────────────────────────────────────────────────────────────────────────

_OVERPASS_RADIUS = {
    "Метро": 5000, "Автобус": 700, "Школы": 1500,
    "Детсады": 1000, "Медицина": 1500, "Магазины": 1000,
    "ТЦ": 2000, "Парки": 1500, "Банки": 1000, "Аптеки": 1000,
}


def _classify_osm(tags: dict) -> str | None:
    """Классифицирует OSM-объект по тегам.

    Важно:
      - station=subway → станция метро (НЕ subway_entrance — это просто двери)
      - highway=bus_stop → остановка автобуса
    """
    amenity = tags.get("amenity", "")
    shop    = tags.get("shop", "")
    leisure = tags.get("leisure", "")
    railway = tags.get("railway", "")
    highway = tags.get("highway", "")
    station = tags.get("station", "")

    # Метро: только сами станции (station=subway), входы (subway_entrance) не считаем
    if station == "subway":
        return "Метро"
    if highway == "bus_stop":
        return "Автобус"
    if amenity == "school":
        return "Школы"
    if amenity == "kindergarten":
        return "Детсады"
    if amenity in ("hospital", "clinic", "doctors", "dentist"):
        return "Медицина"
    if shop in ("supermarket", "grocery", "convenience") or amenity == "supermarket":
        return "Магазины"
    if shop == "mall":
        return "ТЦ"
    if leisure == "park":
        return "Парки"
    if amenity == "bank":
        return "Банки"
    if amenity == "pharmacy":
        return "Аптеки"
    return None


def _build_overpass_query(lat: float, lon: float) -> str:
    r = _OVERPASS_RADIUS
    return f"""[out:json][timeout:20];
(
  node["station"="subway"](around:{r['Метро']},{lat},{lon});
  node["highway"="bus_stop"](around:{r['Автобус']},{lat},{lon});
  node["amenity"="school"](around:{r['Школы']},{lat},{lon});
  way["amenity"="school"](around:{r['Школы']},{lat},{lon});
  node["amenity"="kindergarten"](around:{r['Детсады']},{lat},{lon});
  way["amenity"="kindergarten"](around:{r['Детсады']},{lat},{lon});
  node["amenity"~"hospital|clinic|doctors"](around:{r['Медицина']},{lat},{lon});
  way["amenity"~"hospital|clinic|doctors"](around:{r['Медицина']},{lat},{lon});
  node["shop"~"supermarket|grocery"](around:{r['Магазины']},{lat},{lon});
  way["shop"~"supermarket|grocery"](around:{r['Магазины']},{lat},{lon});
  node["shop"="mall"](around:{r['ТЦ']},{lat},{lon});
  way["shop"="mall"](around:{r['ТЦ']},{lat},{lon});
  node["leisure"="park"](around:{r['Парки']},{lat},{lon});
  way["leisure"="park"](around:{r['Парки']},{lat},{lon});
  node["amenity"="bank"](around:{r['Банки']},{lat},{lon});
  node["amenity"="pharmacy"](around:{r['Аптеки']},{lat},{lon});
);
out center 100;"""


async def get_infrastructure(lat: float, lon: float) -> dict:
    """
    Overpass API — 1 запрос вместо 10. Используется в AI-агенте.
    При недоступности Overpass возвращает пустой словарь (не ломает бота).
    """
    query = _build_overpass_query(lat, lon)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                OVERPASS_URL,
                data={"data": query},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if resp.status_code != 200 or not resp.content:
                return {}
            elements = resp.json().get("elements", [])
    except Exception:
        return {}

    buckets: dict[str, list] = {}
    for el in elements:
        tags = el.get("tags", {})

        if el.get("type") == "node":
            el_lat, el_lon = el.get("lat"), el.get("lon")
        else:
            center = el.get("center", {})
            el_lat, el_lon = center.get("lat"), center.get("lon")

        if el_lat is None or el_lon is None:
            continue

        label = _classify_osm(tags)
        if not label:
            continue

        dist = _distance_m(lat, lon, el_lat, el_lon)
        if dist > _OVERPASS_RADIUS.get(label, 1500):
            continue

        name = tags.get("name:ru") or tags.get("name") or label
        buckets.setdefault(label, []).append({"name": name, "dist_m": dist})

    results = {}
    for label, items in buckets.items():
        items.sort(key=lambda x: x["dist_m"])
        results[label] = {
            "emoji":   _EMOJI[label],
            "count":   len(items),
            "nearest": items[0]["name"],
            "dist_m":  items[0]["dist_m"],
        }
    return results


# ─────────────────────────────────────────────────────────────────────────────
# 2GIS (точнее, но тратит лимит — только для прямого поиска)
# ─────────────────────────────────────────────────────────────────────────────

# 3 надёжные категории через 2GIS + метро через Overpass отдельно
_2GIS_CATEGORIES = [
    ("школа",                "🏫", "Школы",    1000, "branch,building"),
    ("больница,поликлиника", "🏥", "Медицина", 1000, "branch,building"),
    ("супермаркет,продукты", "🛒", "Магазины", 1000, "branch,building"),
]

# Слова-стоп для фильтрации мусора в результатах
_STOP_WORDS = {
    "Магазины": ["metro", "метро"],   # магазины с "метро" в названии
    "Парки":    ["аттракцион", "safari", "отдыха", "развлеч", "каток", "зоо"],
}


def _is_valid(name: str, label: str) -> bool:
    """Проверяет что результат 2GIS не мусорный."""
    name_lower = name.lower()
    for stop in _STOP_WORDS.get(label, []):
        if stop in name_lower:
            return False
    return True


async def get_infrastructure_2gis(lat: float, lon: float) -> dict:
    """
    2GIS API — 3 надёжные категории (школы, медицина, магазины).
    Метро берём из Overpass (там оно работает правильно).
    """
    results = {}

    # Метро через Overpass — единственный надёжный источник для Алматы
    metro = await _get_metro_overpass(lat, lon)
    if metro:
        results["Метро"] = metro

    # Остальные категории через 2GIS
    async with httpx.AsyncClient(timeout=15) as client:
        for query, emoji, label, radius, obj_type in _2GIS_CATEGORIES:
            try:
                params = {
                    "q":         query,
                    "region_id": "67",
                    "fields":    "items.point,items.address",
                    "key":       TWOGIS_API_KEY,
                    "location":  f"{lon},{lat}",
                    "radius":    radius,
                    "page_size": 5,
                    "sort":      "distance",
                    "type":      obj_type,
                }
                resp  = await client.get(TWOGIS_URL, params=params)
                items = resp.json().get("result", {}).get("items", [])

                # Фильтруем мусорные результаты
                valid = [
                    it for it in items
                    if _is_valid(it.get("name", ""), label)
                ]

                if valid:
                    nearest = valid[0]
                    pt      = nearest.get("point", {})
                    dist    = _distance_m(lat, lon, pt["lat"], pt["lon"]) if pt else 0
                    results[label] = {
                        "emoji":   emoji,
                        "count":   len(valid),
                        "nearest": nearest.get("name", ""),
                        "dist_m":  dist,
                    }
            except Exception:
                continue

    return results


async def _get_metro_overpass(lat: float, lon: float) -> dict | None:
    """Находит ближайшую станцию метро через Overpass (station=subway)."""
    query = f"""[out:json][timeout:10];
node["station"="subway"](around:6000,{lat},{lon});
out body 10;"""
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.post(
                OVERPASS_URL,
                data={"data": query},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if resp.status_code != 200 or not resp.content:
                return None
            elements = resp.json().get("elements", [])
    except Exception:
        return None

    stations = []
    for el in elements:
        el_lat = el.get("lat")
        el_lon = el.get("lon")
        if el_lat is None:
            continue
        tags = el.get("tags", {})
        dist = _distance_m(lat, lon, el_lat, el_lon)
        name = tags.get("name:ru") or tags.get("name") or "Метро"
        stations.append({"name": name, "dist_m": dist})

    if not stations:
        return None

    stations.sort(key=lambda x: x["dist_m"])
    nearest = stations[0]
    return {
        "emoji":   "🚇",
        "count":   len(stations),
        "nearest": nearest["name"],
        "dist_m":  nearest["dist_m"],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Общий форматтер
# ─────────────────────────────────────────────────────────────────────────────

def format_infrastructure(infra: dict) -> str:
    if not infra:
        return "🏙 <b>Инфраструктура:</b>\n<i>Данные недоступны</i>"

    lines     = ["🏙 <b>Инфраструктура:</b>"]
    transport = {"Метро", "Автобус"}

    for label in _ORDER:
        if label not in infra:
            continue
        data      = infra[label]
        dist      = data["dist_m"]
        count     = data["count"]
        count_str = f"{count}+" if count >= 5 else str(count)
        dist_str  = f"{dist // 1000}.{(dist % 1000) // 100}км" if dist >= 1000 else f"{dist}м"

        if label in transport:
            lines.append(f"  {data['emoji']} {label}: {dist_str} ({count_str} рядом)")
        else:
            lines.append(
                f"  {data['emoji']} {label}: {count_str} объект(ов), ближ. {dist_str}"
            )

    return "\n".join(lines)
