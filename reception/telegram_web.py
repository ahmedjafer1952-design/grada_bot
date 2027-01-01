"""صفحات النظام الخاصة ببوت التليكرام: روابط ربط حسابات المدراء للتقارير."""
import io
import re

import qrcode
import qrcode.image.svg
from flask import abort, flash, g, redirect, render_template, request, url_for

from . import telegram_core as core
from .app import admin_required, app, db, owner_required
from .models import User


def _qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    # نخلي الكود يتمدد على عرض المكان اللي بيه بدل حجمه الثابت بالملم
    svg = buf.getvalue().decode()
    return re.sub(r'<svg width="[^"]*" height="[^"]*"', '<svg width="100%" height="100%"', svg, count=1)


@app.route("/attendance/qr")
def attendance_qr():
    # الحضور صار من كاميرا البي سي، فالرابط القديم يودّي لشاشة الحضور
    return redirect(url_for("checkin"))


def _link_page(title: str, who: str, kind: str, target_id: int, back: str):
    if not core.bot_username():
        flash("البوت مو شغّال بعد. شغّله أول (شوف الدليل)، وبعدين ارجع لهاي الصفحة.", "error")
        return redirect(back)
    link = core.start_link("link_" + core.create_link_token(kind, target_id))
    return render_template("telegram_link.html", title=title, who=who, link=link, svg=_qr_svg(link), back=back)


@app.route("/users/telegram", methods=["GET", "POST"])
@admin_required
def admin_telegram():
    back = url_for("users") if g.user.is_owner else url_for("home")
    if request.method == "POST":
        g.user.telegram_id = ""
        db.commit()
        flash("تم فك ربط تليكرامك. ما راح توصلك تقارير.", "success")
        return redirect(back)
    return _link_page("ربط تليكرامي (للتقارير)", g.user.username, "admin", g.user.id, back)


@app.route("/users/<int:user_id>/telegram", methods=["GET", "POST"])
@owner_required
def user_telegram(user_id: int):
    """ربط تليكرام أي مدير (مو بس الحساب الحالي)، حتى توصل التقارير لكل المدراء."""
    u = db.get(User, user_id) or abort(404)
    if not u.is_admin:
        flash("البوت للمالكين ومسؤولين المراكز بس. غيّر نوع الحساب أول.", "error")
        return redirect(url_for("users"))
    if request.method == "POST":
        u.telegram_id = ""
        db.commit()
        flash(f"تم فك ربط تليكرام {u.username}.", "success")
        return redirect(url_for("users"))
    return _link_page(f"ربط تليكرام {u.username} (للتقارير)", u.username, "admin", u.id, url_for("users"))
