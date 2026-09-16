"""أمر /help - يعمل بأي وقت حتى أثناء التسجيل، بدون ما يقاطع التسجيل الجاري."""
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from .. import texts


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(texts.HELP_TEXT, parse_mode=ParseMode.MARKDOWN)
