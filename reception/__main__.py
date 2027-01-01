"""تشغيل نظام الرسبشن:  python -m reception   (من مجلد grada_bot)"""
import os

from .app import app

host = os.getenv("RECEPTION_HOST", "0.0.0.0")
port = int(os.getenv("RECEPTION_PORT", "5000"))
print(f"🟢 نظام الرسبشن شغّال: افتح المتصفح على http://localhost:{port}")
try:
    from waitress import serve

    serve(app, host=host, port=port, threads=int(os.getenv("RECEPTION_THREADS", "8")))
except ImportError:
    app.run(host=host, port=port, debug=False)
