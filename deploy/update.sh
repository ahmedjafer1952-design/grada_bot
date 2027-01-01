#!/usr/bin/env bash
# تحديث كود النظام على السيرفر بدون ما تنمس البيانات ولا الإعدادات.
# التشغيل (كـ root، من داخل مجلد الكود الجديد):   bash deploy/update.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "❌ شغّله كـ root"; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/amir
[ -f "$APP/.env" ] || { echo "❌ النظام مو منصّب. شغّل deploy/setup.sh أول."; exit 1; }
# نسخة احتياطية قبل التحديث
sudo -u amir "$APP/deploy/backup.sh" pre-update || true
if [ "$SRC" != "$APP" ]; then
  rsync -a --delete --exclude data/ --exclude .env --exclude .venv/ --exclude logs/ --exclude .git/ \
    --exclude 'reception/static/fonts/*.woff2' --exclude 'reception/static/fonts/*.otf' "$SRC/" "$APP/"
fi
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
chmod +x "$APP/deploy/"*.sh
chown -R amir:amir "$APP"
systemctl restart amir-web
sleep 3
systemctl restart amir-bot
echo "✅ تم التحديث"
