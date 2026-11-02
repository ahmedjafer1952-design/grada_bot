"""استمارة المراجع: نفس الورقة الورقية للمركز، وهي الشاشة الرئيسية للرسبشن."""
import secrets
from datetime import date, datetime

from flask import abort, flash, g, redirect, render_template, request, send_from_directory, url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .app import (
    PATIENT_PHOTO_DIR, _date, _int, _jpeg_bytes, _set_paid, _suggestions, admin_required, app, db, login_required, require,
)
from .models import Invoice, InvoiceItem, Patient, TreatmentCard, Visit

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
        inv = Invoice(paid=0, created_by=g.user.username, created_at=datetime.combine(card.day, datetime.now().time()))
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
        ad_sources=_suggestions()["ad_sources"],
    )


def _values(card: TreatmentCard | None, patient: Patient | None) -> dict:
    if request.method == "POST":
        f = request.form
        return {**f.to_dict(), "treatments": f.getlist("treatments")}
    return {
        "name": patient.name if patient else request.args.get("name", ""),
        "age": (patient.age or "") if patient else "",
        "occupation": patient.occupation if patient else "",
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
        card = TreatmentCard(created_by=g.user.username)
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
