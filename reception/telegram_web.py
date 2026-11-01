"""صفحات النظام الخاصة ببوت التليكرام: شاشة كود QR للحضور، وروابط ربط الحسابات."""
import io
import re

import qrcode
import qrcode.image.svg
from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from . import telegram_core as core
from .app import admin_required, app, db, require
from .models import Employee, User


def _qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    # نخلي الكود يتمدد على عرض المكان اللي بيه بدل حجمه الثابت بالملم
    svg = buf.getvalue().decode()
    return re.sub(r'<svg width="[^"]*" height="[^"]*"', '<svg width="100%" height="100%"', svg, count=1)


@app.route("/attendance/qr")
def attendance_qr():
    """تنفتح على شاشة البي سي: الموظف يصوّر الكود بتلفونه فينفتح البوت ويسجّل حضوره."""
    return render_template("telegram_qr.html", ready=bool(core.bot_username()))


@app.route("/attendance/qr.svg")
def attendance_qr_svg():
    link = core.start_link("att_" + core.attendance_code())
    if not link:
        abort(404)
    resp = Response(_qr_svg(link), mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Seconds-Left"] = str(core.seconds_left())
    return resp


def _link_page(title: str, who: str, kind: str, target_id: int, back: str):
    if not core.bot_username():
        flash("البوت مو شغّال بعد. شغّله أول (شوف الدليل)، وبعدين ارجع لهاي الصفحة.", "error")
        return redirect(back)
    link = core.start_link("link_" + core.create_link_token(kind, target_id))
    return render_template("telegram_link.html", title=title, who=who, link=link, svg=_qr_svg(link), back=back)


@app.route("/employees/<int:emp_id>/telegram", methods=["GET", "POST"])
@require("employees")
def employee_telegram(emp_id: int):
    emp = db.get(Employee, emp_id) or abort(404)
    if request.method == "POST":
        emp.telegram_id = ""
        db.commit()
        flash(f"تم فك ربط تليكرام {emp.name}.", "success")
        return redirect(url_for("employees"))
    return _link_page(f"ربط تليكرام {emp.name}", emp.name, "employee", emp.id, url_for("employees"))


@app.route("/users/telegram", methods=["GET", "POST"])
@admin_required
def admin_telegram():
    if request.method == "POST":
        g.user.telegram_id = ""
        db.commit()
        flash("تم فك ربط تليكرامك. ما راح توصلك تقارير.", "success")
        return redirect(url_for("users"))
    return _link_page("ربط تليكرامي (للتقارير)", g.user.username, "admin", g.user.id, url_for("users"))


@app.route("/users/<int:user_id>/telegram", methods=["GET", "POST"])
@admin_required
def user_telegram(user_id: int):
    """ربط تليكرام أي مدير (مو بس الحساب الحالي)، حتى توصل التقارير لكل المدراء."""
    u = db.get(User, user_id) or abort(404)
    if not u.is_admin:
        flash("التقارير توصل للمدراء بس. خلّي الحساب مدير أول.", "error")
        return redirect(url_for("users"))
    if request.method == "POST":
        u.telegram_id = ""
        db.commit()
        flash(f"تم فك ربط تليكرام {u.username}.", "success")
        return redirect(url_for("users"))
    return _link_page(f"ربط تليكرام {u.username} (للتقارير)", u.username, "admin", u.id, url_for("users"))
