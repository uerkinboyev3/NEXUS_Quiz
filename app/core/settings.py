
import os
from dotenv import load_dotenv

load_dotenv()

OWNER_TELEGRAM_ID = os.getenv("OWNER_TELEGRAM_ID")

if not OWNER_TELEGRAM_ID or not OWNER_TELEGRAM_ID.isdigit():
    raise RuntimeError(
        "OWNER_TELEGRAM_ID .env faylida to'g'ri sozlanmagan."
    )

OWNER_TELEGRAM_ID = int(OWNER_TELEGRAM_ID)
