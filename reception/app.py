"""
نظام الرسبشن لمركز الأمير للطب البديل (ويب محلي):
ملفات المرضى، المواعيد، الجلسات والباقات، الفواتير والدخل، الموظفين والحضور.

التشغيل:  python -m reception   (من مجلد grada_bot)
ثم افتح المتصفح على  http://localhost:5000
"""
import base64
import calendar
import io
import os
import re
import secrets
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    send_from_directory,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import create_engine, event, func, inspect, or_, select, text
from sqlalchemy.orm import scoped_session, selectinload, sessionmaker

from .models import (
    LEGACY_RECEPTION,
    PERMISSIONS,
    Appointment,
    Attendance,
    Base,
    Center,
    Employee,
    Expense,
    Invoice,
    InvoiceItem,
    Patient,
    Payment,
    Service,
    User,
    Visit,
)

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
PHOTO_DIR = DATA_DIR / "attendance_photos"
PHOTO_DIR.mkdir(exist_ok=True)
PATIENT_PHOTO_DIR = DATA_DIR / "patient_photos"
PATIENT_PHOTO_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("RECEPTION_DATABASE_URL", f"sqlite:///{DATA_DIR / 'reception.db'}")
STORE_NAME = os.getenv("RECEPTION_STORE_NAME", "مركز الأمير للطب البديل")
STORE_PHONE = os.getenv("RECEPTION_STORE_PHONE", "")
STORE_ADDRESS = os.getenv("RECEPTION_STORE_ADDRESS", "")

# اقتراحات تطلع بخانة "من وين عرف بينا"، وتنضاف لها تلقائياً أي قيمة جديدة تنكتب بفاتورة
DEFAULT_AD_SOURCES = [
    "فيسبوك", "انستغرام", "تيك توك", "سناب شات", "واتساب", "تليكرام",
    "طبيب محيل", "صديق / معرفة", "مريض سابق", "مرّ من يم المركز",
]


def _secret_key() -> str:
    """مفتاح الجلسات: من .env، وإذا ما موجود نولّد واحد ونحفظه حتى ما ينطرد المستخدمين كل تشغيل."""
    key = os.getenv("RECEPTION_SECRET_KEY", "").strip()
    if key:
        return key
    key_file = DATA_DIR / "reception_secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip()


engine = create_engine(
    DATABASE_URL,
    future=True,
    connect_args={"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {},
)
if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _record):
        # WAL: خمس مراكز يكتبون بنفس الوقت بدون ما يقفل واحد على الثاني
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()

db = scoped_session(sessionmaker(bind=engine, expire_on_commit=False, future=True))

app = Flask(__name__)
app.secret_key = _secret_key()
app.permanent_session_lifetime = timedelta(hours=12)
# 4 ميكا تكفي لأي فورم؛ نقل البيانات القديمة (قاعدة + صور) يسمح لحد 500 ميكا
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
IMPORT_MAX_BYTES = 500 * 1024 * 1024


class _Request(app.request_class):
    @property
    def max_content_length(self):
        return IMPORT_MAX_BYTES if self.path == "/centers/import" else app.config["MAX_CONTENT_LENGTH"]


app.request_class = _Request
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# على السيرفر (ورا Caddy ويا https): نعرف عنوان الزبون الحقيقي، والكوكي ما تنبعث إلا على https
if os.getenv("RECEPTION_BEHIND_PROXY", "").strip() == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config["SESSION_COOKIE_SECURE"] = True


def init_db() -> None:
    """ينشئ الجداول، وأول مرة ينشئ حساب المدير."""
    had_payments = inspect(engine).has_table("payments")
    had_services = inspect(engine).has_table("services")
    Base.metadata.create_all(engine)
    _add_missing_columns()
    if not had_payments:
        _backfill_payments()
    if not had_services:
        _seed_services()
    if db.scalar(select(func.count(Center.id))) == 0:
        # أول مركز (id = 1): كل البيانات القديمة قبل نظام المراكز تصير إله
        db.add(Center(id=1, name=os.getenv("RECEPTION_FIRST_CENTER", "").strip() or "المركز الأول"))
        db.flush()
    # حسابات الاستقبال القديمة (قبل نظام الصلاحيات) تبقى تشوف نفس الواجهات
    for u in db.scalars(select(User).where(User.permissions.is_(None), User.role != "admin")):
        u.permissions = ",".join(LEGACY_RECEPTION)
    # موظف الاستقبال لازم يكون بمركز (القدامى يروحون للمركز الأول)
    for u in db.scalars(select(User).where(User.role != "admin", User.center_id.is_(None))):
        u.center_id = 1
    db.commit()
    if db.scalar(select(func.count(User.id))) == 0:
        password = os.getenv("RECEPTION_ADMIN_PASSWORD", "").strip() or "admin"
        admin = User(username="admin", role="admin")
        admin.set_password(password)
        db.add(admin)
        db.commit()
        print(f"✅ تم إنشاء حساب المدير: admin / {password}  (غيّر كلمة السر من صفحة المستخدمين)")
    db.remove()


# الأعمدة اللي انضافت بعد أول نسخة: create_all ما يضيفها لجدول موجود، فنضيفها يدوياً
_NEW_COLUMNS = {
    "invoices": {
        "customer_area": "VARCHAR(80) NOT NULL DEFAULT ''",
        "ad_source": "VARCHAR(80) NOT NULL DEFAULT ''",
        "patient_id": "INTEGER REFERENCES patients(id)",
    },
    "invoice_items": {
        "service_id": "INTEGER REFERENCES services(id)",
        "sessions": "INTEGER NOT NULL DEFAULT 0",
    },
    "employees": {
        "is_therapist": "BOOLEAN NOT NULL DEFAULT 0",
        "telegram_id": "VARCHAR(32) NOT NULL DEFAULT ''",
    },
    "patients": {
        "occupation": "VARCHAR(120) NOT NULL DEFAULT ''",
        "photo": "VARCHAR(80) NOT NULL DEFAULT ''",
    },
    "visits": {"card_id": "INTEGER REFERENCES treatment_cards(id)"},
    "treatment_cards": {"followed_up_at": "DATETIME"},
    "users": {
        "permissions": "TEXT",
        "telegram_id": "VARCHAR(32) NOT NULL DEFAULT ''",
        "center_id": "INTEGER REFERENCES centers(id)",
    },
    "attendance": {
        "photo_in": "VARCHAR(80) NOT NULL DEFAULT ''",
        "photo_out": "VARCHAR(80) NOT NULL DEFAULT ''",
    },
}
# نظام المراكز: كل البيانات القديمة تنحسب للمركز الأول
for _table in ("employees", "attendance", "appointments", "visits", "treatment_cards", "invoices", "payments", "expenses"):
    _NEW_COLUMNS.setdefault(_table, {})["center_id"] = "INTEGER NOT NULL DEFAULT 1 REFERENCES centers(id)"


def _add_missing_columns() -> None:
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, columns in _NEW_COLUMNS.items():
            existing = {c["name"] for c in insp.get_columns(table)}
            for col, ddl in columns.items():
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))


def _seed_services() -> None:
    """خدمات أولية حتى يبدي النظام جاهز. الأسعار أمثلة، المدير يغيّرها من صفحة الخدمات."""
    for name, price, sessions in [
        ("كشفية وتقييم", 15000, 0),
        ("جلسة حجامة", 25000, 1),
        ("جلسة كايروبراكتك", 35000, 1),
        ("جلسة إبر صينية", 30000, 1),
        ("جلسة تحفيز كهربائي", 25000, 1),
        ("جلسة مساج", 30000, 1),
        ("باقة 10 جلسات", 250000, 10),
    ]:
        db.add(Service(name=name, price=price, sessions=sessions))
    db.commit()


def _backfill_payments() -> None:
    """أول مرة ينضاف جدول الدفعات: المدفوع بالفواتير القديمة ينحسب بيوم الفاتورة."""
    for inv in db.scalars(select(Invoice).where(Invoice.paid > 0)):
        db.add(Payment(invoice_id=inv.id, amount=inv.paid, paid_at=inv.created_at, received_by=inv.created_by))
    db.commit()


def _set_paid(inv: Invoice, new_paid: int) -> None:
    """يغيّر المدفوع ويسجّل الفرق كدفعة بوقت هسه، على المركز اللي استلم الفلوس."""
    diff = new_paid - (inv.paid or 0)
    if diff:
        inv.payments.append(Payment(
            amount=diff, paid_at=datetime.now(), received_by=g.user.username,
            center_id=g.get("center_id") or inv.center_id or 1,
        ))
    inv.paid = new_paid


@app.teardown_appcontext
def _remove_session(exc=None):
    db.remove()


# ---------------------------------------------------------------- أدوات مساعدة

@app.template_filter("money")
def money(value) -> str:
    return f"{int(value or 0):,} د.ع"


@app.template_filter("hm")
def hm(value) -> str:
    return value.strftime("%I:%M %p").replace("AM", "ص").replace("PM", "م") if value else "—"


@app.context_processor
def _inject():
    user = g.get("user")
    centers = _centers() if user else []
    return {
        "user": user, "store_name": STORE_NAME, "today": date.today(),
        "centers": centers, "center": g.get("center"), "multi_center": len(centers) > 1,
    }


def _int(value, default: int = 0) -> int:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _date(value, default: date | None = None) -> date | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


def _csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = _csrf_token


# ---------------------------------------------------------------- واتساب

DAY_NAMES = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def wa_phone(phone: str) -> str:
    """رقم عراقي بصيغة واتساب الدولية: 07701234567 أو +964 770... ← 9647701234567. فارغ إذا الرقم مو صالح."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("9640"):
        digits = "964" + digits[4:]
    elif digits.startswith("0"):
        digits = "964" + digits[1:]
    elif len(digits) == 10 and digits.startswith("7"):
        digits = "964" + digits
    return digits if 11 <= len(digits) <= 15 else ""


def wa_link(phone: str, text_: str) -> str:
    """رابط يفتح واتساب على رقم المريض ويا رسالة جاهزة (المستخدم يراجعها ويضغط إرسال)."""
    number = wa_phone(phone)
    return f"https://wa.me/{number}?text={quote(text_)}" if number else ""


def _day_word(d: date) -> str:
    today = date.today()
    if d == today:
        return "اليوم"
    if d == today + timedelta(days=1):
        return "باچر"
    return f"يوم {DAY_NAMES[d.weekday()]} {d:%d/%m}"


def appointment_reminder(appt) -> str:
    return (
        f"مرحباً {appt.patient.name} 🌿\n"
        f"نذكّرك بموعدك ب{STORE_NAME} {_day_word(appt.start.date())} الساعة {hm(appt.start)}.\n"
        "إذا ما تكدر تجي، بلّغنا حتى نأجّل الموعد. نتمنالك الصحة والعافية 🙏"
    )


app.jinja_env.globals.update(wa_link=wa_link, appointment_reminder=appointment_reminder)


# خط ثمانية: رخصته تمنع عرضه للتحميل من سيرفر، فعلى السيرفر ما نقدّمه (كل بي سي منصّب الخط عنده)
SERVE_FONTS = os.getenv("RECEPTION_SERVE_FONTS", "1").strip() != "0"


@app.before_request
def _block_fonts():
    if not SERVE_FONTS and request.path.startswith("/static/fonts/"):
        abort(404)


@app.before_request
def _load_user():
    g.user = db.get(User, session["uid"]) if session.get("uid") else None
    # المركز الحالي: موظف المركز ومسؤوله = مركزه دائماً؛ المالك يختار من القائمة (فارغ = كل المراكز)
    g.center_id = None
    if g.user is not None:
        g.center_id = g.user.center_id if not g.user.is_owner else session.get("center") or None
        if g.center_id and _center_obj(g.center_id) is None:
            g.center_id = session["center"] = None
        if g.center_id is None and g.user.is_owner:
            only = _centers()
            if len(only) == 1:  # مركز واحد بس: ما أكو شي يختاره
                g.center_id = only[0].id
    g.center = _center_obj(g.center_id) if g.center_id else None
    # حماية بسيطة من إرسال فورمات من مواقع ثانية
    if request.method == "POST" and request.form.get("csrf") != session.get("csrf"):
        abort(400, "انتهت صلاحية الصفحة، حدّثها وحاول مرة ثانية.")


# ---------------------------------------------------------------- المراكز

def _centers() -> list[Center]:
    return db.scalars(select(Center).where(Center.active.is_(True)).order_by(Center.id)).all()


def _center_obj(center_id) -> Center | None:
    c = db.get(Center, center_id)
    return c if c and c.active else None


def scoped(stmt, column):
    """يحصر الاستعلام بالمركز الحالي (إذا المالك على «كل المراكز» ما ينحصر)."""
    return stmt.where(column == g.center_id) if g.get("center_id") else stmt


def check_center(center_id: int) -> None:
    """موظف أو مسؤول مركز ما يفتح بيانات مركز ثاني (المالك يفتح كلشي)."""
    if g.user is not None and not g.user.is_owner and center_id != g.user.center_id:
        abort(404)


class NeedCenter(Exception):
    """المالك على «كل المراكز» وحاول يسجّل شي لازم يكون بمركز معيّن."""


def write_center(fallback: int | None = None) -> int:
    """المركز اللي ينسجل عليه الشي الجديد: المركز الحالي، أو مركز السجل نفسه، وإلا نطلب يختار مركز."""
    cid = g.get("center_id") or fallback
    if not cid:
        raise NeedCenter()
    return cid


@app.errorhandler(NeedCenter)
def _need_center(_exc):
    flash("اختار المركز من القائمة فوك أول 🏥 (هسه انت على «كل المراكز»).", "error")
    back = request.referrer or ""
    return redirect(back if back.startswith(request.host_url) else url_for("home"))


@app.route("/center", methods=["POST"])
def switch_center():
    if g.user is None:
        return redirect(url_for("login"))
    if g.user.is_owner:
        cid = _int(request.form.get("center_id"))
        session["center"] = cid if cid and _center_obj(cid) else None
    back = _safe_back(request.form.get("back", ""))
    return redirect(back or url_for("home"))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


# ترتيب اختيار الصفحة الأولى للمستخدم بعد الدخول
HOME_PAGES = [
    ("card", "card_new"), ("appointments", "appointments"), ("patients", "patients"), ("summary", "dashboard"),
    ("expenses", "expenses"), ("attendance", "attendance"), ("reports", "income_report"),
    ("employees", "employees"), ("services", "services"),
]


def require(permission: str):
    """الواجهة تنفتح بس للي عنده هاي الصلاحية (المدير عنده كلشي)."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not g.user.can(permission):
                flash("ما عندك صلاحية على هاي الواجهة.", "error")
                return redirect(url_for("home"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user.is_admin:
            flash("هذه الصفحة للمدير فقط.", "error")
            return redirect(url_for("home"))
        return view(*args, **kwargs)

    return wrapped


def owner_required(view):
    """للمالكين بس (مدير بدون مركز): الحسابات والمراكز."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user.is_owner:
            flash("هذه الصفحة للمالكين فقط.", "error")
            return redirect(url_for("home"))
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------- الدخول

# النظام على الإنترنت: بعد 8 محاولات غلط من نفس العنوان نوقف الدخول منه ربع ساعة
_LOGIN_FAILS: dict[str, list[datetime]] = {}
LOGIN_MAX_FAILS, LOGIN_WINDOW = 8, timedelta(minutes=15)


def _login_blocked(ip: str) -> bool:
    now = datetime.now()
    fails = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < LOGIN_WINDOW]
    _LOGIN_FAILS[ip] = fails
    return len(fails) >= LOGIN_MAX_FAILS


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr or ""
        if _login_blocked(ip):
            flash("محاولات دخول غلط هواية. انتظر ربع ساعة وحاول مرة ثانية.", "error")
            return render_template("login.html"), 429
        user = db.scalar(select(User).where(User.username == request.form.get("username", "").strip()))
        if user and user.check_password(request.form.get("password", "")):
            _LOGIN_FAILS.pop(ip, None)
            session.clear()
            session.permanent = True
            session["uid"] = user.id
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("home"))
        _LOGIN_FAILS.setdefault(ip, []).append(datetime.now())
        flash("اسم المستخدم أو كلمة السر غلط.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- الرئيسية

@app.route("/")
@login_required
def home():
    """أول واجهة مسموحة للمستخدم (للرسبشن عادة الاستمارة)."""
    for permission, endpoint in HOME_PAGES:
        if g.user.can(permission):
            return redirect(url_for(endpoint))
    return render_template("no_access.html")


@app.route("/summary")
@require("summary")
def dashboard():
    today = date.today()
    start = datetime.combine(today, datetime.min.time())
    cid = g.center_id
    todays = db.scalars(scoped(select(Invoice).where(Invoice.created_at >= start), Invoice.center_id)).all()
    present = db.scalar(scoped(
        select(func.count(Attendance.id)).where(Attendance.day == today, Attendance.check_in.is_not(None)),
        Attendance.center_id,
    ))
    active_count = db.scalar(scoped(select(func.count(Employee.id)).where(Employee.active.is_(True)), Employee.center_id))
    appts = db.scalars(scoped(
        select(Appointment)
        .where(Appointment.start >= start, Appointment.start < start + timedelta(days=1), Appointment.status != "cancelled")
        .order_by(Appointment.start),
        Appointment.center_id,
    )).all()
    visits_today = db.scalars(scoped(
        select(Visit).where(Visit.at >= start, Visit.at < start + timedelta(days=1)), Visit.center_id
    )).all()
    all_invoices = db.scalars(scoped(select(Invoice).options(selectinload(Invoice.items)), Invoice.center_id)).all()
    unpaid = [i for i in all_invoices if i.remaining > 0]
    return render_template(
        "dashboard.html",
        todays_count=len(todays),
        todays_total=sum(i.total for i in todays),
        todays_paid=_collected(start, start + timedelta(days=1), cid),
        month_paid=_collected(
            datetime.combine(today.replace(day=1), datetime.min.time()), start + timedelta(days=1), cid
        ),
        todays_expenses=_spent(today, today, cid),
        month_expenses=_spent(today.replace(day=1), today, cid),
        present=present,
        active_count=active_count,
        appts=appts,
        appts_waiting=sum(1 for a in appts if a.status == "booked"),
        sessions_today=len(visits_today),
        patients_today=len(_patients_seen(visits_today, todays)),
        unpaid_total=sum(i.remaining for i in unpaid),
        unpaid_count=len(unpaid),
    )


# ---------------------------------------------------------------- الفواتير

def _items_from_form() -> list[InvoiceItem]:
    """بنود الفاتورة. إذا الوصف يطابق خدمة من القائمة، نربطه بيها ونحسب كم جلسة تنضاف لرصيد المريض."""
    services = {s.name: s for s in db.scalars(select(Service))}
    items = []
    for desc, qty, price in zip(
        request.form.getlist("item_desc"),
        request.form.getlist("item_qty"),
        request.form.getlist("item_price"),
    ):
        desc = desc.strip()
        if desc:
            quantity = max(_int(qty, 1), 1)
            service = services.get(desc)
            items.append(InvoiceItem(
                description=desc,
                quantity=quantity,
                unit_price=max(_int(price), 0),
                service_id=service.id if service else None,
                sessions=quantity * service.sessions if service else 0,
            ))
    return items


def _patient_from_form(field: str = "patient") -> Patient | None:
    """حقل اختيار المريض يبدي برقم الملف (مثل: 00012 - علي - 0770...)."""
    raw = request.form.get(field, "").strip()
    digits = raw.split(" ", 1)[0]
    return db.get(Patient, int(digits)) if digits.isdigit() else None


def _patients_seen(visits, invoices) -> set:
    """المراجعين بيوم معيّن: كل مريض أخذ جلسة أو انعملتله فاتورة (بدون تكرار)."""
    seen = {("p", v.patient_id) for v in visits}
    seen |= {("p", i.patient_id) if i.patient_id else ("i", i.id) for i in invoices}
    return seen


def _fill_invoice(inv: Invoice) -> str | None:
    """يملي بيانات الفاتورة من الفورم. إذا اختار مريض، بياناته تنأخذ من ملفه."""
    items = _items_from_form()
    patient = _patient_from_form()
    name = patient.name if patient else request.form.get("customer_name", "").strip()
    if not name or not items:
        return "لازم تختار المريض (أو تكتب اسمه) وتضيف خدمة وحدة على الأقل."
    inv.patient_id = patient.id if patient else None
    inv.customer_name = name
    if patient:
        inv.customer_phone, inv.customer_area, inv.ad_source = patient.phone, patient.area, patient.ad_source
    else:
        inv.customer_phone = request.form.get("customer_phone", "").strip()
        inv.customer_area = request.form.get("customer_area", "").strip()
        inv.ad_source = request.form.get("ad_source", "").strip()
    inv.discount = max(_int(request.form.get("discount")), 0)
    inv.notes = request.form.get("notes", "").strip()
    inv.items = items
    _set_paid(inv, max(_int(request.form.get("paid")), 0))
    return None


def _invoice_form(invoice: Invoice | None):
    """يعرض فورم الفاتورة: بعد خطأ نرجّع اللي كتبه المستخدم، وإلا بيانات الفاتورة الموجودة."""
    if request.method == "POST":
        f = request.form
        v = f
        rows = list(zip(f.getlist("item_desc"), f.getlist("item_qty"), f.getlist("item_price")))
    elif invoice:
        v = {
            "patient": invoice.patient.label if invoice.patient else "",
            "customer_name": invoice.customer_name,
            "customer_phone": invoice.customer_phone,
            "customer_area": invoice.customer_area,
            "ad_source": invoice.ad_source,
            "discount": invoice.discount,
            "paid": invoice.paid,
            "notes": invoice.notes,
        }
        rows = [(i.description, i.quantity, i.unit_price) for i in invoice.items]
    else:
        patient = db.get(Patient, _int(request.args.get("patient_id"))) if request.args.get("patient_id") else None
        v, rows = {"patient": patient.label if patient else ""}, []
    services = db.scalars(select(Service).where(Service.active.is_(True)).order_by(Service.name)).all()
    return render_template(
        "invoice_form.html",
        invoice=invoice,
        v=v,
        rows=rows,
        services=services,
        patients=_patient_options(),
        **_suggestions(),
    )


def _patient_options() -> list[str]:
    return [p.label for p in db.scalars(select(Patient).order_by(Patient.id.desc()))]


def _distinct(column) -> list[str]:
    return [x for x in db.scalars(select(column).distinct().order_by(column)) if x]


def _suggestions() -> dict:
    """القيم السابقة للمناطق ومصادر الإعلان، حتى تنكتب بنفس الشكل كل مرة."""
    used = set(_distinct(Invoice.ad_source)) | set(_distinct(Patient.ad_source))
    sources = DEFAULT_AD_SOURCES + sorted(used - set(DEFAULT_AD_SOURCES))
    areas = sorted(set(_distinct(Invoice.customer_area)) | set(_distinct(Patient.area)))
    return {"areas": areas, "ad_sources": sources}


@app.route("/invoices")
@require("money")
def invoices():
    q = request.args.get("q", "").strip()
    date_from = _date(request.args.get("from"))
    date_to = _date(request.args.get("to"))
    area = request.args.get("area", "").strip()
    source = request.args.get("source", "").strip()
    stmt = scoped(select(Invoice).options(selectinload(Invoice.items)).order_by(Invoice.id.desc()), Invoice.center_id)
    if area:
        stmt = stmt.where(Invoice.customer_area == area)
    if source:
        stmt = stmt.where(Invoice.ad_source == source)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Invoice.customer_name.like(like), Invoice.customer_phone.like(like), Invoice.number.like(like)))
    if date_from:
        stmt = stmt.where(Invoice.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        stmt = stmt.where(Invoice.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    rows = db.scalars(stmt.limit(500)).all()
    return render_template(
        "invoices.html",
        invoices=rows,
        q=q,
        date_from=request.args.get("from", ""),
        date_to=request.args.get("to", ""),
        area=area,
        source=source,
        **_suggestions(),
        sum_total=sum(i.total for i in rows),
        sum_paid=sum(min(i.paid, i.total) for i in rows),
        sum_remaining=sum(i.remaining for i in rows),
    )


@app.route("/invoices/new", methods=["GET", "POST"])
@require("money")
def invoice_new():
    if request.method == "POST":
        inv = Invoice(paid=0, created_by=g.user.username, center_id=write_center())
        error = _fill_invoice(inv)
        if error:
            flash(error, "error")
            return _invoice_form(None)
        db.add(inv)
        db.flush()
        inv.number = f"{inv.id:06d}"
        db.commit()
        flash(f"تم حفظ الفاتورة رقم {inv.number}.", "success")
        return redirect(url_for("invoice_view", invoice_id=inv.id))
    return _invoice_form(None)


@app.route("/invoices/<int:invoice_id>")
@require("money")
def invoice_view(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    check_center(inv.center_id)
    return render_template(
        "invoice_view.html", inv=inv, store_phone=STORE_PHONE, store_address=STORE_ADDRESS
    )


@app.route("/invoices/<int:invoice_id>/edit", methods=["GET", "POST"])
@require("money")
def invoice_edit(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    check_center(inv.center_id)
    if request.method == "POST":
        error = _fill_invoice(inv)
        if error:
            db.rollback()
            flash(error, "error")
            return _invoice_form(inv)
        db.commit()
        flash("تم تعديل الفاتورة.", "success")
        return redirect(url_for("invoice_view", invoice_id=inv.id))
    return _invoice_form(inv)


@app.route("/invoices/<int:invoice_id>/pay", methods=["POST"])
@require("money")
def invoice_pay(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    check_center(inv.center_id)
    amount = _int(request.form.get("amount"))
    if amount <= 0:
        flash("اكتب مبلغ صحيح.", "error")
    else:
        _set_paid(inv, inv.paid + amount)
        db.commit()
        flash(f"تم تسجيل دفعة {money(amount)}.", "success")
    return redirect(url_for("invoice_view", invoice_id=inv.id))


@app.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
@admin_required
def invoice_delete(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    check_center(inv.center_id)
    db.delete(inv)
    db.commit()
    flash(f"تم حذف الفاتورة رقم {inv.number}.", "success")
    return redirect(url_for("invoices"))


def _spent(first: date, last: date, center_id: int | None = None) -> int:
    """مجموع الصرفيات من يوم إلى يوم (الاثنين ضمن الفترة). center_id فارغ = كل المراكز."""
    stmt = select(func.coalesce(func.sum(Expense.amount), 0)).where(Expense.day >= first, Expense.day <= last)
    return db.scalar(stmt.where(Expense.center_id == center_id) if center_id else stmt)


def _collected(start: datetime, end: datetime, center_id: int | None = None) -> int:
    stmt = select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.paid_at >= start, Payment.paid_at < end)
    return db.scalar(stmt.where(Payment.center_id == center_id) if center_id else stmt)


@app.route("/reports/income")
@require("reports")
def income_report():
    """الدخل اليومي لشهر معيّن + الدخل الشهري لسنة كاملة، ناقص الصرفيات = الصافي."""
    try:
        first = datetime.strptime(request.args.get("month", ""), "%Y-%m").date()
    except ValueError:
        first = date.today().replace(day=1)
    days_in_month = calendar.monthrange(first.year, first.month)[1]
    year_start = datetime(first.year, 1, 1)
    year_end = datetime(first.year + 1, 1, 1)

    invoices_year = db.scalars(scoped(
        select(Invoice).options(selectinload(Invoice.items))
        .where(Invoice.created_at >= year_start, Invoice.created_at < year_end),
        Invoice.center_id,
    )).all()
    payments_year = db.scalars(scoped(
        select(Payment).where(Payment.paid_at >= year_start, Payment.paid_at < year_end), Payment.center_id
    )).all()
    visits_year = db.scalars(scoped(select(Visit).where(Visit.at >= year_start, Visit.at < year_end), Visit.center_id)).all()
    expenses_year = db.scalars(scoped(
        select(Expense).where(Expense.day >= year_start.date(), Expense.day < year_end.date()), Expense.center_id
    )).all()

    def empty():
        return {"customers": 0, "sessions": 0, "sales": 0, "collected": 0, "expenses": 0}

    daily = {d: empty() for d in range(1, days_in_month + 1)}
    monthly = {m: empty() for m in range(1, 13)}
    for inv in invoices_year:
        monthly[inv.created_at.month]["sales"] += inv.total
        if inv.created_at.month == first.month:
            daily[inv.created_at.day]["sales"] += inv.total
    for p in payments_year:
        monthly[p.paid_at.month]["collected"] += p.amount
        if p.paid_at.month == first.month:
            daily[p.paid_at.day]["collected"] += p.amount
    for e in expenses_year:
        monthly[e.day.month]["expenses"] += e.amount
        if e.day.month == first.month:
            daily[e.day.day]["expenses"] += e.amount
    for v in visits_year:
        monthly[v.at.month]["sessions"] += 1
        if v.at.month == first.month:
            daily[v.at.day]["sessions"] += 1
    # المراجعين: نحسب كل مريض مرة وحدة باليوم (وبالشهر نجمع مراجعين الأيام)
    seen_by_day: dict[date, set] = {}
    for v in visits_year:
        seen_by_day.setdefault(v.at.date(), set()).add(("p", v.patient_id))
    for inv in invoices_year:
        key = ("p", inv.patient_id) if inv.patient_id else ("i", inv.id)
        seen_by_day.setdefault(inv.created_at.date(), set()).add(key)
    for d, seen in seen_by_day.items():
        monthly[d.month]["customers"] += len(seen)
        if d.month == first.month:
            daily[d.day]["customers"] += len(seen)

    for v in list(daily.values()) + list(monthly.values()):
        v["net"] = v["collected"] - v["expenses"]

    today = date.today()
    daily_rows = [
        {"day": date(first.year, first.month, d), **v}
        for d, v in daily.items()
        if date(first.year, first.month, d) <= today or v["customers"] or v["collected"] or v["sessions"] or v["expenses"]
    ]
    month_totals = monthly[first.month]
    active_days = sum(1 for r in daily_rows if r["customers"])

    # جدول المراجعين: للشهر كله، أو ليوم واحد إذا انضغط على يوم
    picked = _date(request.args.get("day"))
    if picked and (picked.year, picked.month) != (first.year, first.month):
        picked = None
    period_start = datetime.combine(picked or first, datetime.min.time())
    period_end = period_start + timedelta(days=1) if picked else datetime(
        first.year + (first.month == 12), first.month % 12 + 1, 1
    )
    return render_template(
        "income_report.html",
        picked=picked,
        patient_rows=_patient_money_rows(period_start, period_end, g.center_id),
        month=first.strftime("%Y-%m"),
        year=first.year,
        daily_rows=list(reversed(daily_rows)),
        monthly_rows=[{"month": m, **v} for m, v in monthly.items()],
        month_totals=month_totals,
        year_totals={k: sum(v[k] for v in monthly.values()) for k in ("customers", "sessions", "sales", "collected", "expenses", "net")},
        avg_customers=round(month_totals["customers"] / active_days, 1) if active_days else 0,
        avg_collected=round(month_totals["collected"] / len(daily_rows)) if daily_rows else 0,
        max_collected=max((r["collected"] for r in daily_rows), default=0),
    )


def _patient_money_rows(start: datetime, end: datetime, center_id: int | None = None) -> list[dict]:
    """كل مراجع دفع أو أخذ جلسة بالفترة: شكد دفع بالفترة، جلساته، المدفوع الكلي، والمتبقي عليه.
    center_id = الدفعات والجلسات اللي صارت بهذا المركز بس (المدفوع الكلي والمتبقي لملف المريض كله)."""
    pay_stmt = select(Payment).where(Payment.paid_at >= start, Payment.paid_at < end)
    visit_stmt = select(Visit).where(Visit.at >= start, Visit.at < end)
    if center_id:
        pay_stmt, visit_stmt = pay_stmt.where(Payment.center_id == center_id), visit_stmt.where(Visit.center_id == center_id)
    payments = db.scalars(pay_stmt).all()
    visits = db.scalars(visit_stmt).all()
    paid_in_period: dict = {}
    for pay in payments:
        inv = pay.invoice
        key = ("p", inv.patient_id) if inv.patient_id else ("i", inv.id)
        paid_in_period[key] = paid_in_period.get(key, 0) + pay.amount
    keys = set(paid_in_period) | {("p", v.patient_id) for v in visits}

    rows = []
    for kind, ident in keys:
        if kind == "p":
            p = db.get(Patient, ident)
            if p is None:
                continue
            cards = p.cards
            rows.append({
                "name": p.name,
                "patient": p,
                "card": cards[0] if cards else None,
                "paid_period": paid_in_period.get((kind, ident), 0),
                "sessions_total": sum(c.sessions_count for c in cards) if cards else p.sessions_bought,
                "sessions_done": sum(c.completed for c in cards) if cards else p.sessions_used,
                "paid_total": sum(min(i.paid, i.total) for i in p.invoices),
                "remaining": sum(i.remaining for i in p.invoices),
            })
        else:
            inv = db.get(Invoice, ident)
            rows.append({
                "name": inv.customer_name, "patient": None, "card": None,
                "paid_period": paid_in_period[(kind, ident)], "sessions_total": 0, "sessions_done": 0,
                "paid_total": min(inv.paid, inv.total), "remaining": inv.remaining,
            })
    return sorted(rows, key=lambda r: (-r["paid_period"], r["name"]))


@app.route("/reports/customers")
@require("reports")
def customers_report():
    """عدد المرضى والمبيعات حسب المنطقة وحسب الإعلان اللي جابهم."""
    date_from = _date(request.args.get("from"), date.today().replace(day=1))
    date_to = _date(request.args.get("to"), date.today())
    rows = db.scalars(scoped(
        select(Invoice)
        .options(selectinload(Invoice.items))
        .where(
            Invoice.created_at >= datetime.combine(date_from, datetime.min.time()),
            Invoice.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()),
        ),
        Invoice.center_id,
    )).all()

    def group(key) -> list[dict]:
        groups: dict[str, dict] = {}
        for inv in rows:
            name = getattr(inv, key) or "غير محدد"
            gr = groups.setdefault(name, {"name": name, "value": getattr(inv, key), "people": set(), "total": 0})
            gr["people"].add(("p", inv.patient_id) if inv.patient_id else ("i", inv.id))
            gr["total"] += inv.total
        for gr in groups.values():
            gr["count"] = len(gr.pop("people"))
        people = sum(gr["count"] for gr in groups.values())
        result = sorted(groups.values(), key=lambda x: (x["count"], x["total"]), reverse=True)
        for gr in result:
            gr["share"] = round(gr["count"] * 100 / people) if people else 0
        return result

    return render_template(
        "customers_report.html",
        by_area=group("customer_area"),
        by_source=group("ad_source"),
        count=len({("p", i.patient_id) if i.patient_id else ("i", i.id) for i in rows}),
        total=sum(i.total for i in rows),
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
    )


# ---------------------------------------------------------------- الموظفين

def _save_employee(emp: Employee) -> str | None:
    """يملي بيانات الموظف من الفورم، ويرجع رسالة خطأ إذا أكو مشكلة."""
    name = request.form.get("name", "").strip()
    if not name:
        return "اسم الموظف مطلوب."
    emp.name = name
    emp.phone = request.form.get("phone", "").strip()
    emp.job_title = request.form.get("job_title", "").strip()
    emp.salary = max(_int(request.form.get("salary")), 0)
    emp.hire_date = _date(request.form.get("hire_date"))
    emp.device_user_id = request.form.get("device_user_id", "").strip()
    emp.is_therapist = bool(request.form.get("is_therapist"))
    emp.notes = request.form.get("notes", "").strip()
    # المالك يحدد مركز الموظف؛ غيره الموظف ينضاف لمركزه
    if g.user.is_owner and _center_obj(_int(request.form.get("center_id"))):
        emp.center_id = _int(request.form.get("center_id"))
    elif not emp.center_id:
        emp.center_id = write_center()
    return None


@app.route("/employees")
@require("employees")
def employees():
    rows = db.scalars(scoped(select(Employee).order_by(Employee.active.desc(), Employee.name), Employee.center_id)).all()
    return render_template("employees.html", employees=rows)


@app.route("/employees/new", methods=["GET", "POST"])
@require("employees")
def employee_new():
    emp = Employee()
    if request.method == "POST":
        error = _save_employee(emp)
        if error:
            flash(error, "error")
            return render_template("employee_form.html", emp=None, form=request.form)
        db.add(emp)
        db.commit()
        flash(f"تمت إضافة الموظف {emp.name}.", "success")
        return redirect(url_for("employees"))
    return render_template("employee_form.html", emp=None, form={})


@app.route("/employees/<int:emp_id>/edit", methods=["GET", "POST"])
@require("employees")
def employee_edit(emp_id: int):
    emp = db.get(Employee, emp_id) or abort(404)
    check_center(emp.center_id)
    if request.method == "POST":
        error = _save_employee(emp)
        if error:
            db.rollback()
            flash(error, "error")
            return render_template("employee_form.html", emp=emp, form=request.form)
        db.commit()
        flash("تم حفظ بيانات الموظف.", "success")
        return redirect(url_for("employees"))
    return render_template("employee_form.html", emp=emp, form={})


@app.route("/employees/<int:emp_id>/toggle", methods=["POST"])
@require("employees")
def employee_toggle(emp_id: int):
    emp = db.get(Employee, emp_id) or abort(404)
    check_center(emp.center_id)
    emp.active = not emp.active
    db.commit()
    flash(f"{emp.name}: {'تم تفعيله' if emp.active else 'تم إيقافه (ما يكدر يسجّل حضور)'}.", "success")
    return redirect(url_for("employees"))


# ---------------------------------------------------------------- الحضور

MAX_PHOTO_BYTES = 2 * 1024 * 1024


def _jpeg_bytes(photo: str | bytes) -> bytes | None:
    """صورة JPEG من data URL (المتصفح) أو bytes، أو None إذا مو صورة صالحة."""
    if isinstance(photo, str):
        prefix = "data:image/jpeg;base64,"
        if not photo.startswith(prefix):
            return None
        try:
            photo = base64.b64decode(photo[len(prefix):], validate=True)
        except ValueError:
            return None
    if not photo.startswith(b"\xff\xd8") or len(photo) > MAX_PHOTO_BYTES:
        return None
    return photo


def _save_photo(photo: str | bytes, emp: Employee, now: datetime, kind: str) -> str:
    """يحفظ صورة الحضور ويرجع اسم الملف، أو فارغ إذا ما أكو صورة صالحة."""
    data = _jpeg_bytes(photo)
    if data is None:
        return ""
    name = f"{now:%Y%m%d-%H%M%S}-{emp.id}-{kind}-{secrets.token_hex(3)}.jpg"
    (PHOTO_DIR / name).write_bytes(data)
    return name


def _punch(emp: Employee, source: str, photo: str | bytes = "", center_id: int | None = None) -> str:
    """يسجّل حضور إذا ما مسجّل اليوم، وإلا يسجّل انصراف. يرجع رسالة للعرض."""
    now = datetime.now().replace(microsecond=0)
    rec = db.scalar(select(Attendance).where(Attendance.employee_id == emp.id, Attendance.day == now.date()))
    if rec is None:
        db.add(Attendance(
            employee_id=emp.id, day=now.date(), check_in=now, source=source, center_id=center_id or emp.center_id,
            photo_in=_save_photo(photo, emp, now, "in"),
        ))
        db.commit()
        return f"أهلاً {emp.name} 👋 تم تسجيل حضورك الساعة {hm(now)}"
    if rec.check_out is None:
        if (now - rec.check_in).total_seconds() < 60:
            return f"{emp.name}، حضورك مسجّل من شوية. لتسجيل الانصراف انتظر دقيقة."
        rec.check_out = now
        rec.photo_out = _save_photo(photo, emp, now, "out")
        db.commit()
        return f"مع السلامة {emp.name} 👋 تم تسجيل انصرافك الساعة {hm(now)} ({rec.hours} ساعة)"
    return f"{emp.name}، حضورك وانصرافك لليوم مسجّلين من قبل."


def _safe_back(url: str) -> str:
    # نرجع بس لصفحة داخل النظام (مو رابط لموقع ثاني)
    return url if url.startswith("/") and not url.startswith("//") else ""


@app.route("/checkin", methods=["GET", "POST"])
def checkin():
    """شاشة الحضور على بي سي المركز: الموظف يدوس اسمه وكاميرا البي سي تلقط صورته.
    تنفتح بس لحساب مسجّل دخول (بي سي الاستقبال)، وتطلع موظفين مركزه بس."""
    if g.user is None:
        return redirect(url_for("login", next=request.full_path if request.args else request.path))
    back = _safe_back(request.values.get("back", ""))
    center_id = write_center()
    message, ok = None, False
    if request.method == "POST":
        emp = db.get(Employee, _int(request.form.get("employee_id")))
        if emp is None or not emp.active or emp.center_id != center_id:
            message = "اختار اسمك من القائمة."
        elif not request.form.get("photo", "").startswith("data:image/jpeg;base64,"):
            message = "ما انلقطت صورة. تأكد إن الكاميرا شغّالة وحاول مرة ثانية."
        else:
            message, ok = _punch(emp, "camera", request.form["photo"], center_id), True
    today = date.today()
    emps = db.scalars(
        select(Employee).where(Employee.active.is_(True), Employee.center_id == center_id).order_by(Employee.name)
    ).all()
    status = {
        r.employee_id: ("out" if r.check_out else "in")
        for r in db.scalars(select(Attendance).where(Attendance.day == today))
    }
    return render_template(
        "checkin.html", message=message, ok=ok, now=datetime.now(), employees=emps, status=status, back=back,
    )


@app.route("/attendance/photo/<name>")
@require("attendance")
def attendance_photo(name: str):
    # send_from_directory يرفض أي مسار يطلع برّه مجلد الصور
    return send_from_directory(PHOTO_DIR, name, mimetype="image/jpeg", max_age=86400)


@app.route("/attendance")
@require("attendance")
def attendance():
    day = _date(request.args.get("day"), date.today())
    emps = db.scalars(scoped(
        select(Employee).where(Employee.active.is_(True)).order_by(Employee.center_id, Employee.name), Employee.center_id
    )).all()
    records = {
        r.employee_id: r for r in db.scalars(select(Attendance).where(Attendance.day == day))
    }
    return render_template(
        "attendance.html",
        day=day,
        rows=[(e, records.get(e.id)) for e in emps],
        prev_day=day - timedelta(days=1),
        next_day=day + timedelta(days=1),
    )


@app.route("/attendance/manual", methods=["POST"])
@admin_required
def attendance_manual():
    """تعديل يدوي من المدير: يحدد وقت الحضور والانصراف لموظف بيوم معيّن."""
    emp = db.get(Employee, _int(request.form.get("employee_id"))) or abort(404)
    check_center(emp.center_id)
    day = _date(request.form.get("day")) or abort(400)

    def _at(field):
        raw = request.form.get(field, "").strip()
        try:
            return datetime.combine(day, datetime.strptime(raw, "%H:%M").time()) if raw else None
        except ValueError:
            return None

    check_in, check_out = _at("check_in"), _at("check_out")
    rec = db.scalar(select(Attendance).where(Attendance.employee_id == emp.id, Attendance.day == day))
    if check_in is None:
        if rec:
            db.delete(rec)
        db.commit()
        flash(f"تم مسح حضور {emp.name} ليوم {day}.", "success")
    elif check_out and check_out <= check_in:
        flash("وقت الانصراف لازم يكون بعد وقت الحضور.", "error")
    else:
        if rec is None:
            rec = Attendance(employee_id=emp.id, day=day, center_id=emp.center_id)
            db.add(rec)
        rec.check_in, rec.check_out, rec.source = check_in, check_out, "manual"
        db.commit()
        flash(f"تم حفظ حضور {emp.name}.", "success")
    return redirect(url_for("attendance", day=day.isoformat()))


@app.route("/attendance/report")
@require("reports")
def attendance_report():
    month_raw = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        first = datetime.strptime(month_raw, "%Y-%m").date()
    except ValueError:
        first = date.today().replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    emps = db.scalars(scoped(select(Employee).order_by(Employee.active.desc(), Employee.name), Employee.center_id)).all()
    rows = []
    for e in emps:
        recs = db.scalars(
            select(Attendance).where(Attendance.employee_id == e.id, Attendance.day.between(first, last))
        ).all()
        if not recs and not e.active:
            continue
        rows.append({
            "emp": e,
            "days": sum(1 for r in recs if r.check_in),
            "hours": round(sum(r.hours for r in recs), 2),
            "missing_out": sum(1 for r in recs if r.check_in and not r.check_out and r.day < date.today()),
        })
    return render_template("attendance_report.html", rows=rows, month=first.strftime("%Y-%m"))


# ---------------------------------------------------------------- المستخدمين

# أنواع الحسابات: owner = مالك (كل المراكز)، manager = مسؤول مركز (كلشي بمركزه)، reception = موظف بصلاحيات
ROLES = {"owner": "مالك — كل المراكز", "manager": "مسؤول مركز", "reception": "موظف (بالصلاحيات المؤشرة)"}


def _role_of(u: User) -> str:
    return "owner" if u.is_owner else "manager" if u.is_admin else "reception"


def _apply_role(u: User) -> str | None:
    """يقرا نوع الحساب ومركزه والصلاحيات من الفورم. يرجع رسالة خطأ إذا أكو مشكلة."""
    kind = request.form.get("kind", "reception")
    if kind not in ROLES:
        return "اختار نوع الحساب."
    center = _center_obj(_int(request.form.get("center_id")))
    if kind != "owner" and center is None:
        return "اختار مركز الحساب."
    if u.id == g.user.id and kind != "owner":
        return "ما تكدر تشيل صلاحية المالك عن حسابك."
    u.role = "reception" if kind == "reception" else "admin"
    u.center_id = None if kind == "owner" else center.id
    u.permissions = ",".join(p for p in request.form.getlist("permissions") if p in PERMISSIONS)
    return None


@app.route("/users", methods=["GET", "POST"])
@owner_required
def users():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or len(password) < 6:
            flash("اكتب اسم مستخدم، وكلمة سر 6 أحرف أو أكثر.", "error")
        elif db.scalar(select(User).where(User.username == username)):
            flash("اسم المستخدم موجود من قبل.", "error")
        else:
            u = User(username=username)
            error = _apply_role(u)
            if error:
                flash(error, "error")
            else:
                u.set_password(password)
                db.add(u)
                db.commit()
                flash(f"تمت إضافة المستخدم {username}.", "success")
        return redirect(url_for("users"))
    rows = db.scalars(select(User).order_by(User.center_id.is_not(None), User.center_id, User.role, User.id)).all()
    return render_template(
        "users.html", users=rows, permissions=PERMISSIONS, roles=ROLES, role_of=_role_of, all_centers=_centers(),
    )


@app.route("/users/<int:user_id>/permissions", methods=["POST"])
@owner_required
def user_permissions(user_id: int):
    u = db.get(User, user_id) or abort(404)
    error = _apply_role(u)
    if error:
        db.rollback()
        flash(error, "error")
        return redirect(url_for("users"))
    db.commit()
    flash(f"تم حفظ حساب {u.username}.", "success")
    return redirect(url_for("users"))


@app.route("/users/<int:user_id>/password", methods=["POST"])
@login_required
def user_password(user_id: int):
    if user_id != g.user.id and not g.user.is_owner:
        abort(403)
    u = db.get(User, user_id) or abort(404)
    password = request.form.get("password", "")
    if len(password) < 6:
        flash("كلمة السر لازم تكون 6 أحرف أو أكثر.", "error")
    else:
        u.set_password(password)
        db.commit()
        flash(f"تم تغيير كلمة سر {u.username}.", "success")
    return redirect(url_for("users") if g.user.is_owner else url_for("home"))


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@owner_required
def user_delete(user_id: int):
    u = db.get(User, user_id) or abort(404)
    if u.id == g.user.id:
        flash("ما تكدر تحذف حسابك.", "error")
    else:
        db.delete(u)
        db.commit()
        flash(f"تم حذف المستخدم {u.username}.", "success")
    return redirect(url_for("users"))


# ---------------------------------------------------------------- المراكز

@app.route("/centers", methods=["GET", "POST"])
@owner_required
def centers_page():
    if request.method == "POST":
        cid = _int(request.form.get("center_id"))
        c = db.get(Center, cid) if cid else Center()
        if c is None:
            abort(404)
        name = request.form.get("name", "").strip()
        if not name:
            flash("اكتب اسم المركز.", "error")
        elif db.scalar(select(Center).where(Center.name == name, Center.id != (c.id or 0))):
            flash("أكو مركز بنفس الاسم.", "error")
        else:
            c.name = name
            if not c.id:
                db.add(c)
            db.commit()
            flash(f"تم حفظ المركز: {c.name}.", "success")
        return redirect(url_for("centers_page"))
    rows = db.scalars(select(Center).order_by(Center.id)).all()
    counts = {
        c.id: {
            "users": db.scalar(select(func.count(User.id)).where(User.center_id == c.id)),
            "employees": db.scalar(select(func.count(Employee.id)).where(Employee.center_id == c.id, Employee.active.is_(True))),
        }
        for c in rows
    }
    return render_template(
        "centers.html", rows=rows, counts=counts,
        can_import=DATABASE_URL.startswith("sqlite:///") and _system_is_empty(),
    )


# ---------------------------------------------------------------- نقل البيانات القديمة

def _system_is_empty() -> bool:
    """النقل مسموح بس على سيرفر جديد (ما بيه مرضى ولا استمارات ولا فلوس)، حتى ما تنمسح بيانات."""
    return not any(db.scalar(select(func.count(m.id))) for m in (Patient, Invoice, Payment, Expense, Employee))


_PHOTO_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.jpg$")


def _import_upload(upload) -> str | None:
    """ملف reception.db، أو zip لمجلد data كامل (القاعدة + صور المرضى والحضور). يرجع رسالة خطأ أو None."""
    raw = upload.read()
    photos: dict[Path, bytes] = {}
    if raw[:4] == b"PK\x03\x04":
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            return "ملف الـ zip خربان."
        db_bytes = None
        for info in zf.infolist():
            parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
            if info.is_dir() or not parts:
                continue
            if parts[-1] == "reception.db":
                db_bytes = zf.read(info)
            elif len(parts) >= 2 and parts[-2] in ("patient_photos", "attendance_photos") and _PHOTO_NAME.match(parts[-1]):
                folder = PATIENT_PHOTO_DIR if parts[-2] == "patient_photos" else PHOTO_DIR
                photos[folder / parts[-1]] = zf.read(info)
        if db_bytes is None:
            return "ما لكيت reception.db داخل الـ zip. اضغط مجلد data كله."
        raw = db_bytes
    if raw[:16] != b"SQLite format 3\x00":
        return "هذا مو ملف قاعدة بيانات النظام (reception.db)."
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "old.db"
        src_path.write_bytes(raw)
        src = sqlite3.connect(src_path)
        try:
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"patients", "users", "invoices"} <= tables:
                return "هذا مو ملف قاعدة بيانات النظام (reception.db)."
            # backup يكتب فوق نفس ملف القاعدة، فالنظام والبوت يشوفون البيانات الجديدة بدون إعادة تشغيل
            db.remove()
            engine.dispose()
            dst = sqlite3.connect(DATABASE_URL.removeprefix("sqlite:///"))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    for path, data in photos.items():
        path.write_bytes(data)
    init_db()  # يضيف أعمدة المراكز للقاعدة القديمة، وكل بياناتها تصير للمركز الأول
    return None


@app.route("/centers/import", methods=["GET", "POST"])
@owner_required
def import_data():
    if not DATABASE_URL.startswith("sqlite:///"):
        abort(404)
    if not _system_is_empty():
        flash("النظام بيه بيانات، فالنقل ما يصير حتى ما تنمسح. النقل يصير مرة وحدة على سيرفر جديد.", "error")
        return redirect(url_for("centers_page"))
    if request.method == "POST":
        upload = request.files.get("file")
        if not upload or not upload.filename:
            flash("اختار الملف أول.", "error")
            return redirect(url_for("import_data"))
        error = _import_upload(upload)
        if error:
            flash(error, "error")
            return redirect(url_for("import_data"))
        session.clear()
        flash("✅ انتقلت البيانات القديمة كلها للمركز الأول. ادخل بحسابك القديم (نفس اسم المستخدم وكلمة السر اللي جانت بالبي سي).", "success")
        return redirect(url_for("login"))
    return render_template("import.html")


@app.route("/centers/<int:center_id>/toggle", methods=["POST"])
@owner_required
def center_toggle(center_id: int):
    c = db.get(Center, center_id) or abort(404)
    if c.active and len(_centers()) == 1:
        flash("لازم يبقى مركز واحد شغّال على الأقل.", "error")
    else:
        c.active = not c.active
        db.commit()
        flash(f"{c.name}: {'رجع شغّال' if c.active else 'توقف (بياناته تبقى محفوظة)'}.", "success")
    return redirect(url_for("centers_page"))


from . import cards, clinic, expenses, pdf_report, telegram_web  # noqa: E402,F401  (الاستمارة، المرضى، المواعيد، الصرفيات، تقرير PDF، التليكرام)

init_db()
