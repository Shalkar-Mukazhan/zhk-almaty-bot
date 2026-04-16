"""
Новости о ЖК через Google News RSS (бесплатно, без API ключа).
"""
import httpx
import re
from datetime import datetime


RSS_URL = "https://news.google.com/rss/search"


async def get_news(zhk_name: str, limit: int = 3) -> list[dict]:
    """
    Ищет свежие новости о ЖК в Google News.
    Возвращает список {title, url, date}.
    """
    # Очищаем название от лишних слов
    clean_name = zhk_name.replace("жилой комплекс", "").replace("жилой дом", "").strip().strip(",")

    query = f"{clean_name} Алматы жилой комплекс"

    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            resp = await client.get(RSS_URL, params={
                "q":  query,
                "hl": "ru",
                "gl": "KZ",
                "ceid": "KZ:ru",
            })
            if resp.status_code != 200:
                return []
            xml = resp.content.decode("utf-8", errors="ignore")
    except Exception:
        return []

    # Парсим RSS вручную (без lxml)
    items = re.findall(r"<item>(.*?)</item>", xml, re.DOTALL)
    news = []

    for item in items[:limit]:
        title_m = re.search(r"<title><!\[CDATA\[(.*?)\]\]></title>", item)
        link_m  = re.search(r"<link>(.*?)</link>", item)
        date_m  = re.search(r"<pubDate>(.*?)</pubDate>", item)

        if not title_m or not link_m:
            continue

        title = title_m.group(1).strip()
        url   = link_m.group(1).strip()
        date  = date_m.group(1).strip() if date_m else ""

        # Пробуем распарсить дату
        try:
            dt = datetime.strptime(date, "%a, %d %b %Y %H:%M:%S %Z")
            date_str = dt.strftime("%d.%m.%Y")
        except Exception:
            date_str = ""

        # Фильтруем: берём только если в заголовке есть ключевые слова
        title_lower = title.lower()
        if any(w in title_lower for w in [
            clean_name.lower(), "жк", "жилой", "алматы", "almaty", "недвижимость"
        ]):
            news.append({"title": title, "url": url, "date": date_str})

    return news


def format_news(news: list[dict], zhk_name: str) -> str:
    """Форматирует новости для Telegram (HTML)."""
    if not news:
        return ""

    lines = [f"\n📰 <b>Новости:</b>"]
    for item in news:
        date_str = f" <i>({item['date']})</i>" if item["date"] else ""
        lines.append(f'  • <a href="{item["url"]}">{item["title"][:70]}</a>{date_str}')

    return "\n".join(lines)
