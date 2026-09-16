"""مرحلة أسئلة بيانات التوصيل (العنوان)."""
from telegram import ReplyKeyboardRemove, Update
from telegram.ext import ContextTypes, ConversationHandler

from .. import constants as c
from .. import keyboards, texts
from ..services import form_engine
from . import engine_ui


async def start_address(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    context.user_data.setdefault("address_answers", {})
    next_state = await engine_ui.advance(update, context, "address")
    if next_state is None:
        from . import final_confirm
        return await final_confirm.show_final_review(update, context)
    return next_state


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    field = engine_ui.get_current_field(context)
    if field is None:
        await update.message.reply_text(texts.NO_ACTIVE_CONVERSATION)
        return ConversationHandler.END

    source = context.user_data["active_source"]
    text = update.message.text.strip()

    if text == texts.BTN_SKIP_TEXT:
        if field.get("required", True):
            await update.message.reply_text(texts.ERR_REQUIRED_TEXT)
            return engine_ui.current_state_for(source)
        if field["type"] == "location":
            await update.message.reply_text("تم تخطي مشاركة الموقع 👍", reply_markup=ReplyKeyboardRemove())
        next_state = await engine_ui.save_and_advance(update, context, value_text=None, photo_file_id=None)
        return await _resolve_next(update, context, source, next_state)

    ok, value, error = engine_ui.validate_and_extract(field, text)
    if not ok:
        await update.message.reply_text(error)
        return engine_ui.current_state_for(source)

    next_state = await engine_ui.save_and_advance(update, context, value_text=value, photo_file_id=None)
    return await _resolve_next(update, context, source, next_state)


async def handle_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    field = engine_ui.get_current_field(context)
    source = context.user_data.get("active_source", "address")

    if field is None or field["type"] != "location":
        return engine_ui.current_state_for(source)

    location = update.message.location
    value_text = f"{location.latitude},{location.longitude}"
    await update.message.reply_text("📍 تم استلام موقعك، شكرًا!", reply_markup=ReplyKeyboardRemove())

    next_state = await engine_ui.save_and_advance(update, context, value_text=value_text)
    return await _resolve_next(update, context, source, next_state)


async def _resolve_next(update: Update, context: ContextTypes.DEFAULT_TYPE, source: str, next_state):
    if next_state is not None:
        return next_state
    from . import final_confirm
    return await final_confirm.show_final_review(update, context)


# ---------------- تعديل حقل من حقول العنوان (من الملخص النهائي) ----------------

async def edit_pick_field(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()

    if query.data == c.CB_BACK_TO_FINAL:
        from . import final_confirm
        return await final_confirm.show_final_review(update, context)

    field_key = query.data[len(c.CB_EDIT_ADDR_PREFIX):]
    field = next((f for f in c.ADDRESS_FIELDS if f["key"] == field_key), None)
    if field is None:
        # الزر قديم ويشير لحقل انحذف من الإعدادات - نرجعه للملخص بأمان بدل ما نكسر
        from . import final_confirm
        return await final_confirm.show_final_review(update, context)
    await engine_ui.ask_field(update, context, "address", field, editing=True)
    return c.State.ADDRESS_QUESTION


async def show_edit_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    """يعرض قائمة حقول العنوان القابلة للتعديل، بدون الإجابة على أي callback query
    (يُستخدم أيضًا من cancel.py لإعادة عرض نفس الشاشة بعد إلغاء الإلغاء)."""
    context.user_data["stage"] = "address_edit_pick"

    answers = context.user_data.get("address_answers", {})
    applicable = form_engine.applicable_answered_fields(c.ADDRESS_FIELDS, answers)
    text = texts.ADDRESS_EDIT_PICK_FIELD_PROMPT
    keyboard = keyboards.edit_fields_keyboard(applicable, c.CB_EDIT_ADDR_PREFIX, c.CB_BACK_TO_FINAL)
    if update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=keyboard)
    else:
        await update.message.reply_text(text, reply_markup=keyboard)
    return c.State.ADDRESS_EDIT_PICK_FIELD
