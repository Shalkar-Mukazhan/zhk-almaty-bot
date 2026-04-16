"""
Inline-клавиатуры для AI-агента.
Используются при сравнении ЖК и просмотре деталей.
"""
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def comparison_keyboard(complexes: list[dict]) -> InlineKeyboardMarkup:
    """Кнопки под карточкой сравнения — подробнее по каждому ЖК."""
    buttons = []
    for i, zhk in enumerate(complexes):
        name = zhk.get("name", f"Вариант {i+1}")
        # Обрезаем название чтобы кнопка не была слишком длинной
        short = name[:28] + "…" if len(name) > 28 else name
        buttons.append([
            InlineKeyboardButton(
                text=f"📋 {short}",
                callback_data=f"zhk_detail:{i}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🔍 Новый поиск", callback_data="new_search")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def detail_keyboard(idx: int, krisha_url: str = "", is_saved: bool = False) -> InlineKeyboardMarkup:
    """Кнопки под карточкой одного ЖК: сохранить, Krisha, назад."""
    save_text = "✅ Сохранено" if is_saved else "❤️ Сохранить"
    buttons = [
        [InlineKeyboardButton(
            text=save_text,
            callback_data=f"save_zhk:{idx}",
        )],
    ]
    if krisha_url:
        buttons.append([
            InlineKeyboardButton(text="🏠 Объявления на Krisha →", url=krisha_url)
        ])
    buttons.append([
        InlineKeyboardButton(text="⬅️ Назад к сравнению", callback_data="back_compare")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def saved_list_keyboard(saved: list[dict]) -> InlineKeyboardMarkup:
    """Кнопки для просмотра сохранённых ЖК."""
    buttons = []
    for i, zhk in enumerate(saved):
        name  = zhk.get("name", f"ЖК #{i+1}")
        short = name[:28] + "…" if len(name) > 28 else name
        buttons.append([
            InlineKeyboardButton(
                text=f"🏢 {short}",
                callback_data=f"view_saved:{i}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🗑 Очистить список", callback_data="clear_saved")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
