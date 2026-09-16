"""تصدير الطلبات إلى ملف Excel أو CSV. يُستخدم من scripts/export_orders.py أو من أمر /export."""
import csv
from datetime import datetime

from openpyxl import Workbook
from sqlalchemy.orm import Session

from config import settings
from ..db import crud

HEADERS = [
    "رقم الطلب", "الحالة", "تاريخ الإنشاء", "تاريخ التأكيد",
    "آيدي تليكرام", "يوزر تليكرام",
    "الاسم", "الهاتف", "المحافظة", "المنطقة", "أقرب نقطة دالة", "العنوان التفصيلي", "ملاحظات العنوان",
    "الأجوبة (كل الحقول)",
]


def _order_row(session: Session, order) -> list:
    address = crud.get_address(session, order)
    answers = crud.get_answers(session, order)
    answers_str = " | ".join(
        f"{a.field_label}: {a.value_text or ('صورة مرفقة' if a.photo_file_id else '-')}"
        for a in answers
    )
    return [
        order.order_number,
        order.status,
        order.created_at.strftime("%Y-%m-%d %H:%M") if order.created_at else "",
        order.confirmed_at.strftime("%Y-%m-%d %H:%M") if order.confirmed_at else "",
        order.user.telegram_id if order.user else "",
        order.user.username if order.user else "",
        address.full_name if address else "",
        address.phone if address else "",
        address.governorate if address else "",
        address.area if address else "",
        address.nearest_landmark if address else "",
        address.detailed_address if address else "",
        address.notes if address else "",
        answers_str,
    ]


def export_to_csv(session: Session, filename: str | None = None) -> str:
    filename = filename or f"orders_{datetime.now():%Y%m%d_%H%M%S}.csv"
    path = settings.EXPORTS_DIR / filename
    orders = crud.list_all_orders(session)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(HEADERS)
        for order in orders:
            writer.writerow(_order_row(session, order))
    return str(path)


def export_to_excel(session: Session, filename: str | None = None) -> str:
    filename = filename or f"orders_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    path = settings.EXPORTS_DIR / filename
    orders = crud.list_all_orders(session)

    wb = Workbook()
    ws = wb.active
    ws.title = "الطلبات"
    ws.append(HEADERS)
    for order in orders:
        ws.append(_order_row(session, order))

    for column_cells in ws.columns:
        length = max(len(str(cell.value)) if cell.value else 0 for cell in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(length + 2, 12), 60)

    wb.save(path)
    return str(path)
