"""صفحات المركز: ملفات المرضى، المواعيد، جلسات العلاج، وقائمة الخدمات."""
from datetime import date, datetime, time, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from .app import (
    _date,
    _int,
    _patient_from_form,
    _patient_options,
    _suggestions,
    admin_required,
    app,
    check_center,
    db,
    require,
    scoped,
    write_center,
)
from .models import Appointment, Center, Employee, Invoice, Patient, Service, Visit

GENDERS = ["ذكر", "أنثى"]


def _therapists() -> list[Employee]:
    return db.scalars(scoped(
        select(Employee).where(Employee.active.is_(True), Employee.is_therapist.is_(True)).order_by(Employee.name),
        Employee.center_id,
    )).all()


def _employee_or_none(value) -> Employee | None:
    emp = db.get(Employee, _int(value)) if value else None
    if emp and g.center_id and emp.center_id != g.center_id:
        return None
    return emp if emp and emp.active else None


def _with_balance():
    """تحميل كل اللي يحتاجه حساب رصيد الجلسات مرة وحدة بدل استعلام لكل مريض."""
    return (
        selectinload(Patient.invoices).selectinload(Invoice.items),
        selectinload(Patient.visits),
        selectinload(Patient.appointments),
    )


# ---------------------------------------------------------------- المرضى

@app.route("/patients")
@require("patients")
def patients():
    q = request.args.get("q", "").strip()
    stmt = select(Patient).options(*_with_balance()).order_by(Patient.id.desc())
    if q:
        like = f"%{q}%"
        conds = [Patient.name.like(like), Patient.phone.like(like)]
        if q.isdigit():
            conds.append(Patient.id == int(q))
        stmt = stmt.where(or_(*conds))
    now = datetime.now()
    rows = []
    for p in db.scalars(stmt.limit(300)):
        upcoming = [a for a in p.appointments if a.status == "booked" and a.start >= now]
        rows.append({"p": p, "last": p.visits[0].at if p.visits else None, "next": upcoming[0].start if upcoming else None})
    return render_template("patients.html", rows=rows, q=q)


def _fill_patient(p: Patient) -> str | None:
    name = request.form.get("name", "").strip()
    if not name:
        return "اسم المريض مطلوب."
    age = request.form.get("age", "").strip()
    if age and (not age.isdigit() or not 0 < int(age) < 120):
        return "العمر لازم يكون رقم صحيح."
    p.name = name
    p.phone = request.form.get("phone", "").strip()
    p.gender = request.form.get("gender", "") if request.form.get("gender") in GENDERS else ""
    # نحفظ سنة الميلاد بدل العمر حتى العمر يبقى صحيح بالسنين الجاية
    p.birth_year = date.today().year - int(age) if age else None
    p.area = request.form.get("area", "").strip()
    p.ad_source = request.form.get("ad_source", "").strip()
    p.referring_doctor = request.form.get("referring_doctor", "").strip()
    p.occupation = request.form.get("occupation", "").strip()
    p.diagnosis = request.form.get("diagnosis", "").strip()
    p.medical_history = request.form.get("medical_history", "").strip()
    p.notes = request.form.get("notes", "").strip()
    return None


def _warn_duplicate_phone(p: Patient) -> None:
    if not p.phone:
        return
    other = db.scalar(select(Patient).where(Patient.phone == p.phone, Patient.id != p.id))
    if other:
        flash(f"تنبيه: نفس رقم الهاتف موجود بملف ثاني ({other.label}). تأكد إنه مو نفس المريض.", "error")


def _patient_form(p: Patient | None):
    if request.method == "POST":
        v = request.form
    elif p:
        v = {**{k: getattr(p, k) for k in (
            "name", "phone", "gender", "area", "ad_source", "referring_doctor", "occupation", "diagnosis",
            "medical_history", "notes"
        )}, "age": p.age or ""}
    else:
        v = {}
    return render_template("patient_form.html", p=p, v=v, genders=GENDERS, **_suggestions())


@app.route("/patients/new", methods=["GET", "POST"])
@require("patients")
def patient_new():
    if request.method == "POST":
        p = Patient()
        error = _fill_patient(p)
        if error:
            flash(error, "error")
            return _patient_form(None)
        db.add(p)
        db.commit()
        _warn_duplicate_phone(p)
        flash(f"تم فتح ملف للمريض {p.name}، رقم الملف {p.file_number}.", "success")
        return redirect(url_for("patient_view", patient_id=p.id))
    return _patient_form(None)


@app.route("/patients/<int:patient_id>/edit", methods=["GET", "POST"])
@require("patients")
def patient_edit(patient_id: int):
    p = db.get(Patient, patient_id) or abort(404)
    if request.method == "POST":
        error = _fill_patient(p)
        if error:
            db.rollback()
            flash(error, "error")
            return _patient_form(p)
        db.commit()
        _warn_duplicate_phone(p)
        flash("تم حفظ ملف المريض.", "success")
        return redirect(url_for("patient_view", patient_id=p.id))
    return _patient_form(p)


@app.route("/patients/<int:patient_id>")
@require("patients")
def patient_view(patient_id: int):
    p = db.scalar(select(Patient).options(*_with_balance()).where(Patient.id == patient_id)) or abort(404)
    now = datetime.now()
    return render_template(
        "patient_view.html",
        p=p,
        upcoming=[a for a in p.appointments if a.status == "booked" and a.start >= now],
        therapists=_therapists(),
        now=now,
    )


@app.route("/patients/<int:patient_id>/visits", methods=["POST"])
@require("patients")
def visit_new(patient_id: int):
    p = db.get(Patient, patient_id) or abort(404)
    pain = request.form.get("pain_level", "").strip()
    therapist = _employee_or_none(request.form.get("therapist_id"))
    db.add(Visit(
        patient_id=p.id,
        therapist_id=therapist.id if therapist else None,
        center_id=write_center(),
        at=datetime.now().replace(microsecond=0),
        pain_level=min(max(int(pain), 0), 10) if pain.isdigit() else None,
        notes=request.form.get("notes", "").strip(),
        counts=bool(request.form.get("counts")),
        created_by=g.user.username,
    ))
    db.commit()
    db.refresh(p)
    flash("تم تسجيل الجلسة.", "success")
    _warn_balance(p)
    return redirect(url_for("patient_view", patient_id=p.id))


def _warn_balance(p: Patient) -> None:
    if p.sessions_left < 0:
        flash(f"تنبيه: {p.name} أخذ {-p.sessions_left} جلسة بدون دفع. اعمله فاتورة.", "error")
    elif p.sessions_left == 0 and p.sessions_bought:
        flash(f"تنبيه: جلسات {p.name} المدفوعة خلصت.", "error")


@app.route("/visits/<int:visit_id>/edit", methods=["POST"])
@require("patients")
def visit_edit(visit_id: int):
    v = db.get(Visit, visit_id) or abort(404)
    check_center(v.center_id)
    pain = request.form.get("pain_level", "").strip()
    v.pain_level = min(max(int(pain), 0), 10) if pain.isdigit() else None
    v.notes = request.form.get("notes", "").strip()
    therapist = _employee_or_none(request.form.get("therapist_id"))
    v.therapist_id = therapist.id if therapist else None
    db.commit()
    flash("تم حفظ ملاحظات الجلسة.", "success")
    return redirect(url_for("patient_view", patient_id=v.patient_id) + "#visits")


@app.route("/visits/<int:visit_id>/delete", methods=["POST"])
@admin_required
def visit_delete(visit_id: int):
    v = db.get(Visit, visit_id) or abort(404)
    check_center(v.center_id)
    if v.appointment_id:
        appt = db.get(Appointment, v.appointment_id)
        if appt and appt.status == "done":
            appt.status = "booked"
    db.delete(v)
    db.commit()
    flash("تم حذف الجلسة ورجعت لرصيد المريض.", "success")
    return redirect(url_for("patient_view", patient_id=v.patient_id) + "#visits")


# ---------------------------------------------------------------- المواعيد

@app.route("/appointments")
@require("appointments")
def appointments():
    day = _date(request.args.get("day"), date.today())
    therapist_id = _int(request.args.get("therapist"))
    start = datetime.combine(day, time.min)
    stmt = scoped(
        select(Appointment)
        .options(selectinload(Appointment.patient).options(*_with_balance()), selectinload(Appointment.therapist))
        .where(Appointment.start >= start, Appointment.start < start + timedelta(days=1))
        .order_by(Appointment.start),
        Appointment.center_id,
    )
    if therapist_id:
        stmt = stmt.where(Appointment.therapist_id == therapist_id)
    appts = db.scalars(stmt).all()
    counts = {s: sum(1 for a in appts if a.status == s) for s in Appointment.STATUS_LABELS}
    return render_template(
        "appointments.html",
        day=day,
        appts=appts,
        counts=counts,
        therapists=_therapists(),
        therapist_id=therapist_id,
        prev_day=day - timedelta(days=1),
        next_day=day + timedelta(days=1),
    )


def _conflicts(appt: Appointment) -> list[str]:
    """تنبيهات (مو منع): المعالج عنده موعد بنفس الوقت، أو المريض محجوز بنفس اليوم."""
    day_start = datetime.combine(appt.start.date(), time.min)
    same_day = db.scalars(
        select(Appointment).where(
            Appointment.start >= day_start,
            Appointment.start < day_start + timedelta(days=1),
            Appointment.status == "booked",
            Appointment.id != (appt.id or 0),
            Appointment.center_id == appt.center_id,
        )
    ).all()
    warnings = []
    for other in same_day:
        overlaps = other.start < appt.end and appt.start < other.end
        if appt.therapist_id and other.therapist_id == appt.therapist_id and overlaps:
            warnings.append(f"المعالج عنده موعد ثاني الساعة {other.start:%H:%M} ({other.patient.name}).")
        if other.patient_id == appt.patient_id:
            warnings.append(f"المريض محجوز بنفس اليوم الساعة {other.start:%H:%M}.")
    return warnings


def _appointment_form(appt: Appointment | None):
    if request.method == "POST":
        v = request.form
    elif appt:
        v = {
            "patient": appt.patient.label,
            "day": appt.start.date().isoformat(),
            "time": appt.start.strftime("%H:%M"),
            "duration": appt.duration,
            "therapist_id": appt.therapist_id or "",
            "notes": appt.notes,
        }
    else:
        patient = db.get(Patient, _int(request.args.get("patient_id"))) if request.args.get("patient_id") else None
        v = {
            "patient": patient.label if patient else "",
            "day": request.args.get("day") or date.today().isoformat(),
            "duration": 45,
            "repeat": 1,
            "every": 2,
        }
    return render_template(
        "appointment_form.html", appt=appt, v=v, patients=_patient_options(), therapists=_therapists()
    )


def _read_appointment_fields() -> tuple[dict | None, str | None]:
    patient = _patient_from_form()
    if not patient:
        return None, "اختار المريض من القائمة (إذا جديد افتحله ملف أول)."
    day = _date(request.form.get("day"))
    try:
        at = datetime.strptime(request.form.get("time", ""), "%H:%M").time()
    except ValueError:
        at = None
    if not day or not at:
        return None, "حدد التاريخ والوقت."
    therapist = _employee_or_none(request.form.get("therapist_id"))
    return {
        "patient_id": patient.id,
        "start": datetime.combine(day, at),
        "duration": min(max(_int(request.form.get("duration"), 45), 5), 480),
        "therapist_id": therapist.id if therapist else None,
        "notes": request.form.get("notes", "").strip(),
    }, None


@app.route("/appointments/new", methods=["GET", "POST"])
@require("appointments")
def appointment_new():
    if request.method == "POST":
        fields, error = _read_appointment_fields()
        if error:
            flash(error, "error")
            return _appointment_form(None)
        center_id = write_center()
        # حجز عدة مواعيد مرة وحدة (مثلاً 10 جلسات، كل يومين)
        repeat = min(max(_int(request.form.get("repeat"), 1), 1), 30)
        every = min(max(_int(request.form.get("every"), 1), 1), 30)
        created = []
        for n in range(repeat):
            appt = Appointment(
                **{**fields, "start": fields["start"] + timedelta(days=n * every)},
                created_by=g.user.username, center_id=center_id,
            )
            db.add(appt)
            db.flush()
            db.refresh(appt)
            for w in _conflicts(appt):
                flash(f"{appt.start:%Y-%m-%d}: {w}", "error")
            created.append(appt)
        db.commit()
        first = created[0]
        flash(
            f"تم حجز موعد {first.patient.name} يوم {first.start:%Y-%m-%d} الساعة {first.start:%H:%M}"
            + (f" و{len(created) - 1} مواعيد بعده." if len(created) > 1 else "."),
            "success",
        )
        return redirect(url_for("appointments", day=first.start.date().isoformat()))
    return _appointment_form(None)


@app.route("/appointments/<int:appt_id>/edit", methods=["GET", "POST"])
@require("appointments")
def appointment_edit(appt_id: int):
    appt = db.get(Appointment, appt_id) or abort(404)
    check_center(appt.center_id)
    if request.method == "POST":
        fields, error = _read_appointment_fields()
        if error:
            flash(error, "error")
            return _appointment_form(appt)
        for k, val in fields.items():
            setattr(appt, k, val)
        db.flush()
        db.refresh(appt)
        for w in _conflicts(appt):
            flash(w, "error")
        db.commit()
        flash("تم تعديل الموعد.", "success")
        return redirect(url_for("appointments", day=appt.start.date().isoformat()))
    return _appointment_form(appt)


@app.route("/appointments/<int:appt_id>/status", methods=["POST"])
@require("appointments")
def appointment_status(appt_id: int):
    """حضر = تنسجل جلسة وتنخصم من رصيده. أي حالة ثانية تلغي الجلسة إذا كانت مسجلة."""
    appt = db.get(Appointment, appt_id) or abort(404)
    check_center(appt.center_id)
    status = request.form.get("status")
    if status not in Appointment.STATUS_LABELS:
        abort(400)
    visit = db.scalar(select(Visit).where(Visit.appointment_id == appt.id))
    if status == "done" and visit is None:
        now = datetime.now().replace(microsecond=0)
        from .cards import open_card_for  # استيراد هنا لأن cards يستورد من clinic

        card = open_card_for(appt.patient_id)
        db.add(Visit(
            patient_id=appt.patient_id,
            therapist_id=appt.therapist_id,
            appointment_id=appt.id,
            center_id=appt.center_id,
            card_id=card.id if card else None,
            at=now if appt.start.date() == now.date() else appt.start,
            created_by=g.user.username,
        ))
    elif status != "done" and visit is not None:
        db.delete(visit)
    appt.status = status
    db.commit()
    p = db.get(Patient, appt.patient_id)
    db.refresh(p)
    flash(f"{p.name}: {appt.status_label}.", "success")
    if status == "done":
        _warn_balance(p)
    back = request.form.get("back", "")
    return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("appointments", day=appt.start.date().isoformat()))


# ---------------------------------------------------------------- الخدمات

@app.route("/services", methods=["GET", "POST"])
@require("services")
def services():
    if request.method == "POST":
        if not g.user.is_owner and len(db.scalars(select(Center.id)).all()) > 1:
            # الأسعار مشتركة بين كل المراكز، فالمالكين بس يغيّرونها
            flash("الخدمات والأسعار مشتركة بين المراكز، يغيّرها المالك بس.", "error")
            return redirect(url_for("services"))
        service_id = _int(request.form.get("service_id"))
        s = db.get(Service, service_id) if service_id else Service()
        name = request.form.get("name", "").strip()
        if not name:
            flash("اسم الخدمة مطلوب.", "error")
            return redirect(url_for("services"))
        clash = db.scalar(select(Service).where(Service.name == name, Service.id != (s.id or 0)))
        if clash:
            flash("أكو خدمة بنفس الاسم.", "error")
            return redirect(url_for("services"))
        s.name = name
        s.price = max(_int(request.form.get("price")), 0)
        s.sessions = max(_int(request.form.get("sessions")), 0)
        if not s.id:
            db.add(s)
        db.commit()
        flash(f"تم حفظ الخدمة: {s.name}.", "success")
        return redirect(url_for("services"))
    return render_template("services.html", services=db.scalars(select(Service).order_by(Service.active.desc(), Service.name)).all())


@app.route("/services/<int:service_id>/toggle", methods=["POST"])
@require("services")
def service_toggle(service_id: int):
    if not g.user.is_owner and len(db.scalars(select(Center.id)).all()) > 1:
        flash("الخدمات والأسعار مشتركة بين المراكز، يغيّرها المالك بس.", "error")
        return redirect(url_for("services"))
    s = db.get(Service, service_id) or abort(404)
    s.active = not s.active
    db.commit()
    flash(f"{s.name}: {'تم تفعيلها' if s.active else 'تم إخفاؤها من الفواتير'}.", "success")
    return redirect(url_for("services"))
