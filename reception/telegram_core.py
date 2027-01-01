"""منطق بوت التليكرام اللي يشترك بيه النظام والبوت: ربط حسابات المدراء، التقارير، وقفل الحسابات.
المالك (مدير بدون مركز) يشوف كل المراكز؛ مسؤول المركز يشوف مركزه بس ويقفل حساباته."""
import os
import secrets
from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from .app import _collected, _spent, db, money
from .models import Attendance, Center, DailyClose, Employee, LinkToken, Setting, TreatmentCard, User, Visit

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


# ---------------------------------------------------------------- الروابط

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
    """يربط حساب التليكرام بالمدير. يرجع (النوع، الاسم) أو None إذا الرابط غلط أو خلص."""
    row = db.get(LinkToken, token)
    if row is None or row.expires_at < datetime.now():
        return None
    if row.kind != "admin":
        return None
    target = db.get(User, row.target_id)
    if target is None or not target.is_admin:
        return None
    target.telegram_id = telegram_id
    name = target.username
    db.delete(row)
    db.commit()
    return row.kind, name


def admin_for(telegram_id: str) -> User | None:
    return db.scalar(select(User).where(User.telegram_id == telegram_id, User.role == "admin"))


def _linked_admins():
    return select(User).where(User.role == "admin", User.telegram_id != "")


def owner_chat_ids() -> list[str]:
    return [u.telegram_id for u in db.scalars(_linked_admins().where(User.center_id.is_(None)))]


def manager_chat_ids(center_id: int) -> list[str]:
    return [u.telegram_id for u in db.scalars(_linked_admins().where(User.center_id == center_id))]


def recipients(center_id: int) -> list[str]:
    """اللي يوصلهم خبر عن مركز: المالكين + مسؤولين ذاك المركز (بدون تكرار)."""
    return list(dict.fromkeys(owner_chat_ids() + manager_chat_ids(center_id)))


def admin_chat_ids() -> list[str]:
    return [u.telegram_id for u in db.scalars(_linked_admins())]


# ---------------------------------------------------------------- المراكز

def centers() -> list[Center]:
    return db.scalars(select(Center).where(Center.active.is_(True)).order_by(Center.id)).all()


def center_name(center_id: int | None) -> str:
    c = db.get(Center, center_id) if center_id else None
    return c.name if c else "كل المراكز"


def chosen_center(user: User) -> int | None:
    """مسؤول المركز = مركزه دائماً. المالك = المركز اللي اختاره بالبوت (فارغ = كل المراكز)."""
    if user.center_id:
        return user.center_id
    cid = get_setting(f"bot_center:{user.telegram_id}")
    c = db.get(Center, int(cid)) if cid.isdigit() else None
    return c.id if c and c.active else None


def choose_center(user: User, center_id: int | None) -> None:
    set_setting(f"bot_center:{user.telegram_id}", str(center_id or ""))


# ---------------------------------------------------------------- التقارير

def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, datetime.min.time())
    return start, start + timedelta(days=1)


def _only(stmt, column, center_id):
    return stmt.where(column == center_id) if center_id else stmt


def day_numbers(day: date, center_id: int | None) -> dict:
    start, end = _day_bounds(day)
    visits = db.scalars(_only(select(Visit).where(Visit.at >= start, Visit.at < end), Visit.center_id, center_id)).all()
    return {
        "collected": _collected(start, end, center_id),
        "spent": _spent(day, day, center_id),
        "patients": len({v.patient_id for v in visits}),
        "sessions": len(visits),
        "new_cards": db.scalar(_only(
            select(func.count(TreatmentCard.id)).where(TreatmentCard.created_at >= start, TreatmentCard.created_at < end),
            TreatmentCard.center_id, center_id,
        )),
        "present": db.scalar(_only(
            select(func.count(Attendance.id)).where(Attendance.day == day, Attendance.check_in.is_not(None)),
            Attendance.center_id, center_id,
        )),
        "active": db.scalar(_only(select(func.count(Employee.id)).where(Employee.active.is_(True)), Employee.center_id, center_id)),
    }


def _net_line(collected: int, spent: int) -> str:
    return f"{'✅' if collected >= spent else '🔻'} الصافي: <b>{money(collected - spent)}</b>"


def close_of(center_id: int, day: date) -> DailyClose | None:
    return db.scalar(select(DailyClose).where(DailyClose.center_id == center_id, DailyClose.day == day))


def day_report(day: date, center_id: int | None = None) -> str:
    n = day_numbers(day, center_id)
    title = "اليوم" if day == date.today() else ("أمس" if day == date.today() - timedelta(days=1) else day.isoformat())
    text = (
        f"📊 <b>ملخص {title}</b> — {day:%Y/%m/%d}\n🏥 {center_name(center_id)}\n\n"
        f"💰 الدخل: <b>{money(n['collected'])}</b>\n"
        f"🧾 الفواتير: <b>{money(n['spent'])}</b>\n"
        f"{_net_line(n['collected'], n['spent'])}\n\n"
        f"👥 المراجعين: {n['patients']}\n"
        f"💆 الجلسات: {n['sessions']}\n"
        f"📝 استمارات جديدة: {n['new_cards']}\n"
        f"🧑‍⚕️ الموظفين الحاضرين: {n['present']} من {n['active']}"
    )
    if center_id:
        closed = close_of(center_id, day)
        if closed:
            text += f"\n🔒 الحسابات مقفولة الساعة {_hm(closed.closed_at)} ({closed.closed_by})"
        return text
    if len(centers()) > 1:
        text += "\n\n<b>كل مركز:</b>"
        for c in centers():
            m = day_numbers(day, c.id)
            lock = "🔒" if close_of(c.id, day) else "🔓"
            text += (f"\n{lock} <b>{c.name}</b>: دخل {money(m['collected'])} · فواتير {money(m['spent'])}"
                     f" · صافي {money(m['collected'] - m['spent'])} · {m['sessions']} جلسة")
        text += "\n\n🔒 = قفل حساباته · 🔓 = بعده ما قفل"
    return text


def month_report(today: date, center_id: int | None = None) -> str:
    first = today.replace(day=1)
    start, end = _day_bounds(first)[0], _day_bounds(today)[1]

    def numbers(cid):
        return (
            _collected(start, end, cid), _spent(first, today, cid),
            db.scalar(_only(select(func.count(Visit.id)).where(Visit.at >= start, Visit.at < end), Visit.center_id, cid)),
            db.scalar(_only(
                select(func.count(TreatmentCard.id)).where(TreatmentCard.created_at >= start, TreatmentCard.created_at < end),
                TreatmentCard.center_id, cid,
            )),
        )

    collected, spent, visits, new_cards = numbers(center_id)
    text = (
        f"🗓 <b>هذا الشهر</b> — من {first:%m/%d} لحد {today:%m/%d}\n🏥 {center_name(center_id)}\n\n"
        f"💰 الدخل: <b>{money(collected)}</b>\n"
        f"🧾 الفواتير: <b>{money(spent)}</b>\n"
        f"{_net_line(collected, spent)}\n\n"
        f"💆 الجلسات: {visits}\n"
        f"📝 استمارات جديدة: {new_cards}"
    )
    if not center_id and len(centers()) > 1:
        text += "\n\n<b>كل مركز:</b>"
        for c in centers():
            inc, exp, n, _ = numbers(c.id)
            text += f"\n• <b>{c.name}</b>: دخل {money(inc)} · فواتير {money(exp)} · صافي {money(inc - exp)} · {n} جلسة"
    return text


# ---------------------------------------------------------------- قفل الحسابات

def close_preview(center_id: int, day: date) -> str:
    n = day_numbers(day, center_id)
    old = close_of(center_id, day)
    text = (
        f"🔒 <b>قفل حسابات {day:%Y/%m/%d}</b>\n🏥 {center_name(center_id)}\n\n"
        f"💰 الدخل (المقبوض): <b>{money(n['collected'])}</b>\n"
        f"🧾 الفواتير (الصرفيات): <b>{money(n['spent'])}</b>\n"
        f"💵 اللي لازم يكون بالصندوق: <b>{money(n['collected'] - n['spent'])}</b>\n\n"
        f"👥 المراجعين: {n['patients']} · 💆 الجلسات: {n['sessions']}\n\n"
    )
    if old:
        text += f"⚠️ الحسابات مقفولة من قبل الساعة {_hm(old.closed_at)}. إذا تقفل مرة ثانية تتحدث الأرقام.\n\n"
    return text + "تأكد إن الفلوس اللي بالصندوق نفس المبلغ، وبعدين اضغط «أقفل»."


def close_day(center_id: int, day: date, by: str) -> tuple[DailyClose, DailyClose | None]:
    """يحفظ القفل (أو يحدّثه). يرجع (القفل، نسخة الأرقام القديمة إذا كان مقفول من قبل)."""
    n = day_numbers(day, center_id)
    rec = close_of(center_id, day)
    old = None
    if rec is None:
        rec = DailyClose(center_id=center_id, day=day)
        db.add(rec)
    else:
        old = DailyClose(collected=rec.collected, spent=rec.spent, closed_at=rec.closed_at, closed_by=rec.closed_by)
    rec.collected, rec.spent, rec.sessions, rec.patients = n["collected"], n["spent"], n["sessions"], n["patients"]
    rec.closed_by, rec.closed_at = by, datetime.now().replace(microsecond=0)
    db.commit()
    return rec, old


def close_notice(rec: DailyClose, old: DailyClose | None) -> str:
    text = (
        f"🔒 <b>{center_name(rec.center_id)}</b> قفل حسابات {rec.day:%Y/%m/%d}\n"
        f"👤 {rec.closed_by} — الساعة {_hm(rec.closed_at)}\n\n"
        f"💰 الدخل: <b>{money(rec.collected)}</b>\n"
        f"🧾 الفواتير: <b>{money(rec.spent)}</b>\n"
        f"{_net_line(rec.collected, rec.spent)}\n"
        f"👥 {rec.patients} مراجع · 💆 {rec.sessions} جلسة"
    )
    if old:
        diff = rec.net - old.net
        text += f"\n\n♻️ قفل مرة ثانية (قبل كان الصافي {money(old.net)}" + (f"، الفرق {diff:+,} د.ع" if diff else "، بدون فرق") + ")"
    return text


def closes_status(day: date) -> str:
    lines = [f"🔒 <b>قفل الحسابات — {day:%Y/%m/%d}</b>\n"]
    for c in centers():
        rec = close_of(c.id, day)
        if rec:
            lines.append(f"✅ <b>{c.name}</b> — {_hm(rec.closed_at)} ({rec.closed_by}) · صافي {money(rec.net)}")
        else:
            lines.append(f"⏳ <b>{c.name}</b> — بعده ما قفل")
    return "\n".join(lines)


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


def attendance_report(day: date, center_id: int | None = None) -> str:
    emps = db.scalars(_only(
        select(Employee).where(Employee.active.is_(True)).order_by(Employee.center_id, Employee.name),
        Employee.center_id, center_id,
    )).all()
    recs = {r.employee_id: r for r in db.scalars(select(Attendance).where(Attendance.day == day))}
    lines = [f"🧑‍⚕️ <b>حضور {day:%Y/%m/%d}</b> — الدوام {SHIFT_START} لحد {SHIFT_END}\n🏥 {center_name(center_id)}"]
    group = not center_id and len(centers()) > 1
    current = None
    for e in emps:
        if group and e.center_id != current:
            current = e.center_id
            lines.append(f"\n<b>{center_name(current)}</b>")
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


def absent_today(day: date, center_id: int | None = None) -> list[Employee]:
    present = {r.employee_id for r in db.scalars(select(Attendance).where(Attendance.day == day))}
    emps = db.scalars(_only(select(Employee).where(Employee.active.is_(True)).order_by(Employee.name), Employee.center_id, center_id))
    return [e for e in emps if e.id not in present]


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
