"""منطق بوت التليكرام اللي يشترك بيه النظام والبوت: كود QR للحضور، ربط الحسابات، والتقارير."""
import base64
import hashlib
import hmac
import os
import secrets
import time
from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from .app import _collected, _punch, _spent, app, db, money
from .models import Attendance, Employee, LinkToken, Setting, TreatmentCard, User, Visit

# الكود يتغيّر كل 30 ثانية، ونقبل الحالي والسابق (يعني يبقى صالح لحد دقيقة)
CODE_SECONDS = 30
LINK_HOURS = 24

# أوقات الدوام (من .env)، حتى نحسب التأخير والخروج قبل الوقت
SHIFT_START = os.getenv("RECEPTION_SHIFT_START", "14:00")
SHIFT_END = os.getenv("RECEPTION_SHIFT_END", "22:00")
# دقائق سماح قبل ما ينحسب تأخير
GRACE_MINUTES = int(os.getenv("RECEPTION_GRACE_MINUTES", "10") or 0)


# ---------------------------------------------------------------- إعدادات

def get_setting(key: str, default: str = "") -> str:
    row = db.get(Setting, key)
    return row.value if row else default


def set_setting(key: str, value: str) -> None:
    row = db.get(Setting, key) or Setting(key=key)
    row.value = value
    db.merge(row)
    db.commit()


def bot_username() -> str:
    """البوت يكتب اسمه هنا أول ما يشتغل، حتى النظام يكدر يسوي روابط إله."""
    return get_setting("bot_username")


# ---------------------------------------------------------------- كود الحضور

def attendance_code(window: int | None = None) -> str:
    window = int(time.time() // CODE_SECONDS) if window is None else window
    digest = hmac.new(app.secret_key.encode(), f"att:{window}".encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode()[:10]


def code_is_valid(code: str) -> bool:
    now = int(time.time() // CODE_SECONDS)
    return any(hmac.compare_digest(code, attendance_code(w)) for w in (now, now - 1))


def seconds_left() -> int:
    return CODE_SECONDS - int(time.time() % CODE_SECONDS)


def start_link(payload: str) -> str:
    username = bot_username()
    return f"https://t.me/{username}?start={payload}" if username else ""


# ---------------------------------------------------------------- ربط الحسابات

def create_link_token(kind: str, target_id: int) -> str:
    now = datetime.now()
    db.query(LinkToken).filter(LinkToken.expires_at < now).delete()
    db.query(LinkToken).filter(LinkToken.kind == kind, LinkToken.target_id == target_id).delete()
    token = secrets.token_hex(8)
    db.add(LinkToken(token=token, kind=kind, target_id=target_id, expires_at=now + timedelta(hours=LINK_HOURS)))
    db.commit()
    return token


def consume_link_token(token: str, telegram_id: str) -> tuple[str, str] | None:
    """يربط حساب التليكرام بالموظف أو المدير. يرجع (النوع، الاسم) أو None إذا الرابط غلط أو خلص."""
    row = db.get(LinkToken, token)
    if row is None or row.expires_at < datetime.now():
        return None
    if row.kind == "employee":
        target = db.get(Employee, row.target_id)
        if target is None or not target.active:
            return None
        # نفس حساب التليكرام ما ينربط بموظفين اثنين
        for other in db.scalars(select(Employee).where(Employee.telegram_id == telegram_id)):
            other.telegram_id = ""
        target.telegram_id = telegram_id
        name = target.name
    else:
        target = db.get(User, row.target_id)
        if target is None or not target.is_admin:
            return None
        target.telegram_id = telegram_id
        name = target.username
    db.delete(row)
    db.commit()
    return row.kind, name


def employee_for(telegram_id: str) -> Employee | None:
    return db.scalar(select(Employee).where(Employee.telegram_id == telegram_id, Employee.active.is_(True)))


def admin_for(telegram_id: str) -> User | None:
    return db.scalar(select(User).where(User.telegram_id == telegram_id, User.role == "admin"))


def admin_chat_ids() -> list[str]:
    return [u.telegram_id for u in db.scalars(select(User).where(User.role == "admin", User.telegram_id != ""))]


def punch(emp: Employee, photo: bytes) -> str:
    return _punch(emp, "telegram", photo)


# ---------------------------------------------------------------- التقارير

def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, datetime.min.time())
    return start, start + timedelta(days=1)


def day_report(day: date) -> str:
    start, end = _day_bounds(day)
    collected = _collected(start, end)
    spent = _spent(day, day)
    visits = db.scalars(select(Visit).where(Visit.at >= start, Visit.at < end)).all()
    new_cards = db.scalar(select(func.count(TreatmentCard.id)).where(TreatmentCard.created_at >= start, TreatmentCard.created_at < end))
    present = db.scalar(select(func.count(Attendance.id)).where(Attendance.day == day, Attendance.check_in.is_not(None)))
    active = db.scalar(select(func.count(Employee.id)).where(Employee.active.is_(True)))
    title = "اليوم" if day == date.today() else ("أمس" if day == date.today() - timedelta(days=1) else day.isoformat())
    return (
        f"📊 <b>ملخص {title}</b> — {day:%Y/%m/%d}\n\n"
        f"💰 الدخل: <b>{money(collected)}</b>\n"
        f"🧾 الفواتير: <b>{money(spent)}</b>\n"
        f"{'✅' if collected >= spent else '🔻'} الصافي: <b>{money(collected - spent)}</b>\n\n"
        f"👥 المراجعين: {len({v.patient_id for v in visits})}\n"
        f"💆 الجلسات: {len(visits)}\n"
        f"📝 استمارات جديدة: {new_cards}\n"
        f"🧑‍⚕️ الموظفين الحاضرين: {present} من {active}"
    )


def month_report(today: date) -> str:
    first = today.replace(day=1)
    start, end = _day_bounds(first)[0], _day_bounds(today)[1]
    collected = _collected(start, end)
    spent = _spent(first, today)
    visits = db.scalar(select(func.count(Visit.id)).where(Visit.at >= start, Visit.at < end))
    new_cards = db.scalar(select(func.count(TreatmentCard.id)).where(TreatmentCard.created_at >= start, TreatmentCard.created_at < end))
    return (
        f"🗓 <b>هذا الشهر</b> — من {first:%m/%d} لحد {today:%m/%d}\n\n"
        f"💰 الدخل: <b>{money(collected)}</b>\n"
        f"🧾 الفواتير: <b>{money(spent)}</b>\n"
        f"{'✅' if collected >= spent else '🔻'} الصافي: <b>{money(collected - spent)}</b>\n\n"
        f"💆 الجلسات: {visits}\n"
        f"📝 استمارات جديدة: {new_cards}"
    )


def _at(day: date, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime.combine(day, datetime.min.time()).replace(hour=h, minute=m)


def _minutes(n: int) -> str:
    return f"{n} دقيقة" if n < 60 else f"{n // 60} ساعة و{n % 60} دقيقة" if n % 60 else f"{n // 60} ساعة"


def timing_note(at: datetime, kind: str) -> str:
    """«متأخر 25 دقيقة» للحضور بعد بداية الدوام، و«طلع قبل الوقت بـ 40 دقيقة» للانصراف المبكر."""
    if kind == "in":
        late = int((at - _at(at.date(), SHIFT_START)).total_seconds() // 60)
        return f"متأخر {_minutes(late)}" if late > GRACE_MINUTES else ""
    early = int((_at(at.date(), SHIFT_END) - at).total_seconds() // 60)
    return f"طلع قبل الوقت بـ {_minutes(early)}" if early > GRACE_MINUTES else ""


def _hm(t: datetime | None) -> str:
    return t.strftime("%I:%M").lstrip("0") + (" ص" if t.hour < 12 else " م") if t else "—"


def attendance_report(day: date) -> str:
    emps = db.scalars(select(Employee).where(Employee.active.is_(True)).order_by(Employee.name)).all()
    recs = {r.employee_id: r for r in db.scalars(select(Attendance).where(Attendance.day == day))}
    lines = [f"🧑‍⚕️ <b>حضور {day:%Y/%m/%d}</b> — الدوام {SHIFT_START} لحد {SHIFT_END}\n"]
    for e in emps:
        r = recs.get(e.id)
        if r is None or r.check_in is None:
            lines.append(f"❌ {e.name} — غايب")
            continue
        notes = [n for n in (timing_note(r.check_in, "in"), timing_note(r.check_out, "out") if r.check_out else "") if n]
        tail = f" ⚠️ {'، '.join(notes)}" if notes else ""
        if r.check_out is None:
            lines.append(f"✅ {e.name} — حضر {_hm(r.check_in)}، ما سجّل انصراف{tail}")
        else:
            lines.append(f"🏁 {e.name} — {_hm(r.check_in)} ← {_hm(r.check_out)} ({r.hours} ساعة){tail}")
    return "\n".join(lines) if emps else "ما أكو موظفين."


def absent_today(day: date) -> list[Employee]:
    present = {r.employee_id for r in db.scalars(select(Attendance).where(Attendance.day == day))}
    return [e for e in db.scalars(select(Employee).where(Employee.active.is_(True)).order_by(Employee.name)) if e.id not in present]


def new_attendance_events(since: datetime) -> list[tuple[datetime, str, Attendance]]:
    """حضور وانصراف صار بعد since (من أي مكان: البوت أو شاشة الحضور)، حتى البوت يبلّغ المدير."""
    rows = db.scalars(
        select(Attendance).where((Attendance.check_in > since) | (Attendance.check_out > since))
    ).all()
    events = []
    for r in rows:
        if r.check_in and r.check_in > since:
            events.append((r.check_in, "in", r))
        if r.check_out and r.check_out > since:
            events.append((r.check_out, "out", r))
    return sorted(events, key=lambda e: e[0])
