"""أمر /start - نقطة الدخول: ترحيب، أو اقتراح إكمال طلب سابق غير مكتمل."""
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.database import SessionLocal
from ..services import order_service
from . import form


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    telegram_user = update.effective_user

    with SessionLocal() as session:
        user = crud.get_or_create_user(session, telegram_user)
        draft = crud.get_draft_order(session, user)

    if draft is not None:
        context.user_data.clear()
        context.user_data["pending_draft_order_id"] = draft.id
        await update.message.reply_text(
            texts.RESUME_PROMPT.format(order_number=draft.order_number),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=keyboards.resume_keyboard(),
        )
        return c.State.RESUME_DECISION

    context.user_data.clear()
    await update.message.reply_text(
        texts.WELCOME, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboards.welcome_keyboard()
    )
    return c.State.RESUME_DECISION


async def handle_entry_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()
    telegram_user = update.effective_user

    if query.data == c.CB_START_REGISTER:
        with SessionLocal() as session:
            user = crud.get_or_create_user(session, telegram_user)
            order = crud.create_draft_order(session, user)
        context.user_data.clear()
        context.user_data["order_id"] = order.id
        return await form.start_form(update, context)

    if query.data == c.CB_RESTART:
        draft_id = context.user_data.get("pending_draft_order_id")
        with SessionLocal() as session:
            if draft_id:
                old_order = crud.get_order_by_id(session, draft_id)
                if old_order:
                    crud.discard_order(session, old_order)
            user = crud.get_or_create_user(session, telegram_user)
            order = crud.create_draft_order(session, user)
        context.user_data.clear()
        context.user_data["order_id"] = order.id
        await query.message.reply_text(texts.RESTARTED)
        return await form.start_form(update, context)

    if query.data == c.CB_RESUME:
        draft_id = context.user_data.get("pending_draft_order_id")
        with SessionLocal() as session:
            order = crud.get_order_by_id(session, draft_id)
            form_answers = order_service.answers_dict_from_db(session, order)
        context.user_data.clear()
        context.user_data["order_id"] = order.id
        context.user_data["form_answers"] = form_answers
        return await form.start_form(update, context)

    return c.State.RESUME_DECISION
