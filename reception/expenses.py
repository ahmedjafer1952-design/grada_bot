"""الفواتير (صرفيات المركز): كل صرفية تنخصم من الدخل."""
from datetime import date

from flask import abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from .app import _date, _int, admin_required, app, check_center, db, require, scoped, write_center
from .models import Expense

DEFAULT_CATEGORIES = [
    "إيجار", "رواتب", "كهرباء ومولدة", "مواد ومستلزمات طبية", "صيانة وأجهزة", "إعلانات", "ضيافة ونظافة", "أخرى",
]


def _categories() -> list[str]:
    used = [c for c in db.scalars(select(Expense.category).distinct()) if c]
    return DEFAULT_CATEGORIES + sorted(set(used) - set(DEFAULT_CATEGORIES))


def _fill(e: Expense) -> str | None:
    category = request.form.get("category", "").strip()
    amount = _int(request.form.get("amount"))
    if not category:
        return "اختار نوع الفاتورة."
    if amount <= 0:
        return "اكتب المبلغ."
    e.day = _date(request.form.get("day"), date.today())
    e.category = category
    e.description = request.form.get("description", "").strip()
    e.amount = amount
    return None


@app.route("/expenses", methods=["GET", "POST"])
@require("expenses")
def expenses():
    """أي واحد عنده الصلاحية يسجّل ويشوف فواتير اليوم؛ صلاحية التقارير تشوف أي فترة ومجموع كل نوع."""
    if request.method == "POST":
        e = Expense(created_by=g.user.username, center_id=write_center())
        error = _fill(e)
        if error:
            flash(error, "error")
        else:
            db.add(e)
            db.commit()
            flash(f"تم تسجيل فاتورة {e.category}: {e.amount:,} د.ع.", "success")
        return redirect(url_for("expenses", **{k: v for k, v in request.args.items()}))

    today = date.today()
    if g.user.can("reports"):
        date_from = _date(request.args.get("from"), today.replace(day=1))
        date_to = _date(request.args.get("to"), today)
    else:
        date_from = date_to = today
    category = request.args.get("category", "").strip()
    stmt = scoped(
        select(Expense)
        .where(Expense.day >= date_from, Expense.day <= date_to)
        .order_by(Expense.day.desc(), Expense.id.desc()),
        Expense.center_id,
    )
    if category:
        stmt = stmt.where(Expense.category == category)
    rows = db.scalars(stmt).all()
    by_category: dict[str, int] = {}
    for e in rows:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount
    return render_template(
        "expenses.html",
        rows=rows,
        total=sum(e.amount for e in rows),
        by_category=sorted(by_category.items(), key=lambda x: -x[1]),
        categories=_categories(),
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
        category=category,
    )


@app.route("/expenses/<int:expense_id>/edit", methods=["GET", "POST"])
@admin_required
def expense_edit(expense_id: int):
    e = db.get(Expense, expense_id) or abort(404)
    check_center(e.center_id)
    if request.method == "POST":
        error = _fill(e)
        if error:
            db.rollback()
            flash(error, "error")
        else:
            db.commit()
            flash("تم تعديل الفاتورة.", "success")
            return redirect(url_for("expenses", **{"from": e.day.isoformat(), "to": e.day.isoformat()}))
    return render_template("expense_form.html", e=e, categories=_categories())


@app.route("/expenses/<int:expense_id>/delete", methods=["POST"])
@admin_required
def expense_delete(expense_id: int):
    e = db.get(Expense, expense_id) or abort(404)
    check_center(e.center_id)
    db.delete(e)
    db.commit()
    flash(f"تم حذف فاتورة {e.category} ({e.amount:,} د.ع).", "success")
    return redirect(url_for("expenses"))
