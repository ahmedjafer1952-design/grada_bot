"""استمارة المراجع: نفس الورقة الورقية للمركز، وهي الشاشة الرئيسية للرسبشن."""
import secrets
from datetime import date, datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, send_from_directory, url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .app import (
    PATIENT_PHOTO_DIR, _date, _int, _jpeg_bytes, _set_paid, _suggestions, admin_required, app, check_center, db,
    login_required, require, scoped, STORE_NAME, wa_link, wa_phone, write_center,
)
from .models import Appointment, Invoice, InvoiceItem, Patient, TreatmentCard, Visit

# العلاجات بنفس ترتيب الاستمارة: العمود اليمين أولاً، بعده العمود الثاني
TREATMENTS = [
    "الرنين الحيوي", "تحفيز الأعصاب", "تحفيز العضلات", "الأشعة الحمراء", "المساج العلاجي",
    "الموجات فوق الصوتية", "تحفيز بالأبر الصينية", "الكايروبرايتك", "التأهيل الحركي",
    "خشبة الفقرات", "سحب الأعصاب", "الحجامة العامة", "حجامة القدم", "حجامة الظهر",
    "سحب بالحجامة", "جهاز الشوك ويف", "سدية سحب الفقرات", "جهاز الليزر",
]
# أسماء تغيّرت بالاستمارة الجديدة
RENAMED = {"خشنة الفقرات": "خشبة الفقرات"}
# مربع الجلسات المكتملة بالاستمارة: 5 × 14 دائرة
MAX_SESSIONS = 70


def open_card_for(patient_id: int) -> TreatmentCard | None:
    """آخر استمارة للمريض بيها دوائر فارغة، حتى الجلسة تنحسب عليها."""
    for card in db.scalars(
        select(TreatmentCard).where(TreatmentCard.patient_id == patient_id).order_by(TreatmentCard.id.desc())
    ):
        if card.completed < card.sessions_count:
            return card
    return None


def _fill_card(card: TreatmentCard, patient: Patient) -> str | None:
    """يملي الاستمارة والمريض من الفورم، ويحدّث فاتورتها (المجموع والمدفوع)."""
    name = request.form.get("name", "").strip()
    if not name:
        return "اكتب اسم المراجع."
    age = request.form.get("age", "").strip()
    if age and (not age.isdigit() or not 0 < int(age) < 120):
        return "العمر لازم يكون رقم صحيح."
    phone = request.form.get("phone", "").strip()
    if phone and not wa_phone(phone):
        return "رقم الهاتف مو صحيح. اكتبه مثل 07701234567."
    sessions = _int(request.form.get("sessions_count"))
    if not 0 <= sessions <= MAX_SESSIONS:
        return f"عدد الجلسات لازم يكون من 0 إلى {MAX_SESSIONS}."
    if sessions < card.completed:
        return f"المريض مكمّل {card.completed} جلسات، فعدد الجلسات ما يصير أقل من هذا."
    # صورة المريض إجبارية: تنلقط بكاميرا البي سي (إذا عنده صورة من قبل ما نحتاج جديدة)
    photo_raw = request.form.get("photo", "")
    photo = _jpeg_bytes(photo_raw) if photo_raw else None
    if photo_raw and photo is None:
        return "الصورة مو صالحة، صوّر المريض مرة ثانية."
    if photo is None and not patient.photo:
        return "لازم تصوّر المريض 📸 قبل حفظ الاستمارة."

    patient.name = name
    patient.occupation = request.form.get("occupation", "").strip()
    patient.phone = phone
    patient.area = request.form.get("area", "").strip()
    # نحفظ سنة الميلاد حتى العمر يبقى صحيح بالسنين الجاية
    patient.birth_year = date.today().year - int(age) if age else None

    card.day = _date(request.form.get("day"), card.day or date.today())
    card.session_price = max(_int(request.form.get("session_price")), 0)
    card.sessions_count = sessions
    chosen = set(request.form.getlist("treatments"))
    # علاجات قديمة مو موجودة بالاستمارة الجديدة (مثل الأبر الجافة) تبقى محفوظة
    kept = [t for t in card.treatment_list if t not in TREATMENTS and RENAMED.get(t) not in TREATMENTS]
    card.treatments = "\n".join([t for t in TREATMENTS if t in chosen] + kept)
    patient.ad_source = request.form.get("ad_source", "").strip()

    # الفاتورة: بند واحد = الجلسات بسعر الجلسة، وتنضاف لرصيد جلسات المريض
    inv = card.invoice
    if inv is None:
        inv = Invoice(
            paid=0, created_by=g.user.username, center_id=card.center_id,
            created_at=datetime.combine(card.day, datetime.now().time()),
        )
        card.invoice = inv
    inv.patient = patient
    inv.customer_name, inv.customer_phone = patient.name, patient.phone
    inv.customer_area, inv.ad_source = patient.area, patient.ad_source
    item = inv.items[0] if inv.items else InvoiceItem()
    item.description = "جلسات علاج"
    item.quantity, item.unit_price, item.sessions = sessions, card.session_price, sessions
    if not inv.items:
        inv.items.append(item)
    # اللي ما عنده صلاحية المبالغ ما يشوف خانة المدفوع، فما نغيّره
    if g.user.can("money"):
        _set_paid(inv, max(_int(request.form.get("paid")), 0))
    if photo is not None:
        _replace_photo(patient, photo)
    return None


def _replace_photo(patient: Patient, data: bytes) -> None:
    old = patient.photo
    patient.photo = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(4)}.jpg"
    (PATIENT_PHOTO_DIR / patient.photo).write_bytes(data)
    if old:
        (PATIENT_PHOTO_DIR / old).unlink(missing_ok=True)


@app.route("/patient-photo/<name>")
@login_required
def patient_photo(name: str):
    if not (g.user.can("card") or g.user.can("patients")):
        abort(403)
    # send_from_directory يرفض أي مسار يطلع برّه مجلد الصور
    return send_from_directory(PATIENT_PHOTO_DIR, name, mimetype="image/jpeg", max_age=86400)


def _render_card(card: TreatmentCard | None, patient: Patient | None, v: dict):
    return render_template(
        "card.html", card=card, patient=patient, v=v, treatments=TREATMENTS, max_sessions=MAX_SESSIONS,
        ad_sources=_suggestions()["ad_sources"], areas=_suggestions()["areas"],
    )


def _values(card: TreatmentCard | None, patient: Patient | None) -> dict:
    if request.method == "POST":
        f = request.form
        return {**f.to_dict(), "treatments": f.getlist("treatments")}
    return {
        "name": patient.name if patient else request.args.get("name", ""),
        "age": (patient.age or "") if patient else "",
        "occupation": patient.occupation if patient else "",
        "phone": patient.phone if patient else "",
        "area": patient.area if patient else "",
        "day": (card.day if card else date.today()).isoformat(),
        "session_price": card.session_price if card else "",
        "sessions_count": card.sessions_count if card else "",
        "paid": card.invoice.paid if card and card.invoice else "",
        "treatments": [RENAMED.get(t, t) for t in card.treatment_list] if card else [],
        "ad_source": patient.ad_source if patient else "",
        "photo": "",
    }


@app.route("/card", methods=["GET", "POST"])
@require("card")
def card_new():
    """استمارة جديدة. ?patient_id= لمراجع قديم، أو ?name= من البحث لمراجع جديد."""
    patient = db.get(Patient, _int(request.args.get("patient_id"))) if request.args.get("patient_id") else None
    if request.method == "POST":
        card = TreatmentCard(created_by=g.user.username, center_id=write_center())
        target = patient or Patient()
        error = _fill_card(card, target)
        if error:
            db.rollback()
            flash(error, "error")
            return _render_card(None, patient, _values(None, patient))
        if target.id is None:
            db.add(target)
        card.patient = target
        db.add(card)
        db.flush()
        if card.invoice.number == "" or card.invoice.number is None:
            card.invoice.number = f"{card.invoice.id:06d}"
        db.commit()
        flash(f"تم حفظ استمارة {target.name}.", "success")
        return redirect(url_for("card_view", card_id=card.id))
    return _render_card(None, patient, _values(None, patient))


@app.route("/card/<int:card_id>", methods=["GET", "POST"])
@require("card")
def card_view(card_id: int):
    card = db.scalar(
        select(TreatmentCard)
        .options(selectinload(TreatmentCard.visits), selectinload(TreatmentCard.invoice).selectinload(Invoice.items))
        .where(TreatmentCard.id == card_id)
    ) or abort(404)
    if request.method == "POST":
        error = _fill_card(card, card.patient)
        if error:
            db.rollback()
            flash(error, "error")
            return _render_card(card, card.patient, _values(card, card.patient))
        db.commit()
        flash("تم حفظ الاستمارة.", "success")
        return redirect(url_for("card_view", card_id=card.id))
    return _render_card(card, card.patient, _values(card, card.patient))


@app.route("/card/<int:card_id>/circle", methods=["POST"])
@require("card")
def card_circle(card_id: int):
    """الضغط على دائرة: الدائرة الفارغة الجاية = جلسة جديدة، وآخر دائرة ممتلئة = تلغي آخر جلسة."""
    card = db.get(TreatmentCard, card_id) or abort(404)
    if request.form.get("action") == "undo":
        if card.visits:
            db.delete(card.visits[-1])
            db.commit()
            flash("تم إلغاء آخر جلسة.", "success")
    elif card.completed < card.sessions_count:
        db.add(Visit(
            patient_id=card.patient_id,
            card_id=card.id,
            center_id=write_center(card.center_id),
            at=datetime.now().replace(microsecond=0),
            created_by=g.user.username,
        ))
        db.commit()
        flash(f"تم تسجيل الجلسة {card.completed} من {card.sessions_count}.", "success")
    return redirect(url_for("card_view", card_id=card.id))


@app.route("/card/<int:card_id>/pay", methods=["POST"])
@require("money")
def card_pay(card_id: int):
    card = db.get(TreatmentCard, card_id) or abort(404)
    amount = _int(request.form.get("amount"))
    if amount <= 0 or card.invoice is None:
        flash("اكتب مبلغ صحيح.", "error")
    else:
        _set_paid(card.invoice, card.invoice.paid + amount)
        db.commit()
        flash(f"تم تسجيل دفعة {amount:,} د.ع.", "success")
    return redirect(url_for("card_view", card_id=card.id))


@app.route("/card/<int:card_id>/delete", methods=["POST"])
@admin_required
def card_delete(card_id: int):
    card = db.get(TreatmentCard, card_id) or abort(404)
    check_center(card.center_id)
    name = card.patient.name
    for v in list(card.visits):
        db.delete(v)
    db.delete(card)
    db.commit()
    flash(f"تم حذف استمارة {name}.", "success")
    return redirect(url_for("home"))


@app.route("/find")
@require("card")
def card_find():
    """البحث بالاسم: مريض واحد = نفتح استمارته، أكثر = قائمة، ولا واحد = استمارة جديدة بالاسم."""
    q = request.args.get("q", "").strip()
    if not q:
        return redirect(url_for("card_new"))
    matches = db.scalars(
        select(Patient).options(selectinload(Patient.cards)).where(Patient.name.like(f"%{q}%")).order_by(Patient.name).limit(50)
    ).all()
    if len(matches) == 1 and matches[0].name == q:
        p = matches[0]
        return redirect(url_for("card_view", card_id=p.cards[0].id) if p.cards else url_for("card_new", patient_id=p.id))
    return render_template("card_find.html", q=q, matches=matches)


# ---------------------------------------------------------------- قائمة المتابعة

# بعد ما الاستقبال تتواصل ويا المريض، يختفي من القائمة هالمدة
FOLLOWUP_QUIET_DAYS = 3


def followup_message(name: str, left: int) -> str:
    return (
        f"مرحباً {name} 🌿\n"
        f"نفتقدك ب{STORE_NAME}! باقي إلك {left} جلسات من علاجك.\n"
        "حتى تكمّل علاجك وتحصل أحسن نتيجة، رد على هاي الرسالة ونحجزلك موعد يناسبك.\n"
        "نتمنالك الصحة والعافية 🙏"
    )


def _followup_rows(min_days: int) -> tuple[list[dict], int]:
    """المرضى اللي عدهم جلسات باقية وما إجوا من min_days يوم أو أكثر (آخر استمارة غير مكتملة لكل مريض)."""
    now = datetime.now()
    booked = set(db.scalars(
        select(Appointment.patient_id).where(Appointment.status == "booked", Appointment.start >= now)
    ))
    cards = db.scalars(scoped(
        select(TreatmentCard)
        .options(selectinload(TreatmentCard.visits), selectinload(TreatmentCard.patient), selectinload(TreatmentCard.invoice))
        .where(TreatmentCard.sessions_count > 0)
        .order_by(TreatmentCard.id.desc()),
        TreatmentCard.center_id,
    )).all()
    rows, seen, quiet = [], set(), 0
    for card in cards:
        if card.patient_id in seen or card.completed >= card.sessions_count:
            continue
        seen.add(card.patient_id)
        if card.patient_id in booked:
            continue  # عنده موعد جاي، ما يحتاج اتصال
        last = card.visits[-1].at if card.visits else datetime.combine(card.day, datetime.min.time())
        days = (now.date() - last.date()).days
        if days < min_days:
            continue
        if card.followed_up_at and card.followed_up_at > now - timedelta(days=FOLLOWUP_QUIET_DAYS):
            quiet += 1
            continue
        left = card.sessions_count - card.completed
        rows.append({
            "card": card, "patient": card.patient, "last": last, "days": days, "left": left,
            "remaining": card.invoice.remaining if card.invoice else 0,
            "wa": wa_link(card.patient.phone, followup_message(card.patient.name, left)),
        })
    rows.sort(key=lambda r: r["days"])
    return rows, quiet


@app.route("/followup")
@require("card")
def followup():
    min_days = _int(request.args.get("days")) or 7
    rows, quiet = _followup_rows(min_days)
    return render_template("followup.html", rows=rows, quiet=quiet, min_days=min_days, quiet_days=FOLLOWUP_QUIET_DAYS)


@app.route("/followup/<int:card_id>/done", methods=["POST"])
@require("card")
def followup_done(card_id: int):
    card = db.get(TreatmentCard, card_id) or abort(404)
    card.followed_up_at = datetime.now().replace(microsecond=0)
    db.commit()
    flash(f"تم: تواصلتوا ويا {card.patient.name}. يرجع للقائمة بعد {FOLLOWUP_QUIET_DAYS} أيام إذا بعده ما إجه.", "success")
    return redirect(url_for("followup", days=request.form.get("days") or None))
