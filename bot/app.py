"""بناء تطبيق تليكرام (Application) وتسجيل كل الـ Handlers."""
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    PicklePersistence,
    filters,
)

from config import settings

from . import constants as c
from .handlers import address, admin, cancel, final_confirm, form
from .handlers import help as help_handlers
from .handlers import myorder, start

TEXT_FILTER = filters.TEXT & ~filters.COMMAND


def build_application() -> Application:
    persistence = PicklePersistence(filepath=str(settings.PERSISTENCE_FILE))

    application = (
        Application.builder()
        .token(settings.BOT_TOKEN)
        .persistence(persistence)
        # نرفع المهلة الافتراضية (5 ثواني) عشان رفع ملف الـ PDF (فيه صور)
        # ما يفشل بـ Timeout على انترنت بطيء أو ملف كبير نسبيًا
        .read_timeout(60)
        .write_timeout(60)
        .connect_timeout(30)
        .build()
    )

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start.start_command)],
        states={
            c.State.RESUME_DECISION: [
                CallbackQueryHandler(
                    start.handle_entry_choice,
                    pattern=f"^({c.CB_START_REGISTER}|{c.CB_RESUME}|{c.CB_RESTART})$",
                )
            ],
            c.State.FORM_QUESTION: [
                CallbackQueryHandler(form.handle_choice_callback, pattern=f"^{c.CB_CHOICE_PREFIX}"),
                CallbackQueryHandler(form.handle_multi_toggle_callback, pattern=f"^{c.CB_MULTI_TOGGLE_PREFIX}"),
                CallbackQueryHandler(form.handle_multi_done_callback, pattern=f"^{c.CB_MULTI_DONE}$"),
                CallbackQueryHandler(form.handle_yes_no_callback, pattern=f"^({c.CB_YES}|{c.CB_NO})$"),
                CallbackQueryHandler(form.handle_skip_callback, pattern=f"^{c.CB_SKIP}$"),
                MessageHandler(filters.PHOTO, form.handle_photo),
                MessageHandler(TEXT_FILTER, form.handle_text),
            ],
            c.State.REVIEW_MENU: [
                CallbackQueryHandler(form.review_confirm, pattern=f"^{c.CB_REVIEW_CONFIRM}$"),
                CallbackQueryHandler(form.review_edit, pattern=f"^{c.CB_REVIEW_EDIT}$"),
                CallbackQueryHandler(form.review_cancel, pattern=f"^{c.CB_REVIEW_CANCEL}$"),
            ],
            c.State.EDIT_PICK_FIELD: [
                CallbackQueryHandler(form.edit_pick_field),
            ],
            c.State.ADDRESS_QUESTION: [
                CallbackQueryHandler(form.handle_choice_callback, pattern=f"^{c.CB_CHOICE_PREFIX}"),
                CallbackQueryHandler(form.handle_skip_callback, pattern=f"^{c.CB_SKIP}$"),
                MessageHandler(filters.LOCATION, address.handle_location),
                MessageHandler(TEXT_FILTER, address.handle_text),
            ],
            c.State.ADDRESS_EDIT_PICK_FIELD: [
                CallbackQueryHandler(address.edit_pick_field),
            ],
            c.State.FINAL_REVIEW: [
                CallbackQueryHandler(final_confirm.final_confirm_action, pattern=f"^{c.CB_FINAL_CONFIRM}$"),
                CallbackQueryHandler(final_confirm.final_edit_address, pattern=f"^{c.CB_FINAL_EDIT_ADDRESS}$"),
                CallbackQueryHandler(final_confirm.final_cancel, pattern=f"^{c.CB_FINAL_CANCEL}$"),
            ],
            c.State.CANCEL_CONFIRM: [
                CallbackQueryHandler(cancel.cancel_yes, pattern=f"^{c.CB_CANCEL_YES}$"),
                CallbackQueryHandler(cancel.cancel_no, pattern=f"^{c.CB_CANCEL_NO}$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel.cancel_command),
            CommandHandler("start", start.start_command),
        ],
        name="booking_conversation",
        persistent=True,
    )

    application.add_handler(conv_handler)

    # أوامر وأزرار تعمل بأي وقت، حتى لو ما في تسجيل شغّال حاليًا
    application.add_handler(CommandHandler("help", help_handlers.help_command))
    application.add_handler(CommandHandler("myorder", myorder.myorder_command))
    application.add_handler(CommandHandler("export", admin.export_command))
    application.add_handler(
        CallbackQueryHandler(admin.handle_status_change, pattern=f"^{c.CB_ADMIN_STATUS_PREFIX}")
    )

    return application
