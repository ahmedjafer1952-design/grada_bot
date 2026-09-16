"""منطق مرتبط بالطلب: إعادة بناء الأجوبة من قاعدة البيانات، وإرسال الطلب للإدارة."""
import logging
import tempfile
from pathlib import Path

from telegram import Bot
from telegram.constants import ParseMode
from telegram.helpers import escape_markdown

from config import settings
from .. import constants as c
from .. import keyboards, texts
from ..db import crud
from ..db.models import Address, Order

logger = logging.getLogger(__name__)


def _esc(value: str | None) -> str:
    return escape_markdown(value, version=1) if value else ""


async def download_answer_photos(bot: Bot, form_answers: dict, tmp_dir: Path) -> dict:
    """يحمّل كل صورة أرسلها الطالب (بواسطة file_id) لمجلد مؤقت، عشان نقدر
    ندرزها داخل نسخة الـ PDF المعبأة. يتجاهل بصمت أي صورة تعذر تحميلها."""
    paths: dict[str, str] = {}
    for key, answer in form_answers.items():
        file_id = answer.get("photo_file_id") if answer else None
        if not file_id:
            continue
        try:
            tg_file = await bot.get_file(file_id)
            local_path = tmp_dir / f"{key}.jpg"
            await tg_file.download_to_drive(str(local_path))
            paths[key] = str(local_path)
        except Exception:
            logger.exception("فشل تحميل صورة الحقل %s", key)
    return paths


def answers_dict_from_db(session, order: Order) -> dict:
    """يعيد بناء قاموس الأجوبة (بنفس شكل user_data) انطلاقًا من جدول answers.
    يُستخدم لو انفقد ملف الـ persistence وضل عندنا خط رجوع من قاعدة البيانات."""
    result = {}
    for answer in crud.get_answers(session, order):
        result[answer.field_key] = {
            "value": answer.value_text,
            "photo_file_id": answer.photo_file_id,
        }
    return result


def address_dict_from_db(address: Address | None) -> dict:
    if address is None:
        return {}
    mapping = {
        "full_name": address.full_name,
        "phone": address.phone,
        "governorate": address.governorate,
        "area": address.area,
        "nearest_landmark": address.nearest_landmark,
        "notes": address.notes,
    }
    result = {key: {"value": value, "photo_file_id": None} for key, value in mapping.items() if value is not None}
    if address.location_lat is not None and address.location_lng is not None:
        result["location"] = {
            "value": f"{address.location_lat}, {address.location_lng}",
            "photo_file_id": None,
        }
    return result


def build_admin_summary_text(order: Order, form_fields: list[dict], form_answers: dict, address: Address) -> str:
    from . import form_engine

    user = order.user
    lines = [
        texts.ADMIN_NEW_ORDER_HEADER,
        f"رقم الطلب: *{order.order_number}*",
        f"الحالة: {c.ORDER_STATUSES.get(order.status, order.status)}",
        f"التاريخ: {order.created_at.strftime('%Y-%m-%d %H:%M') if order.created_at else '-'}",
        "",
        f"👤 اسم تليكرام: {_esc(user.first_name)} {_esc(user.last_name)}".strip(),
        f"يوزر: @{_esc(user.username)}" if user.username else "يوزر: (بدون)",
        f"آيدي تليكرام: `{user.telegram_id}`",
        "",
        "*🎓 بيانات الفورم:*",
    ]
    applicable = form_engine.applicable_answered_fields(form_fields, form_answers)
    for field in applicable:
        value = form_engine.format_answer_value(form_answers.get(field["key"]))
        lines.append(f"• {field['label']}: {value}")

    lines.append("")
    lines.append("*📦 بيانات التوصيل:*")
    if address:
        lines.append(f"• الاسم: {_esc(address.full_name)}")
        lines.append(f"• الهاتف: {_esc(address.phone)}")
        lines.append(f"• المحافظة: {_esc(address.governorate)}")
        lines.append(f"• المنطقة: {_esc(address.area)}")
        lines.append(f"• أقرب نقطة دالة: {_esc(address.nearest_landmark)}")
        if address.notes:
            lines.append(f"• ملاحظات: {_esc(address.notes)}")
        if address.location_lat is not None:
            lines.append("• الموقع: تم إرساله (راح يوصلك بالأسفل 📍)")
    return "\n".join(lines)


async def send_order_to_admin(bot: Bot, session, order: Order, form_fields: list[dict], form_answers: dict) -> None:
    address = crud.get_address(session, order)
    summary_text = build_admin_summary_text(order, form_fields, form_answers, address)

    try:
        await bot.send_message(
            chat_id=settings.ADMIN_CHAT_ID,
            text=summary_text,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=keyboards.admin_status_keyboard(order.id),
        )
    except Exception:
        # شبكة أمان: حتى لو صار خطأ تنسيق ما توقعناه، لازم تفاصيل الطلب توصل
        # للإدارة بأي شكل - نعيد المحاولة كنص عادي بدون Markdown
        logger.exception("فشل إرسال ملخص الطلب %s بصيغة Markdown، إعادة المحاولة كنص عادي", order.order_number)
        await bot.send_message(
            chat_id=settings.ADMIN_CHAT_ID,
            text=summary_text.replace("*", "").replace("`", ""),
            reply_markup=keyboards.admin_status_keyboard(order.id),
        )

    # نرسل كل صورة أرفقها الطالب كرسالة منفصلة مع تسمية توضح أي سؤال تخصه
    from . import form_engine

    for field in form_engine.applicable_answered_fields(form_fields, form_answers):
        answer = form_answers.get(field["key"])
        if answer and answer.get("photo_file_id"):
            await bot.send_photo(
                chat_id=settings.ADMIN_CHAT_ID,
                photo=answer["photo_file_id"],
                caption=field["label"],
            )

    if address and address.location_lat is not None and address.location_lng is not None:
        await bot.send_location(
            chat_id=settings.ADMIN_CHAT_ID,
            latitude=address.location_lat,
            longitude=address.location_lng,
        )

    # نرسل نفس نموذج الـ PDF المعبأ اللي وصل الطالب - نسخة الإدارة أيضًا
    try:
        from . import pdf_fill_service

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            photo_paths = await download_answer_photos(bot, form_answers, tmp_dir)
            pdf_path = tmp_dir / f"{order.order_number}.pdf"
            pdf_fill_service.generate_filled_pdf(order.order_number, form_answers, photo_paths, str(pdf_path))
            with open(pdf_path, "rb") as f:
                await bot.send_document(
                    chat_id=settings.ADMIN_CHAT_ID, document=f, filename=f"{order.order_number}.pdf"
                )
    except Exception:
        logger.exception("فشل إرسال نسخة الـ PDF للإدارة للطلب %s", order.order_number)
