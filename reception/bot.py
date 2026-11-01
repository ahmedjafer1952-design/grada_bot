"""
بوت تليكرام مركز الأمير: حضور الموظفين بكود QR + سيلفي، وتقارير الدخل للمدير.

التشغيل:  python -m reception.bot   (من مجلد grada_bot، ويا النظام شغّال)
يحتاج RECEPTION_BOT_TOKEN بملف .env
"""
import asyncio
import io
import logging
import os
import sys
from datetime import date, datetime, timedelta

from telegram import KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import Conflict, InvalidToken, NetworkError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from . import telegram_core as core
from .app import PHOTO_DIR, db
from .pdf_report import report_for

log = logging.getLogger("reception.bot")

TOKEN = os.getenv("RECEPTION_BOT_TOKEN", "").strip()
# إذا الإنترنت يسد api.telegram.org: بروكسي مثل socks5://IP:PORT أو http://IP:PORT
PROXY = os.getenv("RECEPTION_BOT_PROXY", "").strip()
REPORT_TIME = os.getenv("RECEPTION_REPORT_TIME", "22:30")  # التقرير اليومي للمدير (بعد ما يخلص الدوام)
LATE_TIME = os.getenv("RECEPTION_LATE_TIME", "14:30")  # تنبيه الموظفين اللي ما سجّلوا
# أيام العطلة (0 = الاثنين ... 4 = الجمعة)، ما يطلع بيها تنبيه غياب
OFF_DAYS = {int(d) for d in os.getenv("RECEPTION_OFF_DAYS", "4").split(",") if d.strip().isdigit()}
SELFIE_SECONDS = 120

BTN_TODAY, BTN_YESTERDAY, BTN_MONTH, BTN_ATTENDANCE = "📊 اليوم", "📅 أمس", "🗓 هذا الشهر", "🧑‍⚕️ الحضور"
ADMIN_KEYBOARD = ReplyKeyboardMarkup(
    [[KeyboardButton(BTN_TODAY), KeyboardButton(BTN_YESTERDAY)], [KeyboardButton(BTN_MONTH), KeyboardButton(BTN_ATTENDANCE)]],
    resize_keyboard=True,
)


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
                await _reply(update, "⚠️ رابط الربط غلط أو خلص. اطلب رابط جديد من المدير.")
            elif linked[0] == "employee":
                await _reply(update, f"أهلاً <b>{linked[1]}</b> 👋\nتم ربط حسابك. حتى تسجّل حضورك أو انصرافك: صوّر كود QR اللي على شاشة البي سي بالمركز.")
            else:
                await _reply(update, f"أهلاً <b>{linked[1]}</b> 👋\nتم ربط حسابك كمدير. توصلك التقارير والإشعارات هنا.", reply_markup=ADMIN_KEYBOARD)
            return

        if arg.startswith("att_"):
            emp = core.employee_for(uid)
            if emp is None:
                await _reply(update, "⚠️ حسابك مو مربوط بموظف. اطلب رابط الربط من المدير.")
            elif not core.code_is_valid(arg[4:]):
                await _reply(update, "⌛ الكود خلص. صوّر الكود اللي على الشاشة هسه.")
            else:
                context.user_data["selfie_for"] = emp.id
                context.user_data["selfie_until"] = datetime.now() + timedelta(seconds=SELFIE_SECONDS)
                await _reply(update, f"تمام {emp.name} 👍\n📸 هسه لقط <b>سيلفي</b> بالكاميرا ودزه هنا (خلال دقيقتين).\n\nاضغط 📎 ← الكاميرا.")
            return

        if core.admin_for(uid):
            await _reply(update, "أهلاً 👋 اختار شنو تريد تشوف:", reply_markup=ADMIN_KEYBOARD)
        elif core.employee_for(uid):
            await _reply(update, "حتى تسجّل حضورك أو انصرافك: صوّر كود QR اللي على شاشة البي سي بالمركز.")
        else:
            await _reply(update, "هذا البوت لموظفي <b>مركز الأمير للطب البديل</b>.\nاطلب رابط الربط من المدير.")
    finally:
        db.remove()


# ---------------------------------------------------------------- السيلفي

async def photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        emp_id = context.user_data.get("selfie_for")
        until = context.user_data.get("selfie_until")
        emp = core.employee_for(_uid(update))
        if emp is None or emp_id != emp.id or until is None or datetime.now() > until:
            context.user_data.pop("selfie_for", None)
            await _reply(update, "حتى تسجّل، صوّر كود QR اللي على شاشة البي سي أول، وبعدين دز السيلفي.")
            return
        context.user_data.pop("selfie_for", None)
        file = await update.effective_message.photo[-1].get_file()
        raw = bytes(await file.download_as_bytearray())
        await _reply(update, core.punch(emp, raw))
    finally:
        db.remove()


# ---------------------------------------------------------------- تقارير المدير

async def admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        if core.admin_for(_uid(update)) is None:
            if core.employee_for(_uid(update)):
                await _reply(update, "حتى تسجّل حضورك: صوّر كود QR اللي على شاشة البي سي.")
            return
        text = update.effective_message.text or ""
        today = date.today()
        pdf_kind = None
        if text in (BTN_TODAY, "/today", "الدخل"):
            msg, pdf_kind = core.day_report(today), "today"
        elif text in (BTN_YESTERDAY, "/yesterday"):
            msg, pdf_kind = core.day_report(today - timedelta(days=1)), "yesterday"
        elif text in (BTN_MONTH, "/month"):
            msg, pdf_kind = core.month_report(today), "month"
        elif text in (BTN_ATTENDANCE, "/attendance"):
            msg = core.attendance_report(today)
        else:
            msg = "اختار من الأزرار تحت 👇"
        await _reply(update, msg, reply_markup=ADMIN_KEYBOARD)
        if pdf_kind:
            # التقرير الكامل بملف PDF: المراجعين ودفعاتهم، والصرفيات بالتفصيل
            data, filename, title = report_for(pdf_kind, today)
            await update.effective_message.reply_document(io.BytesIO(data), filename=filename, caption=f"📄 {title}")
    finally:
        db.remove()


# ---------------------------------------------------------------- المهام التلقائية

async def _send_admins(app: Application, text: str, photo_name: str = "") -> None:
    for chat_id in core.admin_chat_ids():
        try:
            path = PHOTO_DIR / photo_name if photo_name else None
            if path and path.exists():
                with open(path, "rb") as f:
                    await app.bot.send_photo(chat_id, f, caption=text, parse_mode=ParseMode.HTML)
            else:
                await app.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML)
        except Exception:  # مدير سد البوت مثلاً، ما نوقف الباقين
            log.exception("send to admin %s failed", chat_id)


async def _tick(app: Application) -> None:
    """كل 20 ثانية: إشعارات الحضور، تنبيه الغياب، والتقرير الليلي (كل وحدة مرة وحدة باليوم)."""
    now = datetime.now()
    today = now.date()

    since_raw = core.get_setting("notified_since")
    since = datetime.fromisoformat(since_raw) if since_raw else now
    for at, kind, rec in core.new_attendance_events(since):
        verb = "حضر" if kind == "in" else "انصرف"
        icon = "🟢" if kind == "in" else "🏁"
        source = {"telegram": "بالتليكرام", "pin": "بشاشة الحضور", "manual": "يدوي"}.get(rec.source, "")
        note = core.timing_note(at, kind)
        await _send_admins(
            app,
            f"{icon} <b>{rec.employee.name}</b> {verb} الساعة {core._hm(at)} {source}" + (f"\n⚠️ {note}" if note else ""),
            rec.photo_in if kind == "in" else rec.photo_out,
        )
        since = max(since, at)
    core.set_setting("notified_since", since.isoformat())

    if now.strftime("%H:%M") >= LATE_TIME and today.weekday() not in OFF_DAYS and core.get_setting("late_sent") != today.isoformat():
        core.set_setting("late_sent", today.isoformat())
        absent = core.absent_today(today)
        if absent:
            names = "\n".join(f"• {e.name}" for e in absent)
            await _send_admins(app, f"⏰ <b>لحد الساعة {LATE_TIME} ما سجّلوا حضور:</b>\n{names}")

    if now.strftime("%H:%M") >= REPORT_TIME and core.get_setting("report_sent") != today.isoformat():
        core.set_setting("report_sent", today.isoformat())
        await _send_admins(app, core.day_report(today) + "\n\n" + core.attendance_report(today))
        data, filename, title = report_for("today", today)
        for chat_id in core.admin_chat_ids():
            try:
                await app.bot.send_document(chat_id, io.BytesIO(data), filename=filename, caption=f"📄 {title}")
            except Exception:
                log.exception("send report pdf to %s failed", chat_id)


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
    for key, at in (("report_sent", REPORT_TIME), ("late_sent", LATE_TIME)):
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
    app.add_handler(MessageHandler(filters.PHOTO, photo))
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
