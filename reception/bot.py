"""
بوت تليكرام مراكز الأمير: تقارير الدخل والحضور وإشعاراته، وقفل الحسابات.
المالكين يشوفون كل المراكز (ويختارون مركز)، ومسؤول كل مركز يشوف مركزه بس ويقفل حساباته.
(الموظفين يسجّلون حضورهم من كاميرا البي سي، مو من البوت.)

التشغيل:  python -m reception.bot   (من مجلد grada_bot، ويا النظام شغّال)
يحتاج RECEPTION_BOT_TOKEN بملف .env
"""
import asyncio
import io
import logging
import os
import sys
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import Conflict, InvalidToken, NetworkError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from . import telegram_core as core
from .app import PHOTO_DIR, db
from .pdf_report import report_for

log = logging.getLogger("reception.bot")

# نشيل أي رمز مخفي انلصق ويا التوكن بالغلط (مثل Ctrl+V بالطرفية)
TOKEN = "".join(ch for ch in os.getenv("RECEPTION_BOT_TOKEN", "") if ch.isalnum() or ch in ":_-")
# إذا الإنترنت يسد api.telegram.org: بروكسي مثل socks5://IP:PORT أو http://IP:PORT
PROXY = os.getenv("RECEPTION_BOT_PROXY", "").strip()
REPORT_TIME = os.getenv("RECEPTION_REPORT_TIME", "22:30")  # التقرير اليومي للمدير (بعد ما يخلص الدوام)
LATE_TIME = os.getenv("RECEPTION_LATE_TIME", "14:30")  # تنبيه الموظفين اللي ما سجّلوا
# أيام العطلة (0 = الاثنين ... 4 = الجمعة)، ما يطلع بيها تنبيه غياب
OFF_DAYS = {int(d) for d in os.getenv("RECEPTION_OFF_DAYS", "4").split(",") if d.strip().isdigit()}

BTN_TODAY, BTN_YESTERDAY, BTN_MONTH, BTN_ATTENDANCE = "📊 اليوم", "📅 أمس", "🗓 هذا الشهر", "🧑‍⚕️ الحضور"
BTN_CLOSE, BTN_CLOSES, BTN_CENTER = "🔒 قفل حسابات اليوم", "🔒 القفولات", "🏥 "
REMIND_CLOSE_TIME = os.getenv("RECEPTION_CLOSE_REMIND_TIME", "22:15")  # تذكير مسؤول المركز إذا ما قفل


def keyboard(user) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(BTN_TODAY), KeyboardButton(BTN_YESTERDAY)], [KeyboardButton(BTN_MONTH), KeyboardButton(BTN_ATTENDANCE)]]
    if user.center_id:
        rows.append([KeyboardButton(BTN_CLOSE)])
    else:
        rows.append([KeyboardButton(BTN_CENTER + core.center_name(core.chosen_center(user))), KeyboardButton(BTN_CLOSES)])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def _centers_menu(user) -> InlineKeyboardMarkup:
    current = core.chosen_center(user)
    rows = [[InlineKeyboardButton(("✅ " if current is None else "") + "كل المراكز", callback_data="center:0")]]
    for c in core.centers():
        rows.append([InlineKeyboardButton(("✅ " if current == c.id else "") + c.name, callback_data=f"center:{c.id}")])
    return InlineKeyboardMarkup(rows)


NOT_ADMIN = ("هذا البوت لمدراء <b>مراكز الأمير للطب البديل</b>.\n"
             "الموظفين يسجّلون حضورهم من شاشة الحضور بكاميرا البي سي.")


def _uid(update: Update) -> str:
    return str(update.effective_user.id)


async def _reply(update: Update, text: str, **kw) -> None:
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, **kw)


# ---------------------------------------------------------------- /start

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        arg = context.args[0] if context.args else ""
        uid = _uid(update)

        if arg.startswith("link_"):
            linked = core.consume_link_token(arg[5:], uid)
            if linked is None:
                await _reply(update, "⚠️ رابط الربط غلط أو خلص. اطلب رابط جديد من صفحة المستخدمين بالنظام.")
            else:
                user = core.admin_for(uid)
                scope = (f"مسؤول <b>{core.center_name(user.center_id)}</b>: توصلك تقارير مركزك، وتكدر تقفل حساباته كل يوم."
                         if user.center_id else "مالك: تشوف كل المراكز، وتكدر تختار مركز من زر 🏥.")
                await _reply(update, f"أهلاً <b>{linked[1]}</b> 👋\nتم ربط حسابك — {scope}", reply_markup=keyboard(user))
            return

        user = core.admin_for(uid)
        if user:
            await _reply(update, "أهلاً 👋 اختار شنو تريد تشوف:", reply_markup=keyboard(user))
        else:
            await _reply(update, NOT_ADMIN)
    finally:
        db.remove()


# ---------------------------------------------------------------- تقارير المدير

async def admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        user = core.admin_for(_uid(update))
        if user is None:
            await _reply(update, NOT_ADMIN)
            return
        text = update.effective_message.text or ""
        today = date.today()
        cid = core.chosen_center(user)
        pdf_kind = None
        if text in (BTN_TODAY, "/today", "الدخل"):
            msg, pdf_kind = core.day_report(today, cid), "today"
        elif text in (BTN_YESTERDAY, "/yesterday"):
            msg, pdf_kind = core.day_report(today - timedelta(days=1), cid), "yesterday"
        elif text in (BTN_MONTH, "/month"):
            msg, pdf_kind = core.month_report(today, cid), "month"
        elif text in (BTN_ATTENDANCE, "/attendance"):
            msg = core.attendance_report(today, cid)
        elif text in (BTN_CLOSE, "/close") and user.center_id:
            confirm = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ أقفل", callback_data=f"close:{today.isoformat()}"),
                InlineKeyboardButton("إلغاء", callback_data="close:no"),
            ]])
            await _reply(update, core.close_preview(user.center_id, today), reply_markup=confirm)
            return
        elif text in (BTN_CLOSES, "/closes") and not user.center_id:
            msg = core.closes_status(today)
        elif text.startswith(BTN_CENTER) or text == "/center":
            if user.center_id:
                msg = f"حسابك لـ <b>{core.center_name(user.center_id)}</b> بس."
            else:
                await _reply(update, "اختار المركز اللي تريد تقاريره:", reply_markup=_centers_menu(user))
                return
        else:
            msg = "اختار من الأزرار تحت 👇"
        await _reply(update, msg, reply_markup=keyboard(user))
        if pdf_kind:
            # التقرير الكامل بملف PDF: المراجعين ودفعاتهم، والصرفيات بالتفصيل
            data, filename, title = report_for(pdf_kind, today, cid)
            await update.effective_message.reply_document(io.BytesIO(data), filename=filename, caption=f"📄 {title}")
    finally:
        db.remove()


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """أزرار الرسائل: اختيار المركز (للمالك)، وتأكيد قفل الحسابات (لمسؤول المركز)."""
    query = update.callback_query
    try:
        user = core.admin_for(_uid(update))
        if user is None:
            await query.answer("مو مسموح.", show_alert=True)
            return
        data = query.data or ""
        if data.startswith("center:") and not user.center_id:
            cid = int(data.split(":", 1)[1] or 0)
            core.choose_center(user, cid or None)
            name = core.center_name(core.chosen_center(user))
            await query.answer(name)
            await query.edit_message_text(f"🏥 صارت التقارير على: <b>{name}</b>", parse_mode=ParseMode.HTML)
            await _reply(update, "اختار شنو تريد تشوف:", reply_markup=keyboard(user))
        elif data == "close:no":
            await query.answer("انلغى")
            await query.edit_message_text("انلغى القفل. تكدر تقفل بعدين من زر 🔒.")
        elif data.startswith("close:") and user.center_id:
            day = date.fromisoformat(data.split(":", 1)[1])
            if day != date.today():
                await query.answer("هذا الزر قديم. اضغط 🔒 مرة ثانية.", show_alert=True)
                return
            rec, old = core.close_day(user.center_id, day, user.username)
            notice = core.close_notice(rec, old)
            await query.answer("تم القفل ✅")
            await query.edit_message_text("✅ تم قفل الحسابات.\n\n" + notice, parse_mode=ParseMode.HTML)
            for chat_id in core.owner_chat_ids():
                if chat_id != user.telegram_id:
                    await _safe_send(context.application, chat_id, notice)
        else:
            await query.answer()
    finally:
        db.remove()


# ---------------------------------------------------------------- المهام التلقائية

async def _safe_send(app: Application, chat_id: str, text: str, photo_name: str = "") -> None:
    try:
        path = PHOTO_DIR / photo_name if photo_name else None
        if path and path.exists():
            with open(path, "rb") as f:
                await app.bot.send_photo(chat_id, f, caption=text, parse_mode=ParseMode.HTML)
        else:
            await app.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML)
    except Exception:  # مدير سد البوت مثلاً، ما نوقف الباقين
        log.exception("send to %s failed", chat_id)


async def _send_pdf(app: Application, chat_id: str, kind: str, today: date, center_id: int | None) -> None:
    try:
        data, filename, title = report_for(kind, today, center_id)
        await app.bot.send_document(chat_id, io.BytesIO(data), filename=filename, caption=f"📄 {title}")
    except Exception:
        log.exception("send report pdf to %s failed", chat_id)


async def _tick(app: Application) -> None:
    """كل 20 ثانية: إشعارات الحضور، تنبيه الغياب، والتقرير الليلي (كل وحدة مرة وحدة باليوم)."""
    now = datetime.now()
    today = now.date()

    since_raw = core.get_setting("notified_since")
    since = datetime.fromisoformat(since_raw) if since_raw else now
    for at, kind, rec in core.new_attendance_events(since):
        verb = "حضر" if kind == "in" else "انصرف"
        icon = "🟢" if kind == "in" else "🏁"
        source = {"camera": "بكاميرا البي سي", "telegram": "بالتليكرام", "pin": "بشاشة الحضور", "manual": "يدوي"}.get(rec.source, "")
        note = core.timing_note(at, kind)
        multi = len(core.centers()) > 1
        text = (f"{icon} <b>{rec.employee.name}</b> {verb} الساعة {core._hm(at)} {source}"
                + (f"\n🏥 {rec.center.name}" if multi else "") + (f"\n⚠️ {note}" if note else ""))
        for chat_id in core.recipients(rec.center_id):
            await _safe_send(app, chat_id, text, rec.photo_in if kind == "in" else rec.photo_out)
        since = max(since, at)
    core.set_setting("notified_since", since.isoformat())

    if now.strftime("%H:%M") >= LATE_TIME and today.weekday() not in OFF_DAYS and core.get_setting("late_sent") != today.isoformat():
        core.set_setting("late_sent", today.isoformat())
        owner_lines = []
        for c in core.centers():
            absent = core.absent_today(today, c.id)
            if not absent:
                continue
            names = "\n".join(f"• {e.name}" for e in absent)
            owner_lines.append(f"<b>{c.name}</b>\n{names}")
            for chat_id in core.manager_chat_ids(c.id):
                await _safe_send(app, chat_id, f"⏰ <b>لحد الساعة {LATE_TIME} ما سجّلوا حضور:</b>\n{names}")
        if owner_lines:
            for chat_id in core.owner_chat_ids():
                await _safe_send(app, chat_id, f"⏰ <b>لحد الساعة {LATE_TIME} ما سجّلوا حضور:</b>\n\n" + "\n\n".join(owner_lines))

    # تذكير مسؤول المركز اللي بعده ما قفل حساباته
    if now.strftime("%H:%M") >= REMIND_CLOSE_TIME and core.get_setting("close_remind_sent") != today.isoformat():
        core.set_setting("close_remind_sent", today.isoformat())
        for c in core.centers():
            if core.close_of(c.id, today) is None:
                for chat_id in core.manager_chat_ids(c.id):
                    await _safe_send(app, chat_id, f"⏳ لا تنسى تقفل حسابات اليوم لـ <b>{c.name}</b> من زر «{BTN_CLOSE}».")

    if now.strftime("%H:%M") >= REPORT_TIME and core.get_setting("report_sent") != today.isoformat():
        core.set_setting("report_sent", today.isoformat())
        # كل مسؤول مركز: تقرير مركزه. المالكين: تقرير كل المراكز سوا
        for c in core.centers():
            for chat_id in core.manager_chat_ids(c.id):
                await _safe_send(app, chat_id, core.day_report(today, c.id) + "\n\n" + core.attendance_report(today, c.id))
                await _send_pdf(app, chat_id, "today", today, c.id)
        for chat_id in core.owner_chat_ids():
            await _safe_send(app, chat_id, core.day_report(today) + "\n\n" + core.closes_status(today))
            await _send_pdf(app, chat_id, "today", today, None)


async def _loop(app: Application) -> None:
    while True:
        try:
            await _tick(app)
        except Exception:
            log.exception("scheduled tick failed")
        finally:
            db.remove()
        await asyncio.sleep(20)


async def _post_init(app: Application) -> None:
    me = await app.bot.get_me()
    core.set_setting("bot_username", me.username)
    # ما نبلّغ عن حضور صار قبل ما يشتغل البوت
    if not core.get_setting("notified_since"):
        core.set_setting("notified_since", datetime.now().isoformat())
    # إذا البوت اشتغل بعد وقت التقرير أو التنبيه، ما نرسلهن متأخرات لنفس اليوم
    now = datetime.now()
    for key, at in (("report_sent", REPORT_TIME), ("late_sent", LATE_TIME), ("close_remind_sent", REMIND_CLOSE_TIME)):
        if now.strftime("%H:%M") >= at and not core.get_setting(key):
            core.set_setting(key, now.date().isoformat())
    db.remove()
    # نحتفظ بالمهمة حتى ما تنمسح، ونشغّلها بنفس الـ loop (post_init يشتغل داخله)
    app.bot_data["loop_task"] = asyncio.get_running_loop().create_task(_loop(app))
    log.info("bot @%s ready", me.username)
    print(f"✅ البوت @{me.username} متصل وشغّال")


_last_notice: dict[str, datetime] = {}


async def _on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """أخطاء الاتصال تطلع سطر واحد مفهوم (مرة كل دقيقة) بدل صفحة أخطاء."""
    err = context.error
    if isinstance(err, Conflict):
        key, text = "conflict", "⚠️ البوت شغّال بمكان ثاني بنفس الوقت (نافذة ثانية أو حاسبة ثانية). خلّي نسخة وحدة بس."
    elif isinstance(err, NetworkError):
        key, text = "network", f"⚠️ انقطع الاتصال بتليكرام ({err}). البوت يرجع يحاول لحاله. (تأكد إن الـ VPN شغّال)"
    else:
        log.error("خطأ بالبوت", exc_info=err)
        return
    now = datetime.now()
    if key not in _last_notice or now - _last_notice[key] > timedelta(minutes=1):
        _last_notice[key] = now
        print(f"{now:%H:%M:%S} {text}")


def build(token: str, proxy: str = "") -> Application:
    builder = (
        Application.builder()
        .token(token)
        .post_init(_post_init)
        # إنترنت المركز ممكن يكون بطيء، فنعطي وقت أطول قبل ما نعتبره فشل
        .connect_timeout(30).read_timeout(30).write_timeout(60)
        .get_updates_connect_timeout(30).get_updates_read_timeout(40)
    )
    if proxy:
        builder = builder.proxy(proxy).get_updates_proxy(proxy)
    app = builder.build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT | filters.COMMAND, admin_text))
    app.add_error_handler(_on_error)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not TOKEN:
        print("ℹ️ ما أكو RECEPTION_BOT_TOKEN بملف .env، فالبوت ما يشتغل. شوف الدليل حتى تسوي البوت.")
        sys.exit(3)  # run_reception_bot.bat يفهم 3 = لا تعيد التشغيل
    print("🤖 بوت المركز يحاول يتصل بتليكرام" + (f" عن طريق البروكسي {PROXY.split('@')[-1]}" if PROXY else "") + "...")
    try:
        build(TOKEN, PROXY).run_polling(allowed_updates=Update.ALL_TYPES)
    except InvalidToken:
        print("❌ التوكن غلط. خذ التوكن الحالي من @BotFather وحطه بـ RECEPTION_BOT_TOKEN بملف .env")
        sys.exit(3)
    except NetworkError as err:
        print(f"❌ ما كدرت أوصل لتليكرام ({err}).")
        print("   الإنترنت هنا يسد api.telegram.org. شغّل VPN، أو حط بروكسي بـ RECEPTION_BOT_PROXY بملف .env")
        print("   (النظام يبقى شغّال عادي، والبوت يحاول مرة ثانية بعد 10 ثواني.)")
        sys.exit(1)


if __name__ == "__main__":
    main()
