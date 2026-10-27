"""
نظام الرسبشن (ويب محلي): فواتير + إدارة موظفين + حضور وانصراف بالرمز السري.

التشغيل:  python -m reception.app   (من مجلد grada_bot)
ثم افتح المتصفح على  http://localhost:5000
"""
import calendar
import os
import secrets
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import create_engine, func, or_, select
from sqlalchemy.orm import scoped_session, selectinload, sessionmaker

from .models import Attendance, Base, Employee, Invoice, InvoiceItem, User

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("RECEPTION_DATABASE_URL", f"sqlite:///{DATA_DIR / 'reception.db'}")
STORE_NAME = os.getenv("RECEPTION_STORE_NAME", "GRADA STORE")
STORE_PHONE = os.getenv("RECEPTION_STORE_PHONE", "")
STORE_ADDRESS = os.getenv("RECEPTION_STORE_ADDRESS", "")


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
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
db = scoped_session(sessionmaker(bind=engine, expire_on_commit=False, future=True))

app = Flask(__name__)
app.secret_key = _secret_key()
app.permanent_session_lifetime = timedelta(hours=12)


def init_db() -> None:
    """ينشئ الجداول، وأول مرة ينشئ حساب المدير."""
    Base.metadata.create_all(engine)
    if db.scalar(select(func.count(User.id))) == 0:
        password = os.getenv("RECEPTION_ADMIN_PASSWORD", "").strip() or "admin"
        admin = User(username="admin", role="admin")
        admin.set_password(password)
        db.add(admin)
        db.commit()
        print(f"✅ تم إنشاء حساب المدير: admin / {password}  (غيّر كلمة السر من صفحة المستخدمين)")
    db.remove()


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
    return {"user": g.get("user"), "store_name": STORE_NAME, "today": date.today()}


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


@app.before_request
def _load_user():
    g.user = db.get(User, session["uid"]) if session.get("uid") else None
    # حماية بسيطة من إرسال فورمات من مواقع ثانية
    if request.method == "POST" and request.form.get("csrf") != session.get("csrf"):
        abort(400, "انتهت صلاحية الصفحة، حدّثها وحاول مرة ثانية.")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user.is_admin:
            flash("هذه الصفحة للمدير فقط.", "error")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------- الدخول

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.scalar(select(User).where(User.username == request.form.get("username", "").strip()))
        if user and user.check_password(request.form.get("password", "")):
            session.clear()
            session.permanent = True
            session["uid"] = user.id
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
        flash("اسم المستخدم أو كلمة السر غلط.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- الرئيسية

@app.route("/")
@login_required
def dashboard():
    today = date.today()
    start = datetime.combine(today, datetime.min.time())
    todays = db.scalars(select(Invoice).where(Invoice.created_at >= start)).all()
    present = db.scalar(
        select(func.count(Attendance.id)).where(Attendance.day == today, Attendance.check_in.is_not(None))
    )
    active_count = db.scalar(select(func.count(Employee.id)).where(Employee.active.is_(True)))
    recent = db.scalars(select(Invoice).order_by(Invoice.id.desc()).limit(8)).all()
    all_invoices = db.scalars(select(Invoice).options(selectinload(Invoice.items))).all()
    unpaid = [i for i in all_invoices if i.remaining > 0]
    return render_template(
        "dashboard.html",
        todays_count=len(todays),
        todays_total=sum(i.total for i in todays),
        todays_paid=sum(min(i.paid, i.total) for i in todays),
        present=present,
        active_count=active_count,
        recent=recent,
        unpaid_total=sum(i.remaining for i in unpaid),
        unpaid_count=len(unpaid),
    )


# ---------------------------------------------------------------- الفواتير

def _items_from_form() -> list[InvoiceItem]:
    items = []
    for desc, qty, price in zip(
        request.form.getlist("item_desc"),
        request.form.getlist("item_qty"),
        request.form.getlist("item_price"),
    ):
        desc = desc.strip()
        if desc:
            items.append(InvoiceItem(description=desc, quantity=max(_int(qty, 1), 1), unit_price=max(_int(price), 0)))
    return items


def _invoice_form(invoice: Invoice | None):
    """يعرض فورم الفاتورة: بعد خطأ نرجّع اللي كتبه المستخدم، وإلا بيانات الفاتورة الموجودة."""
    if request.method == "POST":
        f = request.form
        v = f
        rows = list(zip(f.getlist("item_desc"), f.getlist("item_qty"), f.getlist("item_price")))
    elif invoice:
        v = {
            "customer_name": invoice.customer_name,
            "customer_phone": invoice.customer_phone,
            "discount": invoice.discount,
            "paid": invoice.paid,
            "notes": invoice.notes,
        }
        rows = [(i.description, i.quantity, i.unit_price) for i in invoice.items]
    else:
        v, rows = {}, []
    return render_template("invoice_form.html", invoice=invoice, v=v, rows=rows)


@app.route("/invoices")
@login_required
def invoices():
    q = request.args.get("q", "").strip()
    date_from = _date(request.args.get("from"))
    date_to = _date(request.args.get("to"))
    stmt = select(Invoice).order_by(Invoice.id.desc())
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
        sum_total=sum(i.total for i in rows),
        sum_paid=sum(min(i.paid, i.total) for i in rows),
        sum_remaining=sum(i.remaining for i in rows),
    )


@app.route("/invoices/new", methods=["GET", "POST"])
@login_required
def invoice_new():
    if request.method == "POST":
        items = _items_from_form()
        name = request.form.get("customer_name", "").strip()
        if not name or not items:
            flash("لازم تكتب اسم الزبون ومادة وحدة على الأقل.", "error")
            return _invoice_form(None)
        inv = Invoice(
            customer_name=name,
            customer_phone=request.form.get("customer_phone", "").strip(),
            discount=max(_int(request.form.get("discount")), 0),
            paid=max(_int(request.form.get("paid")), 0),
            notes=request.form.get("notes", "").strip(),
            created_by=g.user.username,
            items=items,
        )
        db.add(inv)
        db.flush()
        inv.number = f"{inv.id:06d}"
        db.commit()
        flash(f"تم حفظ الفاتورة رقم {inv.number}.", "success")
        return redirect(url_for("invoice_view", invoice_id=inv.id))
    return _invoice_form(None)


@app.route("/invoices/<int:invoice_id>")
@login_required
def invoice_view(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    return render_template(
        "invoice_view.html", inv=inv, store_phone=STORE_PHONE, store_address=STORE_ADDRESS
    )


@app.route("/invoices/<int:invoice_id>/edit", methods=["GET", "POST"])
@login_required
def invoice_edit(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    if request.method == "POST":
        items = _items_from_form()
        name = request.form.get("customer_name", "").strip()
        if not name or not items:
            flash("لازم تكتب اسم الزبون ومادة وحدة على الأقل.", "error")
            return _invoice_form(inv)
        inv.customer_name = name
        inv.customer_phone = request.form.get("customer_phone", "").strip()
        inv.discount = max(_int(request.form.get("discount")), 0)
        inv.paid = max(_int(request.form.get("paid")), 0)
        inv.notes = request.form.get("notes", "").strip()
        inv.items = items
        db.commit()
        flash("تم تعديل الفاتورة.", "success")
        return redirect(url_for("invoice_view", invoice_id=inv.id))
    return _invoice_form(inv)


@app.route("/invoices/<int:invoice_id>/pay", methods=["POST"])
@login_required
def invoice_pay(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    amount = _int(request.form.get("amount"))
    if amount <= 0:
        flash("اكتب مبلغ صحيح.", "error")
    else:
        inv.paid += amount
        db.commit()
        flash(f"تم تسجيل دفعة {money(amount)}.", "success")
    return redirect(url_for("invoice_view", invoice_id=inv.id))


@app.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
@admin_required
def invoice_delete(invoice_id: int):
    inv = db.get(Invoice, invoice_id) or abort(404)
    db.delete(inv)
    db.commit()
    flash(f"تم حذف الفاتورة رقم {inv.number}.", "success")
    return redirect(url_for("invoices"))


# ---------------------------------------------------------------- الموظفين

def _pin_taken(pin: str, exclude_id: int | None = None) -> bool:
    for emp in db.scalars(select(Employee).where(Employee.active.is_(True))):
        if emp.id != exclude_id and emp.check_pin(pin):
            return True
    return False


def _save_employee(emp: Employee) -> str | None:
    """يملي بيانات الموظف من الفورم، ويرجع رسالة خطأ إذا أكو مشكلة."""
    name = request.form.get("name", "").strip()
    if not name:
        return "اسم الموظف مطلوب."
    pin = request.form.get("pin", "").strip()
    if pin:
        if not pin.isdigit() or not 4 <= len(pin) <= 8:
            return "الرمز السري لازم يكون أرقام فقط، من 4 إلى 8 أرقام."
        if _pin_taken(pin, emp.id):
            return "هذا الرمز مستخدم لموظف ثاني، اختار رمز غيره."
        emp.set_pin(pin)
    elif not emp.pin_hash:
        return "لازم تحدد رمز سري للموظف حتى يكدر يسجّل حضوره."
    emp.name = name
    emp.phone = request.form.get("phone", "").strip()
    emp.job_title = request.form.get("job_title", "").strip()
    emp.salary = max(_int(request.form.get("salary")), 0)
    emp.hire_date = _date(request.form.get("hire_date"))
    emp.device_user_id = request.form.get("device_user_id", "").strip()
    emp.notes = request.form.get("notes", "").strip()
    return None


@app.route("/employees")
@admin_required
def employees():
    rows = db.scalars(select(Employee).order_by(Employee.active.desc(), Employee.name)).all()
    return render_template("employees.html", employees=rows)


@app.route("/employees/new", methods=["GET", "POST"])
@admin_required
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
@admin_required
def employee_edit(emp_id: int):
    emp = db.get(Employee, emp_id) or abort(404)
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
@admin_required
def employee_toggle(emp_id: int):
    emp = db.get(Employee, emp_id) or abort(404)
    emp.active = not emp.active
    db.commit()
    flash(f"{emp.name}: {'تم تفعيله' if emp.active else 'تم إيقافه (ما يكدر يسجّل حضور)'}.", "success")
    return redirect(url_for("employees"))


# ---------------------------------------------------------------- الحضور

def _punch(emp: Employee, source: str) -> str:
    """يسجّل حضور إذا ما مسجّل اليوم، وإلا يسجّل انصراف. يرجع رسالة للعرض."""
    now = datetime.now().replace(microsecond=0)
    rec = db.scalar(select(Attendance).where(Attendance.employee_id == emp.id, Attendance.day == now.date()))
    if rec is None:
        db.add(Attendance(employee_id=emp.id, day=now.date(), check_in=now, source=source))
        db.commit()
        return f"أهلاً {emp.name} 👋 تم تسجيل حضورك الساعة {hm(now)}"
    if rec.check_out is None:
        if (now - rec.check_in).total_seconds() < 60:
            return f"{emp.name}، حضورك مسجّل من شوية. لتسجيل الانصراف انتظر دقيقة."
        rec.check_out = now
        db.commit()
        return f"مع السلامة {emp.name} 👋 تم تسجيل انصرافك الساعة {hm(now)} ({rec.hours} ساعة)"
    return f"{emp.name}، حضورك وانصرافك لليوم مسجّلين من قبل."


@app.route("/checkin", methods=["GET", "POST"])
def checkin():
    """شاشة تسجيل الحضور بالرمز السري — تنفتح على حاسبة الرسبشن بدون تسجيل دخول."""
    message, ok = None, False
    if request.method == "POST":
        pin = request.form.get("pin", "").strip()
        emp = None
        if pin.isdigit():
            emp = next(
                (e for e in db.scalars(select(Employee).where(Employee.active.is_(True))) if e.check_pin(pin)),
                None,
            )
        if emp:
            message, ok = _punch(emp, "pin"), True
        else:
            message = "الرمز غلط، حاول مرة ثانية."
    return render_template("checkin.html", message=message, ok=ok, now=datetime.now())


@app.route("/attendance")
@login_required
def attendance():
    day = _date(request.args.get("day"), date.today())
    emps = db.scalars(select(Employee).where(Employee.active.is_(True)).order_by(Employee.name)).all()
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
            rec = Attendance(employee_id=emp.id, day=day)
            db.add(rec)
        rec.check_in, rec.check_out, rec.source = check_in, check_out, "manual"
        db.commit()
        flash(f"تم حفظ حضور {emp.name}.", "success")
    return redirect(url_for("attendance", day=day.isoformat()))


@app.route("/attendance/report")
@admin_required
def attendance_report():
    month_raw = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        first = datetime.strptime(month_raw, "%Y-%m").date()
    except ValueError:
        first = date.today().replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    emps = db.scalars(select(Employee).order_by(Employee.active.desc(), Employee.name)).all()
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

@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = "admin" if request.form.get("role") == "admin" else "reception"
        if not username or len(password) < 6:
            flash("اكتب اسم مستخدم، وكلمة سر 6 أحرف أو أكثر.", "error")
        elif db.scalar(select(User).where(User.username == username)):
            flash("اسم المستخدم موجود من قبل.", "error")
        else:
            u = User(username=username, role=role)
            u.set_password(password)
            db.add(u)
            db.commit()
            flash(f"تمت إضافة المستخدم {username}.", "success")
        return redirect(url_for("users"))
    return render_template("users.html", users=db.scalars(select(User).order_by(User.id)).all())


@app.route("/users/<int:user_id>/password", methods=["POST"])
@login_required
def user_password(user_id: int):
    if user_id != g.user.id and not g.user.is_admin:
        abort(403)
    u = db.get(User, user_id) or abort(404)
    password = request.form.get("password", "")
    if len(password) < 6:
        flash("كلمة السر لازم تكون 6 أحرف أو أكثر.", "error")
    else:
        u.set_password(password)
        db.commit()
        flash(f"تم تغيير كلمة سر {u.username}.", "success")
    return redirect(url_for("users") if g.user.is_admin else url_for("dashboard"))


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@admin_required
def user_delete(user_id: int):
    u = db.get(User, user_id) or abort(404)
    if u.id == g.user.id:
        flash("ما تكدر تحذف حسابك.", "error")
    else:
        db.delete(u)
        db.commit()
        flash(f"تم حذف المستخدم {u.username}.", "success")
    return redirect(url_for("users"))


init_db()

if __name__ == "__main__":
    host = os.getenv("RECEPTION_HOST", "0.0.0.0")
    port = int(os.getenv("RECEPTION_PORT", "5000"))
    print(f"🟢 نظام الرسبشن شغّال: افتح المتصفح على http://localhost:{port}")
    try:
        from waitress import serve

        serve(app, host=host, port=port)
    except ImportError:
        app.run(host=host, port=port, debug=False)
