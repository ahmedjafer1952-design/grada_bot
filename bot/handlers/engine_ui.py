"""
الجسر بين محرك الأسئلة العام (form_engine) وواجهة تليكرام.
تستخدمه كل من form.py (أسئلة الفورم) و address.py (أسئلة العنوان)
عشان ما نكرر نفس المنطق مرتين.
"""
from telegram import Update
from telegram.ext import ContextTypes

from .. import constants as c
from .. import keyboards, texts, validators
from ..db import crud
from ..db.database import SessionLocal
from ..services import form_engine


def fields_for(source: str) -> list[dict]:
    if source == "form":
        # نعيد القراءة من الملف كل مرة عشان أي تعديل على questions.json ينطبق فورًا
        # على أي مستخدم يبدأ تسجيل جديد، بدون الحاجة لإعادة تشغيل البوت.
        return form_engine.load_questions()
    return c.ADDRESS_FIELDS


def answers_key_for(source: str) -> str:
    return "form_answers" if source == "form" else "address_answers"


def current_state_for(source: str) -> c.State:
    return c.State.FORM_QUESTION if source == "form" else c.State.ADDRESS_QUESTION


def validate_and_extract(field: dict, text: str) -> tuple[bool, str | None, str]:
    """يرجع (صحيح؟, القيمة الجاهزة للحفظ, رسالة الخطأ إن وجدت) - يستخدمها form.py و address.py."""
    field_type = field["type"]
    required = field.get("required", True)
    text = (text or "").strip()

    if not text:
        if required:
            return False, None, texts.ERR_REQUIRED_TEXT
        return True, None, ""

    if field_type == "number":
        if not validators.is_valid_positive_number(text):
            return False, None, texts.ERR_INVALID_NUMBER
        return True, text, ""

    if field_type == "phone":
        normalized = validators.normalize_iraqi_phone(text)
        if not normalized:
            return False, None, texts.ERR_INVALID_PHONE
        return True, normalized, ""

    if field_type in ("single_choice", "multi_choice", "yes_no", "location"):
        return False, None, texts.ERR_REQUIRED_CHOICE

    # text / photo_or_text / photo
    return True, text, ""


def get_current_field(context: ContextTypes.DEFAULT_TYPE) -> dict | None:
    source = context.user_data.get("active_source")
    key = context.user_data.get("active_field_key")
    if not source or not key:
        return None
    for field in fields_for(source):
        if field["key"] == key:
            return field
    return None


async def _send(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, **kwargs) -> None:
    if update.callback_query:
        await update.callback_query.message.reply_text(text, **kwargs)
    else:
        await update.message.reply_text(text, **kwargs)


async def ask_field(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    source: str,
    field: dict,
    editing: bool = False,
) -> None:
    context.user_data["active_source"] = source
    context.user_data["active_field_key"] = field["key"]
    context.user_data["editing"] = editing
    context.user_data["stage"] = "address_question" if source == "address" else "form_question"

    field_type = field["type"]
    text = field["question"]
    required = field.get("required", True)

    if field_type == "single_choice":
        await _send(update, context, text, reply_markup=keyboards.single_choice_keyboard(field["options"], include_skip=not required))
    elif field_type == "multi_choice":
        preselected: list[int] = []
        if editing:
            existing = context.user_data.get(answers_key_for(source), {}).get(field["key"])
            if existing and existing.get("value"):
                chosen_labels = existing["value"].split(form_engine.MULTI_CHOICE_SEPARATOR)
                preselected = [i for i, opt in enumerate(field["options"]) if opt in chosen_labels]
        context.user_data["multi_selection"] = preselected
        await _send(update, context, text, reply_markup=keyboards.multi_choice_keyboard(field["options"], preselected))
    elif field_type == "yes_no":
        await _send(update, context, text, reply_markup=keyboards.yes_no_keyboard(include_skip=not required))
    elif field_type == "location":
        await _send(update, context, text, reply_markup=keyboards.location_reply_keyboard(include_skip=not required))
    else:  # text / number / phone / photo_or_text / photo
        if required:
            await _send(update, context, text)
        else:
            await _send(update, context, text, reply_markup=keyboards.skip_only_keyboard())


async def advance(update: Update, context: ContextTypes.DEFAULT_TYPE, source: str) -> c.State | None:
    """يبحث عن أول سؤال ما انجاوب عليه بعد ويسأله. يرجع None إذا خلصت كل الأسئلة."""
    fields = fields_for(source)
    answers = context.user_data.get(answers_key_for(source), {})
    pending = form_engine.next_pending_field(fields, answers)
    if pending:
        await ask_field(update, context, source, pending, editing=False)
        return current_state_for(source)
    return None


async def save_and_advance(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    value_text: str | None = None,
    photo_file_id: str | None = None,
) -> c.State | None:
    field = get_current_field(context)
    source = context.user_data["active_source"]
    answers_key = answers_key_for(source)
    context.user_data.setdefault(answers_key, {})
    context.user_data[answers_key][field["key"]] = {"value": value_text, "photo_file_id": photo_file_id}

    if source == "form":
        order_id = context.user_data.get("order_id")
        if order_id:
            with SessionLocal() as session:
                order = crud.get_order_by_id(session, order_id)
                if order:
                    crud.upsert_answer(session, order, field["key"], field["label"], value_text, photo_file_id)

    context.user_data["editing"] = False
    return await advance(update, context, source)
