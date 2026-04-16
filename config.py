import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN", "")
TWOGIS_API_KEY       = os.getenv("TWOGIS_API_KEY", "")
GROQ_API_KEY         = os.getenv("GROQ_API_KEY", "")
GEE_SERVICE_ACCOUNT  = os.getenv("GEE_SERVICE_ACCOUNT", "")
GEE_KEY_FILE         = os.getenv("GEE_KEY_FILE", "data/gee_key.json")

# Алматы bbox для фильтрации
ALMATY_LAT = 43.2220
ALMATY_LON = 76.8512
