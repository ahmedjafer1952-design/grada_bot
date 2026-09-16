"""بناء كل لوحات الأزرار (Inline / Reply Keyboards) المستخدمة بالبوت."""
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from . import constants as c
from . import texts


def welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(texts.BTN_START_REGISTER, callback_data=c.CB_START_REGISTER)]]
    )


def resume_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(texts.BTN_RESUME, callback_data=c.CB_RESUME)],
            [InlineKeyboardButton(texts.BTN_RESTART, callback_data=c.CB_RESTART)],
        ]
    )


def yes_no_keyboard(include_skip: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(texts.VALUE_YES, callback_data=c.CB_YES),
            InlineKeyboardButton(texts.VALUE_NO, callback_data=c.CB_NO),
        ]
    ]
    if include_skip:
        rows.append([InlineKeyboardButton(texts.BTN_SKIP_TEXT, callback_data=c.CB_SKIP)])
    return InlineKeyboardMarkup(rows)


def single_choice_keyboard(options: list[str], include_skip: bool = False) -> InlineKeyboardMarkup:
    rows = []
    row: list[InlineKeyboardButton] = []
    for idx, option in enumerate(options):
        row.append(InlineKeyboardButton(option, callback_data=f"{c.CB_CHOICE_PREFIX}{idx}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    if include_skip:
        rows.append([InlineKeyboardButton(texts.BTN_SKIP_TEXT, callback_data=c.CB_SKIP)])
    return InlineKeyboardMarkup(rows)


def multi_choice_keyboard(options: list[str], selected_indices: list[int]) -> InlineKeyboardMarkup:
    """لوحة اختيار متعدد: كل خيار يتبدّل بين ✅/⬜ بالضغط عليه، وزر "تم الاختيار" بالأسفل."""
    rows = []
    row: list[InlineKeyboardButton] = []
    for idx, option in enumerate(options):
        mark = "✅" if idx in selected_indices else "⬜"
        row.append(InlineKeyboardButton(f"{mark} {option}", callback_data=f"{c.CB_MULTI_TOGGLE_PREFIX}{idx}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(texts.BTN_MULTI_DONE, callback_data=c.CB_MULTI_DONE)])
    return InlineKeyboardMarkup(rows)


def skip_only_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(texts.BTN_SKIP_TEXT, callback_data=c.CB_SKIP)]])


def location_reply_keyboard(include_skip: bool = True) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(texts.BTN_SHARE_LOCATION, request_location=True)]]
    if include_skip:
        rows.append([KeyboardButton(texts.BTN_SKIP_TEXT)])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True, one_time_keyboard=True)


def remove_reply_keyboard() -> ReplyKeyboardRemove:
    return ReplyKeyboardRemove()


def review_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(texts.BTN_CONFIRM_INFO, callback_data=c.CB_REVIEW_CONFIRM)],
            [InlineKeyboardButton(texts.BTN_EDIT_INFO, callback_data=c.CB_REVIEW_EDIT)],
            [InlineKeyboardButton(texts.BTN_CANCEL_ORDER, callback_data=c.CB_REVIEW_CANCEL)],
        ]
    )


def edit_fields_keyboard(fields: list[dict], prefix: str, back_callback: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(field["label"], callback_data=f"{prefix}{field['key']}")]
        for field in fields
    ]
    rows.append([InlineKeyboardButton(texts.BTN_BACK_TO_SUMMARY, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def final_review_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(texts.BTN_FINAL_CONFIRM, callback_data=c.CB_FINAL_CONFIRM)],
            [InlineKeyboardButton(texts.BTN_EDIT_ADDRESS, callback_data=c.CB_FINAL_EDIT_ADDRESS)],
            [InlineKeyboardButton(texts.BTN_CANCEL_ORDER, callback_data=c.CB_FINAL_CANCEL)],
        ]
    )


def cancel_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(texts.BTN_YES_CANCEL, callback_data=c.CB_CANCEL_YES)],
            [InlineKeyboardButton(texts.BTN_NO_CANCEL, callback_data=c.CB_CANCEL_NO)],
        ]
    )


def admin_status_keyboard(order_id: int) -> InlineKeyboardMarkup:
    rows = []
    row: list[InlineKeyboardButton] = []
    for status_code in c.ADMIN_ASSIGNABLE_STATUSES:
        label = c.ORDER_STATUSES[status_code]
        row.append(
            InlineKeyboardButton(label, callback_data=f"{c.CB_ADMIN_STATUS_PREFIX}{order_id}:{status_code}")
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)
