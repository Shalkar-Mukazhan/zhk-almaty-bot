"""
SQLite база данных — кэш ЖК, отзывов и результатов анализа.
Позволяет не делать повторные запросы к 2GIS/Groq/GEE, если данные свежие (TTL 24ч).
"""
import json
import aiosqlite
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "zhk_cache.db"
TTL_HOURS = 24  # часов до устаревания кэша

# ──────────────────────────────────────────────
# Инициализация
# ──────────────────────────────────────────────

async def init_db():
    """Создаёт таблицы при первом запуске."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS zhk (
                id          TEXT PRIMARY KEY,   -- ID из 2GIS
                name        TEXT NOT NULL,
                address     TEXT,
                lat         REAL,
                lon         REAL,
                rating      REAL,
                reviews_count INTEGER,
                updated_at  TEXT NOT NULL        -- ISO datetime
            );

            CREATE TABLE IF NOT EXISTS reviews (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                zhk_id      TEXT NOT NULL,
                text        TEXT NOT NULL,
                sentiment   TEXT,               -- позитивный/негативный/нейтральный
                rating      REAL,
                date        TEXT,
                author      TEXT,
                FOREIGN KEY (zhk_id) REFERENCES zhk(id)
            );

            CREATE TABLE IF NOT EXISTS analysis (
                zhk_id      TEXT PRIMARY KEY,
                score       REAL,
                pos_pct     INTEGER,
                neg_pct     INTEGER,
                summary     TEXT,               -- текст от Groq
                gee_json    TEXT,               -- JSON от GEE модуля
                updated_at  TEXT NOT NULL,
                FOREIGN KEY (zhk_id) REFERENCES zhk(id)
            );

            CREATE INDEX IF NOT EXISTS idx_reviews_zhk ON reviews(zhk_id);

            CREATE TABLE IF NOT EXISTS favorites (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                zhk_id     TEXT NOT NULL,
                zhk_name   TEXT NOT NULL,
                address    TEXT,
                score      REAL,
                saved_at   TEXT NOT NULL,
                UNIQUE(user_id, zhk_id)
            );

            CREATE INDEX IF NOT EXISTS idx_favorites_user ON favorites(user_id);
        """)
        await db.commit()


# ──────────────────────────────────────────────
# Чтение кэша
# ──────────────────────────────────────────────

def _is_fresh(updated_at: str) -> bool:
    """Проверяет что запись не старше TTL_HOURS."""
    try:
        dt = datetime.fromisoformat(updated_at)
        return datetime.utcnow() - dt < timedelta(hours=TTL_HOURS)
    except Exception:
        return False


async def get_cached_zhk(name: str) -> dict | None:
    """
    Ищет ЖК в кэше по названию (частичное совпадение).
    Возвращает полный словарь с анализом или None если кэш устарел/пуст.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        # Ищем ЖК по имени
        async with db.execute(
            "SELECT * FROM zhk WHERE name LIKE ? ORDER BY updated_at DESC LIMIT 1",
            (f"%{name}%",),
        ) as cur:
            zhk_row = await cur.fetchone()

        if not zhk_row or not _is_fresh(zhk_row["updated_at"]):
            return None

        zhk = dict(zhk_row)

        # Подтягиваем анализ
        async with db.execute(
            "SELECT * FROM analysis WHERE zhk_id = ?", (zhk["id"],)
        ) as cur:
            analysis_row = await cur.fetchone()

        if not analysis_row or not _is_fresh(analysis_row["updated_at"]):
            return None

        analysis = dict(analysis_row)

        # Подтягиваем отзывы
        async with db.execute(
            "SELECT text, sentiment, rating, date, author FROM reviews WHERE zhk_id = ?",
            (zhk["id"],),
        ) as cur:
            reviews = [dict(r) for r in await cur.fetchall()]

        return {
            **zhk,
            "score":    analysis["score"],
            "pos_pct":  analysis["pos_pct"],
            "neg_pct":  analysis["neg_pct"],
            "summary":  analysis["summary"],
            "gee_data": json.loads(analysis["gee_json"]) if analysis["gee_json"] else {},
            "reviews":  reviews,
        }


# ──────────────────────────────────────────────
# Запись в кэш
# ──────────────────────────────────────────────

async def save_zhk(
    info: dict,
    sentiment: dict,
    summary: str,
    gee: dict,
) -> None:
    """
    Сохраняет или обновляет данные о ЖК в кэш.

    Args:
        info:      результат scrapers.twogis.get_complex_info()
        sentiment: результат ml.sentiment.analyze_reviews()
        summary:   строка от ml.summarizer.summarize_reviews()
        gee:       результат scrapers.earth_engine.get_land_history()
    """
    zhk_id = str(info.get("id", info.get("name", "unknown")))
    now    = datetime.utcnow().isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        # Сохраняем ЖК
        await db.execute("""
            INSERT INTO zhk (id, name, address, lat, lon, rating, reviews_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                address=excluded.address,
                lat=excluded.lat,
                lon=excluded.lon,
                rating=excluded.rating,
                reviews_count=excluded.reviews_count,
                updated_at=excluded.updated_at
        """, (
            zhk_id,
            info.get("name", ""),
            info.get("address", ""),
            info.get("lat"),
            info.get("lon"),
            info.get("rating"),
            info.get("reviews_count", 0),
            now,
        ))

        # Сохраняем анализ
        await db.execute("""
            INSERT INTO analysis (zhk_id, score, pos_pct, neg_pct, summary, gee_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(zhk_id) DO UPDATE SET
                score=excluded.score,
                pos_pct=excluded.pos_pct,
                neg_pct=excluded.neg_pct,
                summary=excluded.summary,
                gee_json=excluded.gee_json,
                updated_at=excluded.updated_at
        """, (
            zhk_id,
            sentiment.get("score"),
            sentiment.get("pos_pct"),
            sentiment.get("neg_pct"),
            summary,
            json.dumps(gee, ensure_ascii=False),
            now,
        ))

        await db.commit()


# ──────────────────────────────────────────────
# Избранное
# ──────────────────────────────────────────────

async def save_favorite(user_id: int, zhk: dict) -> bool:
    """Сохраняет ЖК в избранное пользователя. Возвращает True если добавлено, False если уже есть."""
    zhk_id   = str(zhk.get("id", zhk.get("name", "unknown")))
    zhk_name = zhk.get("name", "")
    now      = datetime.utcnow().isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute("""
                INSERT INTO favorites (user_id, zhk_id, zhk_name, address, score, saved_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                user_id,
                zhk_id,
                zhk_name,
                zhk.get("address", ""),
                zhk.get("score", 0),
                now,
            ))
            await db.commit()
            return True
        except Exception:
            return False   # уже сохранено (UNIQUE constraint)


async def get_favorites(user_id: int) -> list[dict]:
    """Возвращает список избранных ЖК пользователя."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM favorites WHERE user_id = ? ORDER BY saved_at DESC",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def remove_favorite(user_id: int, zhk_id: str) -> None:
    """Удаляет ЖК из избранного."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM favorites WHERE user_id = ? AND zhk_id = ?",
            (user_id, zhk_id),
        )
        await db.commit()


async def clear_favorites(user_id: int) -> None:
    """Очищает всё избранное пользователя."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM favorites WHERE user_id = ?", (user_id,))
        await db.commit()


async def save_reviews(zhk_id: str, reviews: list[dict]) -> None:
    """Сохраняет отзывы (старые удаляет и пишет новые)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM reviews WHERE zhk_id = ?", (zhk_id,))

        await db.executemany("""
            INSERT INTO reviews (zhk_id, text, sentiment, rating, date, author)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [
            (
                zhk_id,
                r.get("text", ""),
                r.get("sentiment"),
                r.get("rating"),
                r.get("date"),
                r.get("author"),
            )
            for r in reviews
        ])

        await db.commit()


# --- Быстрый тест ---
if __name__ == "__main__":
    import asyncio

    async def test():
        await init_db()
        print(f"БД инициализирована: {DB_PATH}")

        # Тестовые данные
        fake_info = {
            "id": "test_001",
            "name": "ЖК Тест",
            "address": "ул. Тестовая, 1",
            "lat": 43.22, "lon": 76.85,
            "rating": 4.2,
            "reviews_count": 10,
        }
        fake_sentiment = {"score": 3.8, "pos_pct": 60, "neg_pct": 20, "total": 10}
        fake_gee = {"pre_build_type": "Поле", "construction_year": 2018}

        await save_zhk(fake_info, fake_sentiment, "Хороший ЖК в целом.", fake_gee)
        print("Данные сохранены.")

        cached = await get_cached_zhk("Тест")
        if cached:
            print(f"Кэш найден: {cached['name']}, score={cached['score']}")
        else:
            print("Кэш не найден.")

    asyncio.run(test())
