"""
نقطة تشغيل البوت. شغّل هذا الملف لتشغيل البوت:

    python run.py

يشتغل تلقائيًا بوضع polling (الأسهل للتشغيل المحلي والاستضافة على Railway/VPS).
لتشغيله بوضع webhook (مطلوب على Render مثلاً)، اضبط USE_WEBHOOK=true بملف .env.
"""
import logging

from telegram import Update

from bot.app import build_application
from bot.db.database import init_db
from config import settings

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def main() -> None:
    settings.validate()
    init_db()

    application = build_application()

    if settings.USE_WEBHOOK:
        logger.info("تشغيل البوت بوضع webhook على البورت %s", settings.PORT)
        application.run_webhook(
            listen="0.0.0.0",
            port=settings.PORT,
            url_path=settings.BOT_TOKEN,
            webhook_url=f"{settings.WEBHOOK_URL}/{settings.BOT_TOKEN}",
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        logger.info("تشغيل البوت بوضع polling...")
        application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
