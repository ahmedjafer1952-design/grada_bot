"""أوامر وأزرار خاصة بالإدارة: تغيير حالة الطلب، وتصدير الطلبات."""
import logging

from telegram import Update
from telegram.ext import ContextTypes

from config import settings

from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.database import SessionLocal
from ..services import export_service

logger = logging.getLogger(__name__)


def _is_admin(user_id: int) -> bool:
    return user_id in settings.ADMIN_USER_IDS


async def handle_status_change(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query

    if not _is_admin(query.from_user.id):
        await query.answer(texts.ADMIN_NOT_AUTHORIZED, show_alert=True)
        return

    # الصيغة: adm_status:<order_id>:<status_code>
    _, order_id_str, status_code = query.data.split(":")
    order_id = int(order_id_str)

    with SessionLocal() as session:
        order = crud.update_order_status(session, order_id, status_code)
        if order is None:
            await query.answer("الطلب غير موجود.", show_alert=True)
            return
        order_number = order.order_number
        telegram_id = order.user.telegram_id

    status_label = c.ORDER_STATUSES.get(status_code, status_code)
    await query.answer(f"تم التحديث إلى: {status_label}")

    # نحدّث نص الرسالة الأصلية بالإدارة عشان تظهر الحالة الجديدة بوضوح.
    # query.message.text نص عادي مُصيَّر (بدون رموز Markdown)، فنرسله بدون
    # parse_mode عشان أي رمز فيه (من جواب طالب) ما يكسر التنسيق من جديد.
    try:
        new_text = query.message.text + f"\n\n🔄 آخر تحديث للحالة: {status_label}"
        await query.message.edit_text(new_text, reply_markup=keyboards.admin_status_keyboard(order_id))
    except Exception:
        logger.exception("تعذر تحديث نص رسالة الإدارة بعد تغيير الحالة")

    # إشعار الطالب بالتحديث (اختياري - يُتجاهل الخطأ لو الطالب حاظر البوت)
    try:
        await context.bot.send_message(
            chat_id=telegram_id,
            text=texts.STUDENT_STATUS_NOTIFICATION.format(order_number=order_number, status=status_label),
        )
    except Exception:
        logger.info("تعذر إشعار الطالب %s بتحديث حالة الطلب", telegram_id)


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update.effective_user.id):
        await update.message.reply_text(texts.ADMIN_NOT_AUTHORIZED)
        return

    with SessionLocal() as session:
        path = export_service.export_to_excel(session)

    with open(path, "rb") as f:
        await update.message.reply_document(document=f, filename=path.split("\\")[-1].split("/")[-1])
