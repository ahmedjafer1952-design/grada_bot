"""إلغاء الطلب الحالي - سواء عبر أمر /cancel أو زر "إلغاء الطلب" بأي مرحلة."""
from telegram import ReplyKeyboardRemove, Update
from telegram.ext import ContextTypes, ConversationHandler

from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.database import SessionLocal


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State | int:
    if "order_id" not in context.user_data:
        await update.message.reply_text(texts.NOTHING_TO_CANCEL)
        return ConversationHandler.END
    return await ask_cancel_confirmation(update, context)


async def ask_cancel_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(
            texts.CANCEL_CONFIRM_PROMPT, reply_markup=keyboards.cancel_confirm_keyboard()
        )
    else:
        await update.message.reply_text(
            texts.CANCEL_CONFIRM_PROMPT, reply_markup=keyboards.cancel_confirm_keyboard()
        )
    return c.State.CANCEL_CONFIRM


async def cancel_yes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    order_id = context.user_data.get("order_id")
    if order_id:
        with SessionLocal() as session:
            order = crud.get_order_by_id(session, order_id)
            if order:
                crud.discard_order(session, order)

    context.user_data.clear()
    await query.message.reply_text(texts.CANCELLED_DONE, reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


async def cancel_no(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State | int:
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(texts.CANCEL_ABORTED)

    stage = context.user_data.get("stage")
    return_state = c.STAGE_TO_STATE.get(stage)
    if return_state is None:
        # ما نعرف نرجعه وين بالضبط - نخليه يبدأ من جديد بأمان
        context.user_data.clear()
        await query.message.reply_text("اكتب /start لتبدأ من جديد.")
        return ConversationHandler.END

    await _redisplay(update, context, stage)
    return return_state


async def _redisplay(update: Update, context: ContextTypes.DEFAULT_TYPE, stage: str) -> None:
    """يعيد عرض نفس الشاشة اللي كان فيها المستخدم قبل ما يفتح تأكيد الإلغاء."""
    from . import address, final_confirm, form

    if stage == "form_question":
        field = None
        from ..services import form_engine
        answers = context.user_data.get("form_answers", {})
        field = form_engine.next_pending_field(form_engine.load_questions(), answers)
        if field:
            from . import engine_ui
            await engine_ui.ask_field(update, context, "form", field)
    elif stage == "form_review":
        await form.show_summary(update, context)
    elif stage == "form_edit_pick":
        await form.show_edit_menu(update, context)
    elif stage == "address_question":
        from ..services import form_engine
        from . import engine_ui
        answers = context.user_data.get("address_answers", {})
        field = form_engine.next_pending_field(c.ADDRESS_FIELDS, answers)
        if field:
            await engine_ui.ask_field(update, context, "address", field)
    elif stage == "address_edit_pick":
        await address.show_edit_menu(update, context)
    elif stage == "final_review":
        await final_confirm.show_final_review(update, context)
