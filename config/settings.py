"""
تحميل كل إعدادات المشروع من ملف .env
لا تكتب أي قيمة سرية (توكن، آيدي) هنا مباشرة، خلها بملف .env فقط.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _get_int_list(name: str) -> list[int]:
    raw = os.getenv(name, "")
    result = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                result.append(int(part))
            except ValueError:
                print(f"⚠️ تحذير: القيمة '{part}' في {name} مو رقم صحيح، تم تجاهلها.")
    return result


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
ADMIN_USER_IDS = _get_int_list("ADMIN_USER_IDS")

# نموذج GRADA STORE الأصلي القابل للتعبئة تلقائيًا (راجع bot/services/pdf_fill_service.py)
SERVICE_PDF_PATH = BASE_DIR / os.getenv("SERVICE_PDF_PATH", "assets/pdf/service_info.pdf")

DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = BASE_DIR / "exports"
DATA_DIR.mkdir(exist_ok=True)
EXPORTS_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'bot.db').as_posix()}")
QUESTIONS_FILE = BASE_DIR / "config" / "questions.json"
PERSISTENCE_FILE = DATA_DIR / "bot_persistence.pickle"

USE_WEBHOOK = _get_bool("USE_WEBHOOK", False)
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")
PORT = int(os.getenv("PORT", "8080"))


def validate() -> None:
    """يتأكد من وجود كل الإعدادات الأساسية قبل تشغيل البوت، ويعطي رسالة عربية واضحة إذا ناقصة."""
    problems = []
    if not BOT_TOKEN or BOT_TOKEN.startswith("123456789"):
        problems.append("BOT_TOKEN غير موجود أو لسا القيمة الافتراضية من المثال. حطّ توكن البوت الحقيقي بملف .env")
    if not ADMIN_CHAT_ID:
        problems.append("ADMIN_CHAT_ID غير موجود بملف .env")
    if USE_WEBHOOK and not WEBHOOK_URL:
        problems.append("USE_WEBHOOK=true لكن WEBHOOK_URL فارغ بملف .env")
    if problems:
        message = "\n".join(f"  - {p}" for p in problems)
        raise RuntimeError(
            "❌ في مشكلة بإعدادات المشروع (ملف .env):\n" + message +
            "\n\nراجع ملف .env.example وتأكد إنك نسخته باسم .env وعبيت كل القيم."
        )
