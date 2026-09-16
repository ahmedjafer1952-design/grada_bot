"""
تعبئة نموذج GRADA STORE الأصلي (assets/pdf/service_info.pdf) تلقائيًا بأجوبة الطالب،
وإنشاء نسخة PDF مخصصة لكل طلب تُرسل للطالب مباشرة بعد تأكيد معلوماته.

كيف اشتغلنا على الإحداثيات؟
لأن ملف الـ PDF الأصلي "مسطّح" (النص والأشكال محوّلة لرسومات وليست حقول تعبئة
حقيقية AcroForm)، ما نقدر نكتشف أماكن الحقول تلقائيًا 100%. سوّينا تحليل دقيق
لبيانات الرسم الداخلية (pymupdf get_drawings) لاستخراج إحداثيات كل مربع اختيار
ومربع صورة بالضبط، وتحققنا بصريًا (بتصدير كل صف كصورة ومقارنته) إن ترتيب
المربعات من اليسار لليمين يطابق تمامًا ترتيب الخيارات بملف questions.json.
لو تغيّر تصميم النموذج الأصلي مستقبلاً، لازم تعاد معايرة الإحداثيات بهذا الملف.
"""
from pathlib import Path

import pymupdf

from config import settings

from .form_engine import MULTI_CHOICE_SEPARATOR

FONT_PATH = settings.BASE_DIR / "assets" / "fonts" / "NotoNaskhArabic-Regular.ttf"
FONT_ARCHIVE = pymupdf.Archive(str(FONT_PATH.parent))
CSS = f'@font-face {{font-family: arb; src: url({FONT_PATH.name});}} * {{font-family: arb;}}'

MARK_COLOR = (0.75, 0.05, 0.05)  # أحمر غامق لعلامات الاختيار


def _rtl_html(text: str, font_size: int = 11, align: str = "right") -> str:
    text = (text or "").replace("<", "").replace(">", "").replace("&", "و")
    # ملاحظة مهمة: محرك insert_htmlbox يتعامل مع text-align بشكل "منطقي" وليس
    # "فيزيائي" مع فقرات dir="rtl" - يعني text-align:right يحاذي فعليًا لليسار!
    # لذا نعكس القيمة هنا عشان align="right" بدالتنا ينتج محاذاة يمين حقيقية
    # على الصفحة (تحققنا من هذا تجريبيًا بمقارنة صور مُصدّرة، مو تخمين).
    css_align = {"right": "left", "left": "right"}.get(align, align)
    return f'<p dir="rtl" style="font-size:{font_size}px; text-align:{css_align}; margin:0;">{text}</p>'


def _insert_text(page, rect: pymupdf.Rect, text: str, font_size: int = 11, align: str = "right") -> None:
    if not text:
        return
    page.insert_htmlbox(rect, _rtl_html(text, font_size, align), css=CSS, archive=FONT_ARCHIVE)


def _mark_choice(page, boxes: list[pymupdf.Rect], options: list[str], chosen: str | None) -> None:
    """يرسم علامة X داخل المربع المطابق للخيار المختار.

    المربعات بقوائم P1_*/P2_*/P3_* مرتبة من اليسار لليمين حسب الإحداثي x0،
    لكن تصميم النموذج الأصلي عربي RTL: أول خيار بالقائمة (options[0]) يظهر
    بأقصى اليمين، وآخر خيار يظهر بأقصى اليسار. تحققنا من هذا بالضبط عبر
    رسم رقم داخل كل مربع ومقارنته بالكلمة المجاورة له بالصورة المصدّرة
    (مو تخمين) - لذا نعكس الترتيب هنا: options[idx] يقابل boxes[N-1-idx].
    """
    if not chosen or chosen not in options:
        return
    idx = options.index(chosen)
    if idx >= len(boxes):
        return
    box = boxes[len(boxes) - 1 - idx]
    pad = box.width * 0.22
    p1a, p1b = pymupdf.Point(box.x0 + pad, box.y0 + pad), pymupdf.Point(box.x1 - pad, box.y1 - pad)
    p2a, p2b = pymupdf.Point(box.x0 + pad, box.y1 - pad), pymupdf.Point(box.x1 - pad, box.y0 + pad)
    page.draw_line(p1a, p1b, color=MARK_COLOR, width=2.2)
    page.draw_line(p2a, p2b, color=MARK_COLOR, width=2.2)


def _mark_multi_choice(page, boxes: list[pymupdf.Rect], options: list[str], chosen: str | None) -> None:
    """مثل _mark_choice لكن تحط علامة X بكل مربع مطابق لأكثر من خيار مختار
    بنفس الوقت (يُستخدم لسؤال الكسرات اللي يقبل اختيار متعدد)."""
    if not chosen:
        return
    for label in chosen.split(MULTI_CHOICE_SEPARATOR):
        _mark_choice(page, boxes, options, label.strip())


def _insert_photo(page, rect: pymupdf.Rect, photo_path: str) -> None:
    try:
        page.insert_image(rect, filename=photo_path, keep_proportion=True)
    except Exception:
        pass


def _fill_photo_or_text(
    page, box: pymupdf.Rect, text_rect: pymupdf.Rect, answer: dict | None, photo_path: str | None,
    align: str = "right",
) -> None:
    if not answer:
        return
    if photo_path:
        _insert_photo(page, box, photo_path)
        if answer.get("value"):
            _insert_text(page, text_rect, answer["value"], font_size=9.5, align=align)
    elif answer.get("value") and answer["value"] not in ("بدون", "بدون تطريز"):
        _insert_text(page, text_rect, answer["value"], font_size=11, align=align)


# ---------------------------------------------------------------------------
# إحداثيات النموذج (بالنقاط PDF، أصلها من تحليل assets/pdf/service_info.pdf)
# ---------------------------------------------------------------------------

# الصفحة 1 -------------------------------------------------------------

# قسنا بالضبط أين تبدأ كل تسمية بيضاء ("القسم :-" وغيرها) داخل الشريط
# الرمادي بتحليل سطوع البكسل (مو تخمين)، وخلينا نهاية كل مربع نص قبلها
# بفجوة صغيرة (~5pt) عشان الكتابة تلزق يمين التسمية بدون ما تتلاخبط وياها.
P1_DEPARTMENT = pymupdf.Rect(40, 154, 123, 178)
P1_COLLEGE = pymupdf.Rect(178, 154, 269, 178)
P1_STUDENT_NAME = pymupdf.Rect(318, 154, 471, 178)

P1_PACKAGE_BOXES = [pymupdf.Rect(x, 282.7, x + 25, 307.7) for x in (47.5, 238.7, 364.4, 463.9)]
P1_PACKAGE_OPTIONS = ["عادي", "ملكي", "أمريكي", "أمريكي مكس"]

P1_CAP_TYPE_BOXES = [pymupdf.Rect(x, 409.9, x + 16.8, 426.8) for x in (203.5, 298.3, 374.4)]
P1_CAP_TYPE_OPTIONS = ["عادي", "ملكي", "توكسيدو"]

P1_CAP_SASH_MATCH_BOXES = [pymupdf.Rect(x, 472.7, x + 22.6, 495.3) for x in (99.0, 150.2)]
P1_YES_NO_OPTIONS = ["نعم", "لا"]

P1_CAP_EMB_TOP_BOX = pymupdf.Rect(174.2, 528.5, 267.7, 622.0)
# قسنا مكان الخط الفاصل الفعلي المرسوم بالنموذج (____) بتحليل بكسل الصورة
# الأصلية، وخلينا النص يوكب فوقه تمامًا بدل ما يطفو بمكان بعيد.
P1_CAP_EMB_TOP_TEXT = pymupdf.Rect(313, 565, 397, 582)
P1_CAP_EMB_SIDE_BOX = pymupdf.Rect(171.5, 653.1, 265.0, 746.7)
P1_CAP_EMB_SIDE_TEXT = pymupdf.Rect(309, 690, 390, 707)

P1_CAP_SIZE_TEXT = pymupdf.Rect(340, 785, 452, 808)

# الصفحة 2 -------------------------------------------------------------
P2_SASH_TYPE_BOXES = [pymupdf.Rect(x, 148.7, x + 26.2, 174.9) for x in (61.2, 203.8, 333.4)]
P2_SASH_TYPE_OPTIONS = ["عادي", "ملكي مثلث", "ملكي سداسي"]

P2_SASH_COLOR_BOX = pymupdf.Rect(114.6, 220.2, 208.1, 313.7)
P2_SASH_COLOR_TEXT = pymupdf.Rect(270, 259, 452, 277)

P2_OXFORD_BOX = pymupdf.Rect(114.6, 344.3, 208.1, 437.8)
# صار هذا الحقل photo_or_text مثل باقي حقول التطريز (الطالب يرسل صورة تصميم
# الأوكسفورد أو يكتب وصف). ما فيه خط "___" مجاور بالنموذج الأصلي (بس تسمية
# طويلة تاخذ العرض كله)، فإذا ما وصلت صورة نكتب النص داخل الصندوق الفارغ نفسه.
P2_OXFORD_TEXT = pymupdf.Rect(120, 373, 202, 420)

P2_SASH_EMB_RIGHT_BOX = pymupdf.Rect(114.6, 468.4, 208.1, 562.0)
P2_SASH_EMB_RIGHT_TEXT = pymupdf.Rect(271, 509, 394, 526)

P2_SASH_EMB_LEFT_BOX = pymupdf.Rect(114.6, 592.5, 208.1, 686.1)
P2_SASH_EMB_LEFT_TEXT = pymupdf.Rect(274, 631, 398, 648)

P2_SASH_EMB_BACK_BOX = pymupdf.Rect(114.6, 716.7, 208.1, 810.2)
P2_SASH_EMB_BACK_TEXT = pymupdf.Rect(273, 755, 443, 772)

# الصفحة 3 -------------------------------------------------------------
P3_ROBE_SIZE_BOXES = {
    "S": pymupdf.Rect(176, 192, 199, 231),
    "M": pymupdf.Rect(206, 192, 238, 231),
    "L": pymupdf.Rect(244, 192, 266, 231),
    "XL": pymupdf.Rect(271, 192, 312, 231),
    "XXL": pymupdf.Rect(318, 192, 362, 231),
}

P3_PLEATS_BOXES = [pymupdf.Rect(x, 292.8, x + 26.7, 319.5) for x in (76.5, 177.4, 273.2)]
P3_PLEATS_OPTIONS = ["ظهر", "كتف", "صدر"]  # "بدون" لا يوجد له مربع بالنموذج الأصلي

P3_SLEEVE_BOX = pymupdf.Rect(334.6, 380.3, 420.9, 466.6)
P3_SLEEVE_TEXT = pymupdf.Rect(130, 405, 325, 450)

P3_NOTES_BOX = pymupdf.Rect(60, 640, 540, 700)

P1_ORDER_NUMBER = pymupdf.Rect(400, 8, 559, 26)


def generate_filled_pdf(order_number: str, form_answers: dict, photo_paths: dict, output_path: str) -> str:
    """
    ينشئ نسخة معبّأة من النموذج الأصلي.

    form_answers: نفس بنية user_data["form_answers"] ({key: {"value":.., "photo_file_id":..}})
    photo_paths: {field_key: مسار محلي مؤقت للصورة} - للحقول اللي أرسل فيها الطالب صورة فعلية
                 (يُجهَّز هذا القاموس بتحميل الصور من تليكرام قبل استدعاء هذي الدالة)
    """
    doc = pymupdf.open(str(settings.SERVICE_PDF_PATH))

    def val(key: str) -> str | None:
        a = form_answers.get(key)
        return a.get("value") if a else None

    # ---------------- صفحة 1 ----------------
    p1 = doc[0]
    _insert_text(p1, P1_STUDENT_NAME, val("student_name"), font_size=12)
    _insert_text(p1, P1_COLLEGE, val("college"), font_size=12)
    _insert_text(p1, P1_DEPARTMENT, val("department"), font_size=12)
    _insert_text(p1, P1_ORDER_NUMBER, order_number, font_size=10, align="left")

    _mark_choice(p1, P1_PACKAGE_BOXES, P1_PACKAGE_OPTIONS, val("package_type"))
    _mark_choice(p1, P1_CAP_TYPE_BOXES, P1_CAP_TYPE_OPTIONS, val("cap_type"))
    _mark_choice(p1, P1_CAP_SASH_MATCH_BOXES, P1_YES_NO_OPTIONS, val("cap_sash_match"))

    _fill_photo_or_text(p1, P1_CAP_EMB_TOP_BOX, P1_CAP_EMB_TOP_TEXT, form_answers.get("cap_embroidery_top"), photo_paths.get("cap_embroidery_top"))
    _fill_photo_or_text(p1, P1_CAP_EMB_SIDE_BOX, P1_CAP_EMB_SIDE_TEXT, form_answers.get("cap_embroidery_side"), photo_paths.get("cap_embroidery_side"))

    if val("cap_size_cm"):
        _insert_text(p1, P1_CAP_SIZE_TEXT, f'{val("cap_size_cm")} سم', font_size=11, align="center")

    # ---------------- صفحة 2 ----------------
    p2 = doc[1]
    _mark_choice(p2, P2_SASH_TYPE_BOXES, P2_SASH_TYPE_OPTIONS, val("sash_type"))
    _fill_photo_or_text(p2, P2_SASH_COLOR_BOX, P2_SASH_COLOR_TEXT, form_answers.get("sash_color"), photo_paths.get("sash_color"))

    _fill_photo_or_text(
        p2, P2_OXFORD_BOX, P2_OXFORD_TEXT, form_answers.get("oxford_sash"), photo_paths.get("oxford_sash"), align="center"
    )

    _fill_photo_or_text(p2, P2_SASH_EMB_RIGHT_BOX, P2_SASH_EMB_RIGHT_TEXT, form_answers.get("sash_embroidery_right"), photo_paths.get("sash_embroidery_right"))
    _fill_photo_or_text(p2, P2_SASH_EMB_LEFT_BOX, P2_SASH_EMB_LEFT_TEXT, form_answers.get("sash_embroidery_left"), photo_paths.get("sash_embroidery_left"))
    _fill_photo_or_text(p2, P2_SASH_EMB_BACK_BOX, P2_SASH_EMB_BACK_TEXT, form_answers.get("sash_embroidery_back"), photo_paths.get("sash_embroidery_back"))

    # ---------------- صفحة 3 ----------------
    p3 = doc[2]
    robe_size = val("robe_size")
    if robe_size in P3_ROBE_SIZE_BOXES:
        p3.draw_rect(P3_ROBE_SIZE_BOXES[robe_size], color=MARK_COLOR, width=1.8)

    _mark_multi_choice(p3, P3_PLEATS_BOXES, P3_PLEATS_OPTIONS, val("robe_pleats"))
    _fill_photo_or_text(p3, P3_SLEEVE_BOX, P3_SLEEVE_TEXT, form_answers.get("sleeve_shape"), photo_paths.get("sleeve_shape"))

    if val("extra_notes"):
        _insert_text(p3, P3_NOTES_BOX, val("extra_notes"), font_size=10)

    doc.save(output_path)
    doc.close()
    return output_path
