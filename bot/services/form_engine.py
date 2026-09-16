"""
محرك عام لإدارة أي قائمة أسئلة متسلسلة (يُستخدم لأسئلة الفورم من questions.json
ولأسئلة العنوان من constants.ADDRESS_FIELDS). هذا يخلي منطق البوت موحّد ومو مكرر.

بنية "answers" المستخدمة بكل مكان بالمشروع:
    {
        "field_key": {"value": "نص أو خيار", "photo_file_id": "AgAC... أو None"},
        ...
    }
"""
import json

from telegram.helpers import escape_markdown

from config import settings
from .. import texts


# الفاصل المستخدم لتخزين إجابات الاختيار المتعدد (multi_choice) كنص واحد
MULTI_CHOICE_SEPARATOR = "، "


def load_questions() -> list[dict]:
    with open(settings.QUESTIONS_FILE, encoding="utf-8") as f:
        return json.load(f)


def condition_met(field: dict, answers: dict) -> bool:
    """يتحقق هل شرط ظهور هذا السؤال متحقق (مثال: وشاح الأوكسفورد يظهر بس إذا البكج أمريكي)."""
    condition = field.get("condition")
    if not condition:
        return True
    dep_answer = answers.get(condition["field"])
    if not dep_answer:
        return False
    return dep_answer.get("value") in condition.get("in", [])


def next_pending_field(fields: list[dict], answers: dict) -> dict | None:
    """يرجع أول سؤال ما انجاوب عليه بعد (ومنطبق شرطه)، أو None إذا خلصت كل الأسئلة."""
    for field in fields:
        if not condition_met(field, answers):
            continue
        if field["key"] not in answers:
            return field
    return None


def applicable_answered_fields(fields: list[dict], answers: dict) -> list[dict]:
    """كل الأسئلة المنطبقة (شرطها تحقق) واللي انجاوب عليها فعلاً - تستخدم لعرض الملخص."""
    return [
        field
        for field in fields
        if condition_met(field, answers) and field["key"] in answers
    ]


def format_answer_value(answer: dict | None) -> str:
    """يحوّل جواب مخزّن لنص مقروء يُعرض بالملخص.

    كل الرسائل اللي تستخدم هذا الناتج تُرسل بصيغة Markdown، وجواب الطالب نص
    حر ممكن يحتوي رموز مثل * أو _ تكسر تنسيق Markdown وتمنع وصول الرسالة
    بالكامل (هذا صار فعليًا وسبب عدم وصول تفاصيل طلب للإدارة) - لذا نهرب
    (escape) أي رمز خاص بجواب الطالب قبل إدخاله بالنص.
    """
    if not answer:
        return texts.VALUE_EMPTY
    photo = answer.get("photo_file_id")
    value = answer.get("value")
    safe_value = escape_markdown(value, version=1) if value else None
    if photo and safe_value:
        return texts.VALUE_PHOTO_WITH_TEXT.format(text=safe_value)
    if photo:
        return texts.VALUE_PHOTO_ONLY
    return safe_value or texts.VALUE_EMPTY


def build_summary_text(header: str, fields: list[dict], answers: dict, footer: str = "") -> str:
    lines = [header]
    for field in fields:
        answer = answers.get(field["key"])
        value = format_answer_value(answer)
        lines.append(f"• *{field['label']}:* {value}")
    if footer:
        lines.append(footer)
    return "\n".join(lines)
