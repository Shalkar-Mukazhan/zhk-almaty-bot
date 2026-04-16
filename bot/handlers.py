"""
Хендлеры Telegram бота — ЖК Справочник Алматы.

Два режима:
  1. AI-агент: "Хочу 2-комн до 45 млн рядом со школой"
     → parse_intent → find_complexes → сравнение + рекомендация + кнопки
  2. Прямой поиск: "Гаухартас"
     → get_complex_info → полный отчёт (как раньше)
"""
import asyncio
from aiogram import Router, F
from aiogram.types import (
    Message, CallbackQuery,
    ReplyKeyboardMarkup, KeyboardButton,
    BufferedInputFile,
)
from aiogram.filters import CommandStart, Command
from aiogram.utils.markdown import hbold

from agent import parse_intent, find_complexes, generate_comparison
from keyboards import comparison_keyboard, detail_keyboard, saved_list_keyboard
from scrapers.twogis import get_complex_info
from scrapers.earth_engine import get_land_history, format_history_message, get_satellite_image
from scrapers.infrastructure import get_infrastructure, get_infrastructure_2gis, format_infrastructure
from scrapers.news import get_news, format_news
from scrapers.seismic import estimate_seismic, format_seismic
from scrapers.prices import get_prices, format_prices
from ml.sentiment import analyze_reviews, get_stars
from ml.summarizer import summarize_reviews
from db.database import (
    get_cached_zhk, save_zhk, save_reviews,
    save_favorite, get_favorites, clear_favorites,
)

router = Router()

# ── Сессии агента (in-memory, на один инстанс бота) ──────────────────────────
# user_id → {complexes: list[dict], intent: UserIntent, compare_msg_id: int}
_agent_sessions: dict[int, dict] = {}


# ── Клавиатура главного меню ──────────────────────────────────────────────────
MAIN_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🏢 Гаухартас"),    KeyboardButton(text="🏢 Esentai Park")],
        [KeyboardButton(text="🏢 Нурлы Тау"),    KeyboardButton(text="🏢 Highvill")],
        [KeyboardButton(text="🏢 Alatau City"),  KeyboardButton(text="🏢 ЖК Весновка")],
        [KeyboardButton(text="🤖 Примеры AI-запросов")],
        [KeyboardButton(text="❤️ Мои сохранённые")],
    ],
    resize_keyboard=True,
    input_field_placeholder="Название ЖК или '1-комн до 30 млн рядом со школой'...",
)

EXAMPLES_TEXT = (
    "🤖 <b>Примеры запросов для AI-подбора</b>\n\n"
    "Просто скопируй и отправь — или напиши своё:\n\n"
    "🏠 <b>По комнатам и бюджету:</b>\n"
    "  • <code>1-комнатная до 30 млн</code>\n"
    "  • <code>2-комнатная от 40 до 60 млн</code>\n"
    "  • <code>3-комнатная до 80 млн</code>\n\n"
    "📍 <b>С требованиями к инфраструктуре:</b>\n"
    "  • <code>1-комнатная до 35 млн рядом со школой</code>\n"
    "  • <code>2-комнатная до 55 млн рядом с метро</code>\n"
    "  • <code>квартира рядом с парком до 50 млн</code>\n\n"
    "🗺 <b>По районам:</b>\n"
    "  • <code>2-комнатная в Бостандыке до 70 млн</code>\n"
    "  • <code>1-комнатная в Медеуском до 40 млн</code>\n\n"
    "💡 <b>Советы:</b>\n"
    "  — Пиши бюджет в млн: <i>«до 45 млн»</i> или <i>«от 30 до 50 млн»</i>\n"
    "  — Комнаты: <i>«1-комнатная»</i>, <i>«2-комнатная»</i>, <i>«студия»</i>\n"
    "  — Инфра: школа, метро, парк, детсад, больница, магазин"
)

WELCOME_TEXT = (
    "👋 <b>AlmaHomeAI — умный подбор жилья в Алматы</b>\n\n"
    "Я умею два режима:\n\n"
    "🔍 <b>Прямой поиск</b> — напиши название ЖК:\n"
    "  <i>«Гаухартас»</i> или <i>«Нурлы Тау»</i>\n\n"
    "🤖 <b>AI-подбор</b> — опиши что хочешь:\n"
    "  <i>«Хочу 2-комнатную до 45 млн рядом со школой»</i>\n"
    "  <i>«3-комн в Бостандыке до 80 млн»</i>\n"
    "  <i>«Недорогая квартира рядом с метро»</i>\n\n"
    "👇 Выбери из популярных или напиши запрос:"
)

HELP_TEXT = (
    "ℹ️ <b>Как пользоваться</b>\n\n"
    "<b>Прямой поиск:</b>\n"
    "Напиши название ЖК — бот найдёт в 2GIS, соберёт отзывы,\n"
    "проанализирует ML-моделью и покажет полный отчёт.\n\n"
    "<b>AI-подбор:</b>\n"
    "Опиши критерии — система сама найдёт подходящие ЖК,\n"
    "сравнит их и порекомендует лучший вариант.\n\n"
    "<b>Команды:</b>\n"
    "  /start — главная страница\n"
    "  /help  — эта справка\n"
    "  /saved — мои сохранённые ЖК\n"
    "  /about — архитектура бота"
)

ABOUT_TEXT = (
    "🔧 <b>Архитектура бота</b>\n\n"
    "<b>AI-агент (новый режим):</b>\n"
    "1️⃣ <b>Groq llama-3.3-70b</b> — разбирает запрос на критерии\n"
    "2️⃣ <b>Параллельная загрузка</b> — 15 ЖК одновременно\n"
    "3️⃣ <b>Фильтрация</b> — комнаты, бюджет, инфраструктура\n"
    "4️⃣ <b>Groq сравнение</b> — топ-3 с рекомендацией\n\n"
    "<b>Прямой поиск (базовый режим):</b>\n"
    "1️⃣ <b>2GIS Catalog API</b> — поиск ЖК по Алматы\n"
    "2️⃣ <b>Веб-скрапинг</b> — отзывы со страниц 2GIS\n"
    "3️⃣ <b>rubert ML-модель</b> — тональность отзывов\n"
    "4️⃣ <b>Groq llama-3.3-70b</b> — ИИ-резюме\n"
    "5️⃣ <b>Google Earth Engine</b> — история участка\n"
    "6️⃣ <b>SQLite кэш</b> — результаты 24 часа\n\n"
    "<b>Стек:</b> Python 3.13 · aiogram 3 · Groq · 2GIS · Krisha.kz · GEE"
)


# ─────────────────────────────────────────────────────────────────────────────
# Команды
# ─────────────────────────────────────────────────────────────────────────────

@router.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(WELCOME_TEXT, parse_mode="HTML", reply_markup=MAIN_KEYBOARD)


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(HELP_TEXT, parse_mode="HTML")



@router.message(Command("saved"))
async def cmd_saved(message: Message):
    await _show_saved(message, message.from_user.id)


@router.message(Command("examples"))
async def cmd_examples(message: Message):
    await message.answer(EXAMPLES_TEXT, parse_mode="HTML")


# ─────────────────────────────────────────────────────────────────────────────
# Главный обработчик текстовых сообщений
# ─────────────────────────────────────────────────────────────────────────────

@router.message(F.text)
async def handle_text(message: Message):
    text = message.text.strip()

    # Убираем emoji-префикс с кнопок
    if text.startswith("🏢 "):
        text = text[3:].strip()

    if text == "❤️ Мои сохранённые":
        await _show_saved(message, message.from_user.id)
        return

    if text == "🤖 Примеры AI-запросов":
        await message.answer(EXAMPLES_TEXT, parse_mode="HTML")
        return

    if text.startswith("/"):
        return

    # Отправляем в Groq для разбора намерения
    status = await message.answer("🤔 Анализирую запрос...", parse_mode="HTML")

    intent = await parse_intent(text)

    if intent.is_agent_query:
        await _handle_agent_query(message, status, intent)
    else:
        await _handle_direct_search(message, status, text)


# ─────────────────────────────────────────────────────────────────────────────
# AI-агент: подбор по критериям
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_agent_query(message: Message, status_msg, intent):
    """Запускает AI-агент: поиск → сравнение → рекомендация."""
    user_id = message.from_user.id

    criteria_parts = []
    if intent.rooms:
        criteria_parts.append(f"{intent.rooms}-комн.")
    if intent.budget_max:
        criteria_parts.append(f"до {intent.budget_max // 1_000_000} млн ₸")
    if intent.near:
        criteria_parts.append(f"рядом: {', '.join(intent.near)}")
    if intent.district:
        criteria_parts.append(intent.district)

    criteria_str = " · ".join(criteria_parts) if criteria_parts else intent.raw_query

    await status_msg.edit_text(
        f"🤖 <b>AI-подбор запущен</b>\n"
        f"Критерии: <i>{criteria_str}</i>\n\n"
        f"⏳ Загружаю данные по {len(intent.near or [])+3} параметрам...\n"
        f"<i>(анализирую 15 ЖК параллельно, ~20-30 сек)</i>",
        parse_mode="HTML",
    )

    complexes = await find_complexes(intent, top_n=3)

    if not complexes:
        hint = "Нажми <b>«🤖 Примеры AI-запросов»</b> чтобы увидеть рабочие форматы."
        if intent.budget_max and intent.budget_max < 20_000_000:
            hint = "Бюджет до 20 млн — очень низкий для Алматы. Попробуй увеличить до 25-30 млн."
        elif intent.rooms and not intent.budget_max and not intent.budget_min:
            hint = f"Укажи бюджет — например: <code>{intent.rooms}-комнатная до 40 млн</code>"
        await status_msg.edit_text(
            f"😕 Не нашёл подходящих ЖК по вашему запросу.\n\n"
            f"💡 {hint}",
            parse_mode="HTML",
        )
        return

    await status_msg.edit_text("🧠 Генерирую сравнение и рекомендацию...")

    comparison = await generate_comparison(complexes, intent)

    # Сохраняем сессию для inline-кнопок
    _agent_sessions[user_id] = {
        "complexes": complexes,
        "intent":    intent,
    }

    # Формируем карточку сравнения
    cards = []
    for i, zhk in enumerate(complexes):
        card = _format_zhk_card(zhk, i + 1, intent)
        cards.append(card)

    header = (
        f"🏆 <b>Найдено {len(complexes)} варианта</b> по критериям: <i>{criteria_str}</i>\n"
        f"{'─' * 35}\n\n"
    )
    body = "\n\n".join(cards)
    ai_block = f"\n{'─' * 35}\n🤖 <b>Рекомендация AI:</b>\n{comparison}"

    full = header + body + ai_block

    if len(full) > 4000:
        full = full[:3990] + "\n..."

    await status_msg.delete()
    await message.answer(
        full,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=comparison_keyboard(complexes),
    )


def _format_zhk_card(zhk: dict, num: int, intent) -> str:
    """Форматирует мини-карточку одного ЖК для сравнения."""
    from ml.sentiment import get_stars
    from scrapers.prices import format_prices as _fmt_prices

    name     = _clean_name(zhk.get("name", ""))
    address  = zhk.get("address", "")
    score    = zhk.get("score", 0)
    pos_pct  = zhk.get("pos_pct", 0)
    stars    = get_stars(score)
    prices   = zhk.get("prices", {})
    infra    = zhk.get("infra", {})
    by_rooms = prices.get("by_rooms", {})

    lines = [f"<b>Вариант {num}: {name}</b>"]
    if address:
        lines.append(f"📍 {address}")

    lines.append(f"{stars} {score}/5 ({pos_pct}% позитивных)")

    # Цена для нужного кол-ва комнат
    if intent.rooms:
        key = str(intent.rooms) if intent.rooms <= 3 else "4+"
        rd  = by_rooms.get(key, {})
        if rd.get("avg"):
            lines.append(
                f"💰 {intent.rooms}-комн.: от {rd['min']//1_000_000} "
                f"до {rd['max']//1_000_000} млн ₸ (ср. {rd['avg']//1_000_000} млн)"
            )
        else:
            lines.append("💰 Цены не найдены на Krisha.kz")
    elif by_rooms:
        prices_summary = []
        for k in sorted(by_rooms.keys()):
            avg = by_rooms[k].get("avg", 0)
            if avg:
                prices_summary.append(f"{k}к: {avg//1_000_000}млн")
        if prices_summary:
            lines.append("💰 " + " · ".join(prices_summary[:3]))

    # Ключевая инфраструктура
    from agent import _NEAR_TO_INFRA
    infra_parts = []
    # Сначала то что искал пользователь
    for req in (intent.near or []):
        key = _NEAR_TO_INFRA.get(req.lower())
        if key and key in infra:
            dist = infra[key]["dist_m"]
            emoji = infra[key]["emoji"]
            infra_parts.append(f"{emoji}{key} {dist}м")
    # Потом остальное
    for lbl, data in infra.items():
        if lbl not in [_NEAR_TO_INFRA.get(r, "") for r in (intent.near or [])]:
            dist = data["dist_m"]
            infra_parts.append(f"{data['emoji']}{lbl} {dist}м")
        if len(infra_parts) >= 4:
            break

    if infra_parts:
        lines.append("🏙 " + " · ".join(infra_parts))

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Прямой поиск по названию ЖК
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_direct_search(message: Message, status_msg, query: str):
    """Прямой поиск ЖК по названию — существующий пайплайн."""
    cached = await get_cached_zhk(query)
    if cached:
        await status_msg.delete()
        await _send_full_report(message, cached, from_cache=True)
        return

    await status_msg.edit_text(
        f"🔍 Ищу <b>{query}</b> в 2GIS...", parse_mode="HTML"
    )

    try:
        info = await get_complex_info(query)
    except Exception as e:
        await status_msg.edit_text(f"❌ Ошибка при поиске в 2GIS: {e}")
        return

    if "error" in info:
        await status_msg.edit_text(
            f"😕 ЖК <b>{query}</b> не найден в 2GIS.\n"
            "Попробуй уточнить название.",
            parse_mode="HTML",
        )
        return

    zhk_name     = info.get("name", query)
    lat, lon     = info.get("lat"), info.get("lon")
    reviews_raw  = info.get("reviews", [])
    review_texts = [r["text"] for r in reviews_raw if r.get("text")]

    await status_msg.edit_text(
        f"📡 Найден: <b>{zhk_name}</b>. Анализирую...",
        parse_mode="HTML",
    )

    async def _empty():
        return {}

    sentiment_task = asyncio.to_thread(analyze_reviews, review_texts)
    gee_raw        = asyncio.to_thread(get_land_history, lat, lon) if lat and lon else None
    infra_task     = get_infrastructure_2gis(lat, lon) if lat and lon else None
    news_task      = get_news(zhk_name)
    prices_task    = get_prices(zhk_name)

    sentiment_stats, infra_data, news_data, prices_data = await asyncio.gather(
        sentiment_task,
        infra_task if infra_task else _empty(),
        news_task,
        prices_task,
    )

    if gee_raw:
        try:
            gee_result = await asyncio.wait_for(gee_raw, timeout=45)
        except asyncio.TimeoutError:
            gee_result = {
                "gee_available": False,
                "timelapse_url": (
                    f"https://earthengine.google.com/timelapse/#v={lat:.6f},{lon:.6f},17,latLng&t=0.55"
                    if lat and lon else ""
                ),
            }
    else:
        gee_result = {}

    summary = await summarize_reviews(review_texts, sentiment_stats, zhk_name)

    await save_zhk(info, sentiment_stats, summary, gee_result)
    if reviews_raw:
        await save_reviews(str(info.get("id", "")), reviews_raw)

    result = {
        **info,
        "score":    sentiment_stats.get("score", 0),
        "pos_pct":  sentiment_stats.get("pos_pct", 0),
        "neg_pct":  sentiment_stats.get("neg_pct", 0),
        "total":    sentiment_stats.get("total", 0),
        "summary":  summary,
        "gee_data": gee_result,
        "reviews":  reviews_raw,
        "infra":    infra_data,
        "news":     news_data,
        "prices":   prices_data,
    }

    await status_msg.delete()
    await _send_full_report(message, result)


# ─────────────────────────────────────────────────────────────────────────────
# Inline callback-хендлеры
# ─────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("zhk_detail:"))
async def cb_zhk_detail(callback: CallbackQuery):
    """Пользователь нажал 'Подробнее' по одному ЖК из сравнения."""
    user_id = callback.from_user.id
    idx     = int(callback.data.split(":")[1])

    session = _agent_sessions.get(user_id)
    if not session:
        await callback.answer("Сессия устарела, сделай новый запрос.", show_alert=True)
        return

    complexes = session["complexes"]
    if idx >= len(complexes):
        await callback.answer("Данные не найдены.", show_alert=True)
        return

    zhk    = complexes[idx]
    intent = session["intent"]

    await callback.answer()

    # Полный отчёт по выбранному ЖК
    prices     = zhk.get("prices", {})
    krisha_url = prices.get("source_url", "")
    saved_list = await get_favorites(user_id)
    zhk_id     = str(zhk.get("id", zhk.get("name", "")))
    is_saved   = any(str(f.get("zhk_id")) == zhk_id for f in saved_list)
    lat        = zhk.get("lat")
    lon        = zhk.get("lon")
    zhk_name   = _clean_name(zhk.get("name", ""))

    # Спутниковый снимок перед отчётом
    if lat and lon:
        img_bytes = await get_satellite_image(lat, lon)
        if img_bytes:
            timelapse_url = (
                f"https://earthengine.google.com/timelapse/"
                f"#v={lat:.6f},{lon:.6f},17,latLng&t=0.55"
            )
            caption = (
                f"🛰 <b>{zhk_name}</b> — спутниковый снимок\n"
                f'<a href="{timelapse_url}">📽 История участка с 1984 года →</a>'
            )
            try:
                await callback.message.answer_photo(
                    BufferedInputFile(img_bytes, filename="satellite.jpg"),
                    caption=caption,
                    parse_mode="HTML",
                )
            except Exception:
                pass

    report = _build_full_report(zhk, from_cache=False)

    await callback.message.answer(
        report,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=detail_keyboard(idx, krisha_url, is_saved),
    )


@router.callback_query(F.data.startswith("save_zhk:"))
async def cb_save_zhk(callback: CallbackQuery):
    """Пользователь нажал 'Сохранить'."""
    user_id = callback.from_user.id
    idx     = int(callback.data.split(":")[1])

    session = _agent_sessions.get(user_id)
    if not session:
        await callback.answer("Сессия устарела.", show_alert=True)
        return

    zhk    = session["complexes"][idx]
    added  = await save_favorite(user_id, zhk)

    if added:
        await callback.answer("❤️ Сохранено в избранное!", show_alert=False)
    else:
        await callback.answer("Уже в избранном ✅", show_alert=False)

    # Обновляем кнопку на ✅
    prices     = zhk.get("prices", {})
    krisha_url = prices.get("source_url", "")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=detail_keyboard(idx, krisha_url, is_saved=True)
        )
    except Exception:
        pass


@router.callback_query(F.data == "back_compare")
async def cb_back_compare(callback: CallbackQuery):
    """Назад к сравнению."""
    user_id = callback.from_user.id
    session = _agent_sessions.get(user_id)
    if not session:
        await callback.answer("Сессия устарела. Сделай новый запрос.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(
        "👆 Прокрути выше — карточка сравнения ещё там.\n"
        "Или сделай новый запрос.",
        reply_markup=MAIN_KEYBOARD,
    )


@router.callback_query(F.data == "new_search")
async def cb_new_search(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "🔍 Напиши название ЖК или опиши что ищешь:\n"
        "<i>«2-комн до 50 млн рядом с метро»</i>",
        parse_mode="HTML",
        reply_markup=MAIN_KEYBOARD,
    )


@router.callback_query(F.data.startswith("view_saved:"))
async def cb_view_saved(callback: CallbackQuery):
    """Просмотр сохранённого ЖК."""
    await callback.answer()
    user_id = callback.from_user.id
    idx     = int(callback.data.split(":")[1])
    saved   = await get_favorites(user_id)
    if idx >= len(saved):
        await callback.answer("Не найдено.", show_alert=True)
        return

    zhk_data = saved[idx]
    text = (
        f"🏢 <b>{zhk_data['zhk_name']}</b>\n"
        f"📍 {zhk_data.get('address', '')}\n"
        f"⭐ Рейтинг: {zhk_data.get('score', 0)}/5\n"
        f"🗓 Сохранено: {zhk_data['saved_at'][:10]}\n\n"
        "Напиши название ЖК ещё раз, чтобы получить полный отчёт."
    )
    await callback.message.answer(text, parse_mode="HTML")


@router.callback_query(F.data == "clear_saved")
async def cb_clear_saved(callback: CallbackQuery):
    await callback.answer()
    await clear_favorites(callback.from_user.id)
    await callback.message.edit_text("🗑 Список избранного очищен.")


# ─────────────────────────────────────────────────────────────────────────────
# Вспомогательные функции
# ─────────────────────────────────────────────────────────────────────────────

async def _show_saved(message: Message, user_id: int):
    saved = await get_favorites(user_id)
    if not saved:
        await message.answer(
            "❤️ Список избранного пуст.\n\n"
            "Нажми <b>«Сохранить»</b> под карточкой ЖК после AI-подбора.",
            parse_mode="HTML",
        )
        return
    text = f"❤️ <b>Сохранённые ЖК ({len(saved)}):</b>\n\n"
    for i, f in enumerate(saved, 1):
        text += f"{i}. {f['zhk_name']} — ⭐{f.get('score', 0)}/5\n"
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=saved_list_keyboard(saved),
    )


def _clean_name(name: str) -> str:
    """Убирает суффиксы типа ', жилой комплекс'."""
    suffixes = [
        ", жилой комплекс", ", жилой дом", ", жк",
        " жилой комплекс", " жилой дом",
    ]
    lower = name.lower()
    for s in suffixes:
        if lower.endswith(s):
            return name[: len(name) - len(s)].strip().rstrip(",")
    return name


def _build_full_report(data: dict, from_cache: bool = False) -> str:
    """Строит полный текстовый отчёт по ЖК."""
    zhk_name      = _clean_name(data.get("name", ""))
    address       = data.get("address", "")
    rating_2gis   = data.get("rating", 0)
    reviews_count = data.get("reviews_count", 0)
    lat, lon      = data.get("lat"), data.get("lon")
    score         = data.get("score", 0)
    pos_pct       = data.get("pos_pct", 0)
    neg_pct       = data.get("neg_pct", 0)
    total         = data.get("total", len(data.get("reviews", [])))
    summary       = data.get("summary", "")
    gee_data      = data.get("gee_data", {})
    infra         = data.get("infra", {})
    news          = data.get("news", [])
    prices        = data.get("prices", {})

    stars      = get_stars(score)
    twogis_id  = data.get("id", "")
    twogis_url = f"https://2gis.kz/almaty/firm/{twogis_id}" if twogis_id else ""

    header = f"🏢 <b>{zhk_name}</b>\n"
    if address:
        header += f"📍 {address}\n"
    if rating_2gis:
        rating_line = f"⭐ 2GIS рейтинг: <b>{rating_2gis}</b>"
        if reviews_count:
            if twogis_url:
                rating_line += f' (<a href="{twogis_url}">{reviews_count} отзывов</a>)'
            else:
                rating_line += f" ({reviews_count} отзывов)"
        header += rating_line + "\n"
    if from_cache:
        header += "<i>(из кэша)</i>\n"

    sentiment_block = ""
    if total > 0:
        sentiment_block = (
            f"\n📊 <b>Анализ отзывов ({total} шт.)</b>\n"
            f"  {stars}  <b>{score}/5</b>\n"
            f"  👍 Позитивных: {pos_pct}%\n"
            f"  👎 Негативных: {neg_pct}%\n"
        )

    summary_block = f"\n🤖 <b>Резюме ИИ:</b>\n{summary}\n" if summary else ""
    prices_block  = "\n" + format_prices(prices) + "\n" if prices else ""
    infra_block   = "\n" + format_infrastructure(infra) if infra else ""

    construction_year = gee_data.get("construction_year") if gee_data else None
    seismic       = estimate_seismic(construction_year)
    seismic_block = format_seismic(seismic)

    gee_block = ""
    if gee_data:
        gee_block = "\n" + format_history_message(gee_data, zhk_name)
    elif lat and lon:
        gee_block = (
            "\n🛰 <b>История участка:</b>\n"
            "<i>Координаты не определены — история недоступна.</i>\n"
        )

    news_block = format_news(news, zhk_name) if news else ""

    full = (
        header
        + sentiment_block
        + summary_block
        + prices_block
        + infra_block
        + seismic_block
        + gee_block
        + news_block
    )

    if len(full) > 4000:
        full = full[:3990] + "\n..."

    return full


async def _send_full_report(message: Message, data: dict, from_cache: bool = False):
    """Отправляет полный отчёт по ЖК (прямой поиск)."""
    lat = data.get("lat")
    lon = data.get("lon")
    zhk_name = _clean_name(data.get("name", ""))

    # Сначала пробуем отправить спутниковый снимок
    if lat and lon:
        img_bytes = await get_satellite_image(lat, lon)
        if img_bytes:
            timelapse_url = (
                f"https://earthengine.google.com/timelapse/"
                f"#v={lat:.6f},{lon:.6f},17,latLng&t=0.55"
            )
            caption = (
                f"🛰 <b>{zhk_name}</b> — спутниковый снимок\n"
                f'<a href="{timelapse_url}">📽 История участка с 1984 года →</a>'
            )
            try:
                await message.answer_photo(
                    BufferedInputFile(img_bytes, filename="satellite.jpg"),
                    caption=caption,
                    parse_mode="HTML",
                )
            except Exception:
                pass  # если фото не прошло — продолжаем без него

    text = _build_full_report(data, from_cache)
    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)
