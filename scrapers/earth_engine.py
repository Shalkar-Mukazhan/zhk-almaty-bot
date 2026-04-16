"""
Google Earth Engine модуль — история местности под ЖК.
Анализирует спутниковые снимки Landsat (с 1984 года) по координатам ЖК:
  - Что было до стройки: поле, болото, водоём, кладбище, пустырь
  - Когда появилось здание (первое обнаружение застройки)
  - Ссылка на Google Earth Timelapse для просмотра

Требует: GEE_SERVICE_ACCOUNT и GEE_KEY_FILE в .env
Если GEE не настроен — возвращает только публичную ссылку на Timelapse.
"""
import ee
import json
import math
import os
from datetime import datetime
from config import GEE_SERVICE_ACCOUNT, GEE_KEY_FILE

# ──────────────────────────────────────────────
# Инициализация GEE
# ──────────────────────────────────────────────

_gee_ready = False


def _init_gee() -> bool:
    """Инициализирует GEE. Возвращает True если успешно."""
    global _gee_ready
    if _gee_ready:
        return True

    try:
        if GEE_SERVICE_ACCOUNT and os.path.exists(GEE_KEY_FILE):
            credentials = ee.ServiceAccountCredentials(
                email=GEE_SERVICE_ACCOUNT,
                key_file=GEE_KEY_FILE,
            )
            ee.Initialize(credentials)
        else:
            # Попробуем с дефолтными учётными данными (для локального использования)
            ee.Initialize()

        _gee_ready = True
        return True

    except Exception as e:
        print(f"GEE не инициализирован: {e}")
        return False


# ──────────────────────────────────────────────
# Классификация снимков
# ──────────────────────────────────────────────

# Пороговые значения спектральных индексов
# Для аридных городов ЦА (Алматы) NDBI ниже, чем в Европе
NDVI_THRESHOLD  = 0.20   # выше → растительность/поле
NDWI_THRESHOLD  = 0.05   # выше → вода/болото
NDBI_THRESHOLD  = 0.00   # выше → застройка (снижен для аридного климата)


def _classify_pixel(ndvi: float, ndwi: float, ndbi: float) -> str:
    """Классифицирует тип поверхности по трём индексам.
    Калибровка для Алматы: аридный климат, низкий NDBI у городских территорий.
    """
    if ndwi > NDWI_THRESHOLD:
        return "Водоём / болото"
    if ndbi > NDBI_THRESHOLD and ndvi < 0.15:
        return "Застройка / асфальт"
    if ndvi > NDVI_THRESHOLD:
        return "Поле / зелёная зона"
    if ndvi > 0.12:
        return "Редкая растительность / пустырь"
    # Если NDVI и NDWI оба отрицательные — плотная городская застройка
    if ndvi < 0.10 and ndwi < 0.0:
        return "Застройка / асфальт"
    return "Голый грунт / стройплощадка"


def _get_indices(image: ee.Image, point: ee.Geometry) -> dict:
    """
    Вычисляет NDVI, NDWI, NDBI в точке для снимка Landsat 5/7/8/9.
    Возвращает словарь {ndvi, ndwi, ndbi} или None при ошибке.
    """
    try:
        # Определяем тип Landsat по доступным полосам
        band_names = image.bandNames().getInfo()

        # Landsat 8/9 — полосы SR_B2..SR_B7
        if "SR_B5" in band_names:
            nir, red, green, swir = "SR_B5", "SR_B4", "SR_B3", "SR_B6"
        # Landsat 4/5/7 — полосы SR_B1..SR_B7
        elif "SR_B4" in band_names:
            nir, red, green, swir = "SR_B4", "SR_B3", "SR_B2", "SR_B5"
        else:
            return None

        scale = 30  # метров/пиксель для Landsat

        def sample(band):
            return (
                image.select(band)
                .reduceRegion(ee.Reducer.mean(), point.buffer(100), scale)
                .get(band)
                .getInfo()
            ) or 0.0

        b_nir   = sample(nir)
        b_red   = sample(red)
        b_green = sample(green)
        b_swir  = sample(swir)

        def safe_div(a, b):
            return (a - b) / (a + b + 1e-9)

        return {
            "ndvi": safe_div(b_nir, b_red),
            "ndwi": safe_div(b_green, b_nir),
            "ndbi": safe_div(b_swir, b_nir),
        }
    except Exception:
        return None


# ──────────────────────────────────────────────
# Основные функции
# ──────────────────────────────────────────────

def get_land_history(lat: float, lon: float) -> dict:
    """
    Анализирует историю местности по координатам ЖК.

    Возвращает:
        {
          "timeline": [{"year": 2005, "type": "Поле / зелёная зона"}, ...],
          "construction_year": 2018,   # когда появилась застройка
          "pre_build_type": "Поле",    # что было ДО стройки
          "timelapse_url": "https://...",
          "static_map_url": "https://...",
          "gee_available": True/False,
          "error": None / "текст ошибки",
        }
    """
    result = {
        "timeline": [],
        "construction_year": None,
        "pre_build_type": "Неизвестно",
        "timelapse_url": _timelapse_url(lat, lon),
        "static_map_url": _static_map_url(lat, lon),
        "gee_available": False,
        "error": None,
    }

    if not _init_gee():
        result["error"] = (
            "GEE не настроен. Задайте GEE_SERVICE_ACCOUNT и GEE_KEY_FILE в .env"
        )
        return result

    try:
        point = ee.Geometry.Point([lon, lat])

        # Собираем коллекции Landsat — шаг 3 года чтобы не тормозить
        STEP = 3
        cur_year = datetime.now().year
        collections = {
            # Landsat 5 TM (1984–2013)
            "LANDSAT/LT05/C02/T1_L2": range(1990, 2013, STEP),
            # Landsat 8 OLI (2013–)
            "LANDSAT/LC08/C02/T1_L2": range(2013, cur_year + 1, STEP),
            # Landsat 9 OLI-2 (2022–)
            "LANDSAT/LC09/C02/T1_L2": range(2022, cur_year + 1, STEP),
        }

        timeline = {}

        for collection_id, years in collections.items():
            for year in years:
                if year in timeline:
                    continue  # уже есть данные за этот год

                try:
                    col = (
                        ee.ImageCollection(collection_id)
                        .filterBounds(point)
                        .filterDate(f"{year}-05-01", f"{year}-09-30")  # летние снимки
                        .filter(ee.Filter.lt("CLOUD_COVER", 20))
                        .sort("CLOUD_COVER")
                    )

                    if col.size().getInfo() == 0:
                        continue

                    image = col.first()
                    indices = _get_indices(image, point)

                    if indices is None:
                        continue

                    land_type = _classify_pixel(**indices)
                    timeline[year] = {
                        "year": year,
                        "type": land_type,
                        "ndvi": round(indices["ndvi"], 3),
                        "ndwi": round(indices["ndwi"], 3),
                        "ndbi": round(indices["ndbi"], 3),
                    }

                except Exception:
                    continue  # пропускаем проблемный год

        if not timeline:
            result["error"] = "Спутниковые данные для этих координат не найдены."
            return result

        # Сортируем по году
        sorted_timeline = sorted(timeline.values(), key=lambda x: x["year"])
        result["timeline"] = sorted_timeline
        result["gee_available"] = True

        # Определяем когда появилась застройка
        construction_year = None
        pre_build_type = None

        for entry in sorted_timeline:
            if "Застройка" in entry["type"]:
                construction_year = entry["year"]
                break
            pre_build_type = entry["type"]

        result["construction_year"] = construction_year

        if pre_build_type:
            result["pre_build_type"] = pre_build_type
        elif sorted_timeline:
            # Если застройка была с первого снимка — берём самый ранний тип
            result["pre_build_type"] = sorted_timeline[0]["type"]

    except Exception as e:
        result["error"] = f"Ошибка GEE: {e}"

    return result


def format_history_message(history: dict, zhk_name: str = "") -> str:
    """
    Форматирует результат get_land_history() в HTML-текст для Telegram.
    """
    lines = []
    name_str = f"ЖК {zhk_name}" if zhk_name else "Участок"

    if not history["gee_available"]:
        lines.append("🛰 <b>История местности</b>")
        lines.append(
            "<i>(Анализ спутниковых снимков недоступен — GEE не настроен)</i>"
        )
    else:
        construction_year = history.get("construction_year")
        pre_build = history.get("pre_build_type", "Неизвестно")
        timeline = history.get("timeline", [])

        lines.append(f"🛰 <b>История местности — {name_str}</b>\n")

        # Определяем первый год наблюдений
        first_year = timeline[0]["year"] if timeline else 1990

        if construction_year:
            lines.append(
                f"🏗 Застройка появилась: <b>{construction_year} год</b>"
            )
            lines.append(f"🌿 До стройки здесь было: <b>{pre_build}</b>\n")
        elif pre_build and "Застройка" not in pre_build:
            lines.append(f"🌿 Преобладающий тип местности: <b>{pre_build}</b>\n")
        else:
            lines.append("🏗 <i>Недостаточно спутниковых данных для анализа</i>\n")

        # Таймлайн — только исторические точки (без текущего года)
        # и только если есть смены типа (иначе неинтересно)
        from datetime import datetime
        cur_year = datetime.now().year

        # Убираем текущий год — он просто показывает "здание стоит сейчас"
        hist_timeline = [e for e in timeline if e["year"] < cur_year]

        # Собираем ключевые точки: только смены типа
        key_years = []
        prev_type = None
        for entry in hist_timeline:
            if entry["type"] != prev_type:
                key_years.append(entry)
                prev_type = entry["type"]

        # Показываем таймлайн только если было хотя бы одно изменение
        if len(key_years) >= 2:
            lines.append("📅 <b>Как менялся участок:</b>")
            for entry in key_years[:8]:
                icon = _land_icon(entry["type"])
                lines.append(f"  {entry['year']}: {icon} {entry['type']}")

    # Ссылки
    lines.append("")
    lines.append(
        f'🌍 <a href="{history["timelapse_url"]}">История участка (браузер)</a>'
    )
    lines.append(
        f'🗺 <a href="{history["static_map_url"]}">Спутник — точное место</a>'
    )

    return "\n".join(lines)


# ──────────────────────────────────────────────
# Вспомогательные функции
# ──────────────────────────────────────────────

def _timelapse_url(lat: float, lon: float) -> str:
    """GEE Timelapse — история местности с 1984 года, работает в браузере без приложений.
    zoom=17, t=0.55 → старт с ~2005 года.
    """
    return (
        f"https://earthengine.google.com/timelapse/"
        f"#v={lat:.6f},{lon:.6f},17,latLng&t=0.55"
    )


def _static_map_url(lat: float, lon: float, zoom: int = 19) -> str:
    """Google Maps спутник — красный маркер точно на здании, zoom 19 = уровень крыши."""
    return (
        f"https://maps.google.com/?q={lat:.6f},{lon:.6f}&z={zoom}&t=k"
    )


async def get_satellite_image(lat: float, lon: float) -> bytes | None:
    """
    Скачивает спутниковый снимок через Yandex Static Maps API.
    Бесплатно, без ключа, хорошее покрытие Алматы.
    Возвращает PNG-байты или None при ошибке.

    zoom=17 — уровень квартала (видно дом и двор)
    l=sat   — спутниковый слой
    pt=...  — красная метка на здании
    """
    import httpx

    url = (
        "https://static-maps.yandex.ru/1.x/"
        f"?lang=ru_RU"
        f"&ll={lon:.6f},{lat:.6f}"
        f"&z=17"
        f"&l=sat"
        f"&pt={lon:.6f},{lat:.6f},pm2rdm"
        f"&size=600,400"
    )
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and "image" in resp.headers.get("content-type", ""):
                return resp.content
    except Exception:
        pass
    return None


def _land_icon(land_type: str) -> str:
    icons = {
        "Водоём / болото":                "💧",
        "Застройка / асфальт":            "🏢",
        "Поле / зелёная зона":            "🌾",
        "Редкая растительность / пустырь": "🏜",
        "Голый грунт / стройплощадка":    "⛏",
    }
    return icons.get(land_type, "📍")


# --- Быстрый тест ---
if __name__ == "__main__":
    # Координаты примерно в центре Алматы
    TEST_LAT = 43.2220
    TEST_LON = 76.8512

    print(f"Проверяем координаты: {TEST_LAT}, {TEST_LON}")
    history = get_land_history(TEST_LAT, TEST_LON)

    if history["error"]:
        print(f"Ошибка: {history['error']}")
    else:
        print(f"GEE доступен: {history['gee_available']}")
        print(f"До стройки было: {history['pre_build_type']}")
        print(f"Год застройки: {history['construction_year']}")
        print(f"\nТаймлайн ({len(history['timeline'])} точек):")
        for entry in history["timeline"]:
            print(f"  {entry['year']}: {entry['type']}")

    print(f"\nTimelapse: {history['timelapse_url']}")
    print(f"Карта: {history['static_map_url']}")

    print("\n=== Telegram-сообщение ===")
    print(format_history_message(history, zhk_name="Botanica"))
