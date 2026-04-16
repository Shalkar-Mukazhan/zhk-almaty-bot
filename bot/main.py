"""
Точка входа Telegram бота — ЖК Справочник Алматы.
Запуск: python bot/main.py
"""
import asyncio
import logging
import sys
import os

# Добавляем корень проекта в sys.path, чтобы импорты работали при запуске
# как `python bot/main.py` из директории zhk-almaty-bot/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand, BotCommandScopeDefault

from handlers import router
from config import TELEGRAM_BOT_TOKEN
from db.database import init_db
from ml.sentiment import _load_model

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main():
    if not TELEGRAM_BOT_TOKEN:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN не задан. Создай файл .env и добавь токен бота."
        )

    # Инициализируем БД при старте
    await init_db()
    logger.info("База данных инициализирована.")

    # Прогреваем ML модель заранее (чтобы первый запрос не ждал)
    logger.info("Загружаю ML модель...")
    await asyncio.to_thread(_load_model)
    logger.info("ML модель готова.")

    bot = Bot(
        token=TELEGRAM_BOT_TOKEN,
        default=DefaultBotProperties(parse_mode="HTML"),
    )
    dp = Dispatcher()
    dp.include_router(router)

    # Регистрируем команды — появятся в меню "/" в Telegram
    await bot.set_my_commands(
        commands=[
            BotCommand(command="start",    description="🏠 Главная страница"),
            BotCommand(command="examples", description="🤖 Примеры AI-запросов"),
            BotCommand(command="saved",    description="❤️ Мои сохранённые ЖК"),
            BotCommand(command="help",     description="ℹ️ Как пользоваться"),
        ],
        scope=BotCommandScopeDefault(),
    )
    logger.info("Команды бота зарегистрированы.")

    logger.info("Бот запущен. Ожидаем сообщения...")
    await dp.start_polling(bot, skip_updates=True)


if __name__ == "__main__":
    asyncio.run(main())
