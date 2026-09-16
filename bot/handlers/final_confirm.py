"""عرض الملخص النهائي (فورم + عنوان) وتأكيد الحجز النهائي وإرساله للإدارة."""
from datetime import datetime

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes, ConversationHandler

from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.database import SessionLocal
from ..services import form_engine, order_service
from . import address, engine_ui


def build_final_summary_text(order_number: str, form_answers: dict, address_answers: dict) -> str:
    fields = form_engine.load_questions()
    applicable_form = form_engine.applicable_answered_fields(fields, form_answers)

    lines = [texts.FINAL_SUMMARY_HEADER]
    lines.append("*🎓 بيانات مستلزمات التخرج:*")
    for field in applicable_form:
        value = form_engine.format_answer_value(form_answers.get(field["key"]))
        lines.append(f"• {field['label']}: {value}")

    lines.append("")
    lines.append("*📦 بيانات التوصيل:*")
    for field in c.ADDRESS_FIELDS:
        if field["key"] not in address_answers:
            continue
        if field["key"] == "location":
            answer = address_answers.get("location")
            value = "📍 تم تحديد الموقع" if answer and answer.get("value") else texts.VALUE_EMPTY
        else:
            value = form_engine.format_answer_value(address_answers.get(field["key"]))
        lines.append(f"• {field['label']}: {value}")

    lines.append("")
    lines.append(f"🧾 رقم الطلب: *{order_number}*")
    lines.append(f"🕒 تاريخ الطلب: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    return "\n".join(lines)


async def show_final_review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    context.user_data["stage"] = "final_review"
    order_id = context.user_data["order_id"]

    with SessionLocal() as session:
        order = crud.get_order_by_id(session, order_id)
        order_number = order.order_number

    text = build_final_summary_text(
        order_number,
        context.user_data.get("form_answers", {}),
        context.user_data.get("address_answers", {}),
    )

    if update.callback_query:
        await update.callback_query.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboards.final_review_keyboard())
    else:
        await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboards.final_review_keyboard())
    return c.State.FINAL_REVIEW


async def final_confirm_action(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    order_id = context.user_data["order_id"]
    address_answers = context.user_data.get("address_answers", {})

    with SessionLocal() as session:
        order = crud.get_order_by_id(session, order_id)

        address_data = _address_answers_to_db_fields(address_answers)
        crud.save_address(session, order, address_data)
        crud.confirm_order(session, order)

        order_number = order.order_number
        fields = form_engine.load_questions()
        form_answers = context.user_data.get("form_answers", {})

        await query.message.reply_text(
            texts.BOOKING_SUCCESS.format(order_number=order_number), parse_mode=ParseMode.MARKDOWN
        )

        try:
            await order_service.send_order_to_admin(context.bot, session, order, fields, form_answers)
        except Exception:  # لا نكسر تجربة الطالب إذا صار خطأ بإرسال نسخة الإدارة
            import logging
            logging.getLogger(__name__).exception("فشل إرسال الطلب %s للإدارة", order_number)

    context.user_data.clear()
    return ConversationHandler.END


def _address_answers_to_db_fields(address_answers: dict) -> dict:
    data = {}
    for field in c.ADDRESS_FIELDS:
        key = field["key"]
        answer = address_answers.get(key)
        if not answer:
            continue
        if key == "location":
            value = answer.get("value")
            if value:
                lat_str, lng_str = value.split(",")
                data["location_lat"] = float(lat_str)
                data["location_lng"] = float(lng_str)
        else:
            data[key] = answer.get("value")
    return data


async def final_edit_address(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    await update.callback_query.answer()
    return await address.show_edit_menu(update, context)


async def final_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    from . import cancel
    return await cancel.ask_cancel_confirmation(update, context)
