"""دوال التحقق من صحة الإدخال (رقم الهاتف العراقي، الأرقام...)."""
import re

# يقبل: 0770/0780/0790... أو +9647.. أو 009647.. - 10 أرقام بعد الصفر (المجموع 11 رقم مع الصفر)
_IRAQI_PHONE_RE = re.compile(r"^(?:\+964|00964|0)?7\d{9}$")


def normalize_iraqi_phone(raw: str) -> str | None:
    """
    يتحقق من رقم هاتف عراقي ويرجعه بصيغة موحدة +964xxxxxxxxxx.
    يرجع None إذا الرقم غير صحيح.
    """
    if not raw:
        return None
    cleaned = re.sub(r"[\s\-()]", "", raw.strip())
    if not _IRAQI_PHONE_RE.match(cleaned):
        return None
    # نشيل أي بادئة (0 أو 964 أو 00964 أو +964) ونبقي الأرقام العشرة اللي تبدأ بـ 7
    digits = re.sub(r"^(?:\+964|00964|0)", "", cleaned)
    return "+964" + digits


def is_valid_positive_number(raw: str, max_digits: int = 3) -> bool:
    """يتحقق إن النص رقم صحيح موجب (مثل قياس القبعة بالسم)."""
    raw = raw.strip()
    return bool(re.fullmatch(rf"\d{{1,{max_digits}}}", raw)) and int(raw) > 0
