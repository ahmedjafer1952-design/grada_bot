"""تقرير الدخل بملف PDF (بألوان المركز وخط ثمانية): يندز من البوت ويتحمّل من صفحة الدخل."""
import io
import os
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

import pymupdf as fitz
from sqlalchemy import func, select

from flask import Response, g, request

from .app import DATA_DIR, _collected, _date, _patient_money_rows, _spent, app, db, require
from .models import Center, Expense, TreatmentCard, Visit

FONT_DIR = Path(__file__).resolve().parent / "static" / "fonts"
# على السيرفر الخط ينحط هنا (مو بمجلد static) حتى ما ينعرض للتحميل من الموقع
PRIVATE_FONT_DIR = DATA_DIR / "fonts"
WINDOWS_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]

CSS = """
* { font-family: thm; }
/* بالـ RTL، MuPDF يعتبر text-align: right = نهاية السطر (يعني اليسار)، فنخلي المحاذاة الافتراضية (يمين) */
body { direction: rtl; font-size: 10.5pt; color: #15161a; }
.h1 { font-size: 19pt; font-weight: bold; color: #15161a; }
.sub { color: #6a6f7b; font-size: 10pt; margin: 2pt 0 8pt; }
.brand { font-size: 12pt; font-weight: bold; color: #428A7E; margin: 0; }
table { width: 100%; border-collapse: collapse; }
th { color: white; padding: 4pt 5pt; font-weight: bold; font-size: 9.5pt; }
td { padding: 3.5pt 5pt; border-bottom: 1px solid #e6e3ea; font-size: 9.8pt; }
tr.total td { font-weight: bold; background-color: #f6f5f9; }
.k td { border: none; padding: 7pt 8pt; }
.k .lbl { color: #6a6f7b; font-size: 9pt; }
.k .val { font-size: 14pt; font-weight: bold; }
.red { color: #962F2A; } .green { color: #428A7E; }
.muted { color: #6a6f7b; }
"""


def _font_bytes(weight: str) -> bytes | None:
    """خط ثمانية من مجلد الخطوط (otf، أو woff2 بعد تحويله)، وإلا خط عربي من الوندوز."""
    # من مجلد الخطوط، أو إذا الخط منصّب على الوندوز (لكل المستخدمين أو للمستخدم الحالي)
    user_fonts = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
    for folder in (PRIVATE_FONT_DIR, FONT_DIR, WINDOWS_FONTS, user_fonts):
        otf = folder / f"thmanyahsans-{weight}.otf"
        if otf.is_file():
            return otf.read_bytes()
    woff2 = next((f for f in (PRIVATE_FONT_DIR / f"thmanyahsans-{weight}.woff2", FONT_DIR / f"thmanyahsans-{weight}.woff2") if f.exists()), None)
    if woff2:
        try:
            from fontTools.ttLib import TTFont

            font = TTFont(str(woff2))
            font.flavor = None
            buf = io.BytesIO()
            font.save(buf)
            return buf.getvalue()
        except Exception:  # fontTools أو brotli مو منصّبة
            pass
    win = WINDOWS_FONTS / ("tahomabd.ttf" if weight == "Bold" else "tahoma.ttf")
    return win.read_bytes() if win.exists() else None


def _archive() -> tuple[fitz.Archive, str]:
    arch = fitz.Archive()
    css = ""
    for weight, css_weight in (("Regular", "normal"), ("Bold", "bold")):
        data = _font_bytes(weight)
        if data:
            arch.add(data, f"thm-{weight}.otf")
            css += f"@font-face {{ font-family: thm; font-weight: {css_weight}; src: url(thm-{weight}.otf); }}\n"
    # إذا ماكو أي خط، MuPDF يستخدم خط عربي داخلي
    return arch, css


def _money(v: int) -> str:
    return f"{int(v or 0):,} د.ع"


def _heading(text: str, color: str, size: str = "13pt") -> str:
    return f'<table><tr><td style="border:none;padding:12pt 0 4pt"><span style="color:{color};font-size:{size};font-weight:bold">{escape(text)}</span></td></tr></table>'


def _table(headers: list[tuple[str, bool]], rows: list[list[str]], color: str, total: list[str] | None = None) -> str:
    """جدول من اليمين لليسار: MuPDF ما يقلب الأعمدة لحاله، فنكتبها بالمقلوب.
    headers = [(العنوان، رقم؟)] بالترتيب من اليمين."""
    def row(cells: list[str], tag: str, cls: str = "") -> str:
        out = "".join(
            f'<{tag} class="{"n" if headers[i][1] else ""}"{f' style="background-color:{color}"' if tag == "th" else ""}>{c}</{tag}>'
            for i, c in reversed(list(enumerate(cells)))
        )
        return f'<tr class="{cls}">{out}</tr>'

    html = "<table>" + row([escape(h) for h, _ in headers], "th")
    html += "".join(row(r, "td") for r in rows)
    if total:
        html += row(total, "td", "total")
    return html + "</table>"


def _only(stmt, column, center_id):
    return stmt.where(column == center_id) if center_id else stmt


def build_report(first: date, last: date, title: str, center_id: int | None = None) -> bytes:
    """center_id = مركز واحد؛ فارغ = كل المراكز (ويا جدول لكل مركز)."""
    start = datetime.combine(first, datetime.min.time())
    end = datetime.combine(last + timedelta(days=1), datetime.min.time())
    collected = _collected(start, end, center_id)
    spent = _spent(first, last, center_id)
    net = collected - spent
    visits = db.scalars(_only(select(Visit).where(Visit.at >= start, Visit.at < end), Visit.center_id, center_id)).all()
    new_cards = db.scalar(_only(
        select(func.count(TreatmentCard.id)).where(TreatmentCard.created_at >= start, TreatmentCard.created_at < end),
        TreatmentCard.center_id, center_id,
    ))
    patients = _patient_money_rows(start, end, center_id)
    sessions_in_period: dict[int, int] = {}
    for v in visits:
        sessions_in_period[v.patient_id] = sessions_in_period.get(v.patient_id, 0) + 1
    expenses = db.scalars(_only(
        select(Expense).where(Expense.day >= first, Expense.day <= last).order_by(Expense.day, Expense.id),
        Expense.center_id, center_id,
    )).all()
    center = db.get(Center, center_id) if center_id else None
    all_centers = db.scalars(select(Center).where(Center.active.is_(True)).order_by(Center.id)).all()
    multi = len(all_centers) > 1
    if center:
        title = f"{title} — {center.name}"
    elif multi:
        title = f"{title} — كل المراكز"

    period = first.strftime("%Y/%m/%d") if first == last else f"من {first:%Y/%m/%d} لحد {last:%Y/%m/%d}"
    stripe = "".join(
        f'<td style="background-color:{c};height:5pt;padding:0"></td>'
        for c in ("#4C62A8", "#428A7E", "#604E90", "#BA723C", "#962F2A")
    )
    # MuPDF يحاذي لليمين بس النص المباشر داخل خلية جدول، فالعناوين spans داخل خلية
    html = f"""
    <table><tr><td style="border:none;padding:0">
      <span class="brand">الأمير — للطب البديل</span><br>
      <span class="h1">{escape(title)}</span><br>
      <span class="sub">{period} · أُصدر {datetime.now():%Y/%m/%d %H:%M}</span>
    </td></tr></table>
    <table><tr>{stripe}</tr></table>
    <table class="k">
      <tr>
        <td style="background-color:#E8F0F0"><span class="lbl">الصافي</span><br><span class="val {'green' if net >= 0 else 'red'}">{_money(net)}</span></td>
        <td style="background-color:#F2E8E8"><span class="lbl">الصرفيات (الفواتير)</span><br><span class="val">{_money(spent)}</span></td>
        <td style="background-color:#ECECF4"><span class="lbl">الدخل (المقبوض)</span><br><span class="val">{_money(collected)}</span></td>
      </tr>
      <tr>
        <td style="background-color:#F8F0E8"><span class="lbl">استمارات جديدة</span><br><span class="val">{new_cards}</span></td>
        <td style="background-color:#F8F0E8"><span class="lbl">الجلسات</span><br><span class="val">{len(visits)}</span></td>
        <td style="background-color:#F8F0E8"><span class="lbl">المراجعين</span><br><span class="val">{len(patients)}</span></td>
      </tr>
    </table>
    """

    if multi and not center:
        rows, tot = [], [0, 0, 0, 0]
        for c in all_centers:
            inc, exp = _collected(start, end, c.id), _spent(first, last, c.id)
            n = sum(1 for v in visits if v.center_id == c.id)
            rows.append([escape(c.name), str(n), _money(inc), _money(exp), _money(inc - exp)])
            tot = [tot[0] + n, tot[1] + inc, tot[2] + exp, tot[3] + inc - exp]
        html += _heading("حسب المركز", "#604E90")
        html += _table(
            [("المركز", False), ("الجلسات", True), ("الدخل", True), ("الصرفيات", True), ("الصافي", True)],
            rows, "#604E90", ["المجموع", str(tot[0]), _money(tot[1]), _money(tot[2]), _money(tot[3])],
        )

    if first != last:
        rows, d = [], first
        totals = [0, 0, 0, 0, 0]
        while d <= last:
            s, e = datetime.combine(d, datetime.min.time()), datetime.combine(d + timedelta(days=1), datetime.min.time())
            day_visits = [v for v in visits if s <= v.at < e]
            inc, exp = _collected(s, e, center_id), _spent(d, d, center_id)
            people = len({v.patient_id for v in day_visits})
            if inc or exp or day_visits:
                rows.append([f"{DAYS[d.weekday()]} {d:%m/%d}", str(people), str(len(day_visits)), _money(inc), _money(exp), _money(inc - exp)])
                totals = [totals[0] + people, totals[1] + len(day_visits), totals[2] + inc, totals[3] + exp, totals[4] + inc - exp]
            d += timedelta(days=1)
        html += _heading("كل يوم", "#4C62A8")
        html += _table(
            [("اليوم", False), ("المراجعين", True), ("الجلسات", True), ("الدخل", True), ("الصرفيات", True), ("الصافي", True)],
            rows, "#4C62A8",
            ["المجموع", str(totals[0]), str(totals[1]), _money(totals[2]), _money(totals[3]), _money(totals[4])],
        ) if rows else "<table><tr><td style='border:none' class='muted'>ما أكو حركة بهاي الفترة.</td></tr></table>"

    html += _heading("المراجعين", "#428A7E")
    if patients:
        rows = []
        for r in patients:
            pid = r["patient"].id if r["patient"] else None
            rows.append([
                escape(r["name"]),
                str(sessions_in_period.get(pid, 0)),
                f"{r['sessions_done']} من {r['sessions_total']}",
                _money(r["paid_period"]),
                _money(r["paid_total"]),
                f"<span class='red'>{_money(r['remaining'])}</span>" if r["remaining"] else "<span class='green'>مدفوع كامل</span>",
            ])
        html += _table(
            [("المريض", False), ("جلسات الفترة", True), ("المكتملة من الكلية", True), ("دفع بالفترة", True), ("مجموع اللي دافعه", True), ("المتبقي عليه", True)],
            rows, "#428A7E",
            [f"{len(patients)} مراجع", str(len(visits)), "", _money(sum(r["paid_period"] for r in patients)),
             _money(sum(r["paid_total"] for r in patients)), _money(sum(r["remaining"] for r in patients))],
        )
    else:
        html += "<table><tr><td style='border:none' class='muted'>ما أكو مراجعين دفعوا أو أخذوا جلسات بهاي الفترة.</td></tr></table>"

    html += _heading("الصرفيات (الفواتير)", "#962F2A")
    if expenses:
        who = (lambda e: f"{escape(e.created_by)} · {escape(e.center.name)}") if multi and not center else (lambda e: escape(e.created_by))
        html += _table(
            [("التاريخ", False), ("النوع", False), ("شنو صرفت", False), ("سجّلها", False), ("المبلغ", True)],
            [[f"{e.day:%m/%d}", escape(e.category), escape(e.description or "—"), who(e), _money(e.amount)] for e in expenses],
            "#962F2A",
            ["المجموع", "", "", "", _money(spent)],
        )
        by_cat: dict[str, int] = {}
        for e in expenses:
            by_cat[e.category] = by_cat.get(e.category, 0) + e.amount
        html += _heading("حسب النوع", "#BA723C", "11pt")
        html += _table(
            [("النوع", False), ("المبلغ", True), ("النسبة", True)],
            [[escape(k), _money(v), f"{round(v * 100 / spent)}%" if spent else "—"] for k, v in sorted(by_cat.items(), key=lambda x: -x[1])],
            "#BA723C",
        )
    else:
        html += "<table><tr><td style='border:none' class='muted'>ما أكو صرفيات بهاي الفترة.</td></tr></table>"

    arch, font_css = _archive()
    story = fitz.Story(html=f"<body>{html}</body>", user_css=font_css + CSS, archive=arch)
    out = io.BytesIO()
    writer = fitz.DocumentWriter(out)
    page = fitz.paper_rect("a4")
    more = True
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(page + (34, 34, -34, -40))
        story.draw(dev)
        writer.end_page()
    writer.close()
    return out.getvalue()


def report_for(kind: str, today: date | None = None, center_id: int | None = None) -> tuple[bytes, str, str]:
    """kind = today / yesterday / month. يرجع (الملف، اسم الملف، العنوان)."""
    today = today or date.today()
    center = db.get(Center, center_id) if center_id else None
    tag = f"-{center.name}" if center else ""
    label = f" — {center.name}" if center else ""
    if kind == "yesterday":
        d = today - timedelta(days=1)
        return build_report(d, d, "تقرير أمس", center_id), f"تقرير{tag}-{d:%Y-%m-%d}.pdf", "تقرير أمس" + label
    if kind == "month":
        first = today.replace(day=1)
        return (build_report(first, today, "تقرير هذا الشهر", center_id), f"تقرير-شهر{tag}-{today:%Y-%m}.pdf",
                "تقرير هذا الشهر" + label)
    return build_report(today, today, "تقرير اليوم", center_id), f"تقرير{tag}-{today:%Y-%m-%d}.pdf", "تقرير اليوم" + label


@app.route("/reports/income.pdf")
@require("reports")
def income_pdf():
    """تحميل التقرير من صفحة الدخل: ?day=YYYY-MM-DD ليوم واحد، أو ?month=YYYY-MM للشهر."""
    day = _date(request.args.get("day"))
    if day:
        data, filename = build_report(day, day, f"تقرير يوم {day:%Y/%m/%d}", g.center_id), f"تقرير-{day:%Y-%m-%d}.pdf"
    else:
        try:
            first = datetime.strptime(request.args.get("month", ""), "%Y-%m").date()
        except ValueError:
            first = date.today().replace(day=1)
        nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        last = min(nxt - timedelta(days=1), date.today())
        data, filename = build_report(first, last, f"تقرير شهر {first:%Y/%m}", g.center_id), f"تقرير-شهر-{first:%Y-%m}.pdf"
    from urllib.parse import quote

    return Response(data, mimetype="application/pdf", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    })
