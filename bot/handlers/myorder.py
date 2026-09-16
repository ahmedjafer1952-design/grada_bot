"""أمر /myorder - يعرض آخر طلب للطالب وحالته الحالية."""
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from .. import constants as c
from .. import texts
from ..db import crud
from ..db.database import SessionLocal
from ..services import form_engine, order_service
from . import final_confirm


async def myorder_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as session:
        order = crud.get_latest_active_order_for_user(session, update.effective_user.id)
        if order is None:
            await update.message.reply_text(texts.MY_ORDER_NONE)
            return

        form_answers = order_service.answers_dict_from_db(session, order)
        address = crud.get_address(session, order)
        address_answers = order_service.address_dict_from_db(address)
        status_label = c.ORDER_STATUSES.get(order.status, order.status)

    if order.status == "draft":
        fields = form_engine.load_questions()
        applicable = form_engine.applicable_answered_fields(fields, form_answers)
        text = form_engine.build_summary_text(texts.MY_ORDER_HEADER, applicable, form_answers)
        text += f"\n\nالحالة: {status_label}\n(الطلب لسا ما اكتمل - اكتب /start لتكمله)"
    else:
        text = final_confirm.build_final_summary_text(order.order_number, form_answers, address_answers)
        text += f"\n\nالحالة الحالية: {status_label}"

    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
