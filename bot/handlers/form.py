"""مرحلة أسئلة الفورم (بيانات مستلزمات التخرج) - من أول سؤال لين عرض الملخص والتأكيد."""
import logging
import tempfile
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes, ConversationHandler

from config import settings

from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.database import SessionLocal
from ..services import form_engine, order_service, pdf_fill_service
from . import engine_ui

logger = logging.getLogger(__name__)


async def start_form(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    """يبدأ بأول سؤال بالفورم. يُستدعى بعد إنشاء/استرجاع الطلب المسودة."""
    context.user_data.setdefault("form_answers", {})
    next_state = await engine_ui.advance(update, context, "form")
    if next_state is None:
        # نظريًا ما يصير (يعني كل الأسئلة كانت مجاوبة من قبل) - نروح مباشرة للملخص
        return await show_summary(update, context)
    return next_state


async def show_summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    context.user_data["stage"] = "form_review"
    fields = form_engine.load_questions()
    answers = context.user_data.get("form_answers", {})
    applicable = form_engine.applicable_answered_fields(fields, answers)
    text = form_engine.build_summary_text(
        texts.FORM_SUMMARY_HEADER, applicable, answers, texts.FORM_SUMMARY_FOOTER
    )
    if update.callback_query:
        await update.callback_query.message.reply_text(
            text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboards.review_menu_keyboard()
        )
    else:
        await update.message.reply_text(
            text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboards.review_menu_keyboard()
        )
    return c.State.REVIEW_MENU


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    field = engine_ui.get_current_field(context)
    if field is None:
        await update.message.reply_text(texts.NO_ACTIVE_CONVERSATION)
        return ConversationHandler.END

    source = context.user_data["active_source"]

    if update.message.text.strip() == texts.BTN_SKIP_TEXT:
        if field.get("required", True):
            await update.message.reply_text(texts.ERR_REQUIRED_TEXT)
            return engine_ui.current_state_for(source)
        next_state = await engine_ui.save_and_advance(update, context, value_text=None, photo_file_id=None)
        return await _resolve_next(update, context, source, next_state)

    ok, value, error = engine_ui.validate_and_extract(field, update.message.text)
    if not ok:
        await update.message.reply_text(error)
        return engine_ui.current_state_for(source)

    next_state = await engine_ui.save_and_advance(update, context, value_text=value, photo_file_id=None)
    return await _resolve_next(update, context, source, next_state)


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    field = engine_ui.get_current_field(context)
    if field is None:
        await update.message.reply_text(texts.NO_ACTIVE_CONVERSATION)
        return ConversationHandler.END

    source = context.user_data["active_source"]

    if field["type"] not in ("photo_or_text", "photo"):
        await update.message.reply_text(texts.ERR_UNEXPECTED_PHOTO)
        return engine_ui.current_state_for(source)

    photo_file_id = update.message.photo[-1].file_id
    caption = (update.message.caption or "").strip() or None
    next_state = await engine_ui.save_and_advance(update, context, value_text=caption, photo_file_id=photo_file_id)
    return await _resolve_next(update, context, source, next_state)


async def handle_choice_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()
    field = engine_ui.get_current_field(context)
    source = context.user_data["active_source"]

    idx = int(query.data.split(":")[-1])
    option = field["options"][idx]
    next_state = await engine_ui.save_and_advance(update, context, value_text=option)
    return await _resolve_next(update, context, source, next_state)


async def handle_multi_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    field = engine_ui.get_current_field(context)
    source = context.user_data["active_source"]

    idx = int(query.data[len(c.CB_MULTI_TOGGLE_PREFIX):])
    selection = context.user_data.setdefault("multi_selection", [])
    if idx in selection:
        selection.remove(idx)
    else:
        selection.append(idx)

    await query.answer()
    await query.edit_message_reply_markup(reply_markup=keyboards.multi_choice_keyboard(field["options"], selection))
    return engine_ui.current_state_for(source)


async def handle_multi_done_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    field = engine_ui.get_current_field(context)
    source = context.user_data["active_source"]
    selection = context.user_data.get("multi_selection", [])

    if not selection and field.get("required", True):
        await query.answer(texts.ERR_MULTI_NEED_ONE, show_alert=True)
        return engine_ui.current_state_for(source)

    await query.answer()
    chosen_labels = [field["options"][i] for i in sorted(selection)]
    value = form_engine.MULTI_CHOICE_SEPARATOR.join(chosen_labels) if chosen_labels else None
    context.user_data.pop("multi_selection", None)
    next_state = await engine_ui.save_and_advance(update, context, value_text=value)
    return await _resolve_next(update, context, source, next_state)


async def handle_yes_no_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()
    source = context.user_data["active_source"]

    value = texts.VALUE_YES if query.data == c.CB_YES else texts.VALUE_NO
    next_state = await engine_ui.save_and_advance(update, context, value_text=value)
    return await _resolve_next(update, context, source, next_state)


async def handle_skip_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    field = engine_ui.get_current_field(context)
    source = context.user_data["active_source"]

    if field.get("required", True):
        await query.answer(texts.ERR_REQUIRED_CHOICE, show_alert=True)
        return engine_ui.current_state_for(source)

    await query.answer()
    next_state = await engine_ui.save_and_advance(update, context, value_text=None, photo_file_id=None)
    return await _resolve_next(update, context, source, next_state)


async def _resolve_next(update: Update, context: ContextTypes.DEFAULT_TYPE, source: str, next_state):
    if next_state is not None:
        return next_state
    if source == "form":
        return await show_summary(update, context)
    # source == "address" -> العنوان خلص أسئلته، ننتقل للملخص النهائي (final_confirm.py)
    from . import final_confirm
    return await final_confirm.show_final_review(update, context)


# ---------------- قائمة المراجعة (تأكيد / تعديل / إلغاء) ----------------

async def review_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()

    order_id = context.user_data["order_id"]
    form_answers = context.user_data.get("form_answers", {})
    with SessionLocal() as session:
        order = crud.get_order_by_id(session, order_id)
        order_number = order.order_number

    # نخبر الطالب فورًا إن العملية جارية (تحميل الصور وتوليد الملف ياخذ كم
    # ثانية)، عشان ما يحس إن البوت "علّگ" وهو ساكت.
    await query.message.reply_text(texts.PDF_GENERATING)

    pdf_sent = False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            photo_paths = await order_service.download_answer_photos(context.bot, form_answers, tmp_dir)
            output_path = tmp_dir / f"{order_number}.pdf"
            pdf_fill_service.generate_filled_pdf(order_number, form_answers, photo_paths, str(output_path))

            # نحاول مرتين قبل ما نستسلم - أغلب حالات الفشل مجرد Timeout مؤقت
            # بالشبكة (رفع ملف فيه صور ياخذ وقت)، مو خطأ حقيقي بالملف نفسه.
            last_error = None
            for attempt in range(2):
                try:
                    with open(output_path, "rb") as f:
                        await context.bot.send_document(
                            chat_id=update.effective_chat.id, document=f, filename=f"{order_number}.pdf"
                        )
                    pdf_sent = True
                    break
                except Exception as err:  # noqa: BLE001
                    last_error = err
                    logger.warning("محاولة %s لإرسال PDF الطلب %s فشلت: %s", attempt + 1, order_number, err)
            if pdf_sent:
                await query.message.reply_text(texts.PDF_INTRO)
            elif last_error:
                raise last_error
    except FileNotFoundError:
        logger.warning("ملف نموذج الـ PDF الأصلي غير موجود بالمسار المحدد بـ SERVICE_PDF_PATH: %s", settings.SERVICE_PDF_PATH)
    except Exception:
        logger.exception("فشل إنشاء أو إرسال نسخة الـ PDF المعبأة للطلب %s", order_number)

    if not pdf_sent:
        await query.message.reply_text(texts.PDF_MISSING_FALLBACK)

    await query.message.reply_text(texts.ADDRESS_INTRO)

    context.user_data.setdefault("address_answers", {})
    from . import address
    return await address.start_address(update, context)


async def show_edit_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    """يعرض قائمة الحقول القابلة للتعديل، بدون الإجابة على أي callback query
    (يُستخدم أيضًا من cancel.py لإعادة عرض نفس الشاشة بعد إلغاء الإلغاء)."""
    context.user_data["stage"] = "form_edit_pick"

    fields = form_engine.load_questions()
    answers = context.user_data.get("form_answers", {})
    applicable = form_engine.applicable_answered_fields(fields, answers)
    text = texts.EDIT_PICK_FIELD_PROMPT
    keyboard = keyboards.edit_fields_keyboard(applicable, c.CB_EDIT_FIELD_PREFIX, c.CB_BACK_TO_SUMMARY)
    if update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=keyboard)
    else:
        await update.message.reply_text(text, reply_markup=keyboard)
    return c.State.EDIT_PICK_FIELD


async def review_edit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    await update.callback_query.answer()
    return await show_edit_menu(update, context)


async def edit_pick_field(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    query = update.callback_query
    await query.answer()

    if query.data == c.CB_BACK_TO_SUMMARY:
        return await show_summary(update, context)

    field_key = query.data[len(c.CB_EDIT_FIELD_PREFIX):]
    field = next((f for f in form_engine.load_questions() if f["key"] == field_key), None)
    if field is None:
        # الزر قديم ويشير لحقل انحذف من questions.json - نرجعه للملخص بأمان
        return await show_summary(update, context)
    await engine_ui.ask_field(update, context, "form", field, editing=True)
    return c.State.FORM_QUESTION


async def review_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> c.State:
    from . import cancel
    return await cancel.ask_cancel_confirmation(update, context)
