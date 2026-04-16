# AlmaHomeAI — Telegram бот для поиска ЖК в Алматы

AI-агент для поиска и сравнения жилых комплексов Алматы. Понимает запросы на естественном языке:
"Хочу 2-комнатную до 45 млн рядом со школой" → находит топ-3 ЖК → сравнивает → рекомендует.

## Возможности

- Поиск ЖК по названию или критериям (комнаты, бюджет, район, инфраструктура)
- AI-сравнение и рекомендация через LLaMA 3.3-70B (Groq)
- Цены с Krisha.kz с фильтрацией выбросов
- Инфраструктура вокруг ЖК (метро, школы, магазины, медицина) — Overpass + 2GIS
- Спутниковый снимок ЖК через Yandex Maps
- Анализ отзывов через RuBERT (sentiment analysis)
- Сохранение избранных ЖК

## Требования

- Python 3.10 — 3.12 (рекомендуется 3.11)
- Аккаунты и API-ключи (см. ниже)

> **Python 3.13 не поддерживается** — torch ещё нестабилен на 3.13.

## Настройка

### 1. Получи API-ключи

| Сервис | Где получить | Зачем |
|--------|-------------|-------|
| Telegram Bot Token | [@BotFather](https://t.me/BotFather) → `/newbot` | Бот в Telegram |
| 2GIS API Key | [dashboard.2gis.com](https://dashboard.2gis.com) | Поиск ЖК и инфраструктура |
| Groq API Key | [console.groq.com](https://console.groq.com) | LLaMA 3.3-70B (бесплатно) |

### 2. Создай файл `.env`

Скопируй `.env.example` → `.env` и заполни:

```
TELEGRAM_BOT_TOKEN=1234567890:ABCdef...
TWOGIS_API_KEY=your_key_here
GROQ_API_KEY=gsk_...
```

## Запуск

### Windows

Двойной клик на `start.bat` — скрипт сам создаст venv и установит зависимости.

Или вручную в PowerShell:
```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python bot\main.py
```

### macOS / Linux

```bash
bash start.sh
```

Или вручную:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 bot/main.py
```

## Структура проекта

```
zhk-almaty-bot/
├── bot/
│   ├── main.py          # Точка входа, запуск бота
│   ├── handlers.py      # Обработчики сообщений и кнопок
│   ├── agent.py         # AI-агент: парсинг запросов, поиск, сравнение
│   └── keyboards.py     # Inline-клавиатуры
├── scrapers/
│   ├── twogis.py        # 2GIS — поиск ЖК, координаты, отзывы
│   ├── prices.py        # Krisha.kz — цены квартир
│   ├── infrastructure.py # Overpass + 2GIS — инфраструктура
│   └── earth_engine.py  # Спутниковые снимки (Yandex Maps)
├── ml/
│   └── sentiment.py     # RuBERT — анализ тональности отзывов
├── db/
│   └── database.py      # SQLite: кэш (24ч) + избранные ЖК
├── .env.example         # Шаблон переменных окружения
├── requirements.txt
├── start.sh             # Запуск macOS/Linux
└── start.bat            # Запуск Windows
```

## Технологии

- **aiogram 3.x** — Telegram бот
- **Groq / LLaMA 3.3-70B** — понимание запросов и сравнение ЖК
- **RuBERT** (blanchefort/rubert-base-cased-sentiment) — анализ отзывов на русском
- **2GIS Catalog API** — данные о ЖК в Алматы
- **Overpass API** — бесплатная инфраструктура (OpenStreetMap)
- **Yandex Static Maps** — спутниковые снимки
- **SQLite + aiosqlite** — локальная БД с кэшем
