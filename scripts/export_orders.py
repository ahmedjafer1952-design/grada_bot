"""
سكربت مستقل لتصدير كل الطلبات إلى ملف Excel أو CSV، بدون الحاجة لتشغيل البوت.

طريقة الاستخدام (من داخل مجلد المشروع، بعد تفعيل البيئة الافتراضية):
    python scripts/export_orders.py            -> يصدّر Excel (الافتراضي)
    python scripts/export_orders.py --csv      -> يصدّر CSV
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.db.database import SessionLocal, init_db  # noqa: E402
from bot.services import export_service  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="تصدير الطلبات من قاعدة البيانات")
    parser.add_argument("--csv", action="store_true", help="تصدير بصيغة CSV بدل Excel")
    args = parser.parse_args()

    init_db()
    with SessionLocal() as session:
        if args.csv:
            path = export_service.export_to_csv(session)
        else:
            path = export_service.export_to_excel(session)

    print(f"✅ تم التصدير بنجاح إلى: {path}")


if __name__ == "__main__":
    main()
