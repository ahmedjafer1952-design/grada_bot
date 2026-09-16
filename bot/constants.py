"""ثوابت المشروع: حالات المحادثة، حالات الطلب، أسماء الأزرار (callback_data)."""
from enum import IntEnum, auto


class State(IntEnum):
    """حالات ConversationHandler. كل حالة تمثل "شاشة" ينتظر فيها البوت رد من المستخدم."""

    RESUME_DECISION = auto()      # هل يكمل الطلب السابق أو يبدأ من جديد
    FORM_QUESTION = auto()        # ينتظر جواب سؤال من أسئلة الفورم (نص/رقم/صورة/اختيار)
    REVIEW_MENU = auto()          # يعرض ملخص الفورم وينتظر تأكيد/تعديل/إلغاء
    EDIT_PICK_FIELD = auto()      # ينتظر اختيار الحقل المراد تعديله (فورم)
    ADDRESS_QUESTION = auto()     # ينتظر جواب سؤال من أسئلة العنوان
    ADDRESS_EDIT_PICK_FIELD = auto()  # ينتظر اختيار حقل العنوان المراد تعديله
    FINAL_REVIEW = auto()         # يعرض الملخص النهائي (فورم + عنوان) وينتظر التأكيد النهائي
    CANCEL_CONFIRM = auto()       # ينتظر تأكيد إلغاء الطلب (نعم/لا)


# خريطة لمعرفة أي "شاشة" نرجع لها بعد ما المستخدم يضغط "لا" على تأكيد الإلغاء
STAGE_TO_STATE = {
    "form_question": State.FORM_QUESTION,
    "form_review": State.REVIEW_MENU,
    "form_edit_pick": State.EDIT_PICK_FIELD,
    "address_question": State.ADDRESS_QUESTION,
    "address_edit_pick": State.ADDRESS_EDIT_PICK_FIELD,
    "final_review": State.FINAL_REVIEW,
}

ORDER_STATUSES = {
    "draft": "📝 مسودة (لم يكتمل بعد)",
    "new": "🆕 طلب جديد / بانتظار المراجعة",
    "contacted": "📞 تم التواصل",
    "confirmed": "✅ تم التأكيد",
    "shipped": "🚚 تم الشحن",
    "completed": "🏁 مكتمل",
    "cancelled": "❌ ملغي",
}

# الحالات اللي تظهر كأزرار للإدارة لتغييرها (لا نعرض draft/new كأزرار لأنها الحالة الابتدائية)
ADMIN_ASSIGNABLE_STATUSES = ["contacted", "confirmed", "shipped", "completed", "cancelled"]

IRAQI_GOVERNORATES = [
    "بغداد", "البصرة", "نينوى", "أربيل", "النجف", "كربلاء",
    "بابل", "الأنبار", "ديالى", "ذي قار", "واسط", "ميسان",
    "المثنى", "القادسية", "صلاح الدين", "كركوك", "دهوك", "السليمانية",
]

# --- أسماء الأزرار (callback_data) ---
CB_START_REGISTER = "start_register"
CB_RESUME = "resume_order"
CB_RESTART = "restart_order"

CB_YES = "yes"
CB_NO = "no"
CB_SKIP = "skip_field"
CB_CHOICE_PREFIX = "choice:"  # choice:<field_key>:<option_index>
CB_MULTI_TOGGLE_PREFIX = "mtoggle:"  # mtoggle:<option_index>
CB_MULTI_DONE = "multi_done"

CB_REVIEW_CONFIRM = "review_confirm"
CB_REVIEW_EDIT = "review_edit"
CB_REVIEW_CANCEL = "review_cancel"
CB_EDIT_FIELD_PREFIX = "edit_field:"       # edit_field:<field_key>
CB_EDIT_ADDR_PREFIX = "edit_addr:"         # edit_addr:<field_key>
CB_BACK_TO_SUMMARY = "back_to_summary"
CB_BACK_TO_FINAL = "back_to_final"

CB_FINAL_CONFIRM = "final_confirm"
CB_FINAL_EDIT_ADDRESS = "final_edit_address"
CB_FINAL_CANCEL = "final_cancel"

CB_CANCEL_YES = "cancel_yes"
CB_CANCEL_NO = "cancel_no"

CB_ADMIN_STATUS_PREFIX = "adm_status:"  # adm_status:<order_id>:<status_code>

# --- أسئلة بيانات العنوان (ثابتة، تقدر تعدلها هنا مباشرة) ---
ADDRESS_FIELDS: list[dict] = [
    {
        "key": "full_name",
        "label": "الاسم الكامل",
        "question": "شنو اسمك الكامل الثلاثي لغرض التوصيل؟ ✍️",
        "type": "text",
        "required": True,
    },
    {
        "key": "phone",
        "label": "رقم الهاتف",
        "question": "شنو رقم هاتفك؟ 📱\n(مثال: 07701234567 أو +9647701234567)",
        "type": "phone",
        "required": True,
    },
    {
        "key": "governorate",
        "label": "المحافظة",
        "question": "شنو المحافظة؟ 🏛️",
        "type": "single_choice",
        "options": IRAQI_GOVERNORATES,
        "required": True,
    },
    {
        "key": "area",
        "label": "المنطقة / الحي",
        "question": "شنو المنطقة أو الحي؟ 📍",
        "type": "text",
        "required": True,
    },
    {
        "key": "nearest_landmark",
        "label": "أقرب نقطة دالة",
        "question": "شنو أقرب نقطة دالة نستدل بيها عالعنوان؟ 🧭",
        "type": "text",
        "required": True,
    },
    {
        "key": "location",
        "label": "الموقع الجغرافي",
        "question": "اضغط زر \"مشاركة الموقع\" تحت لإرسال موقعك على الخارطة 📍",
        "type": "location",
        "required": True,
    },
    {
        "key": "notes",
        "label": "ملاحظات إضافية",
        "question": "أي ملاحظات إضافية عن التوصيل؟ (اكتب ملاحظتك، أو اضغط تخطي)",
        "type": "text",
        "required": False,
    },
]
