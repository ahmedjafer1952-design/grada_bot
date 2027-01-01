#!/usr/bin/env bash
# تنصيب نظام مراكز الأمير على سيرفر أوبونتو (22.04 أو 24.04) — النظام + البوت + https.
# التشغيل (كـ root، من داخل مجلد الكود):   bash deploy/setup.sh  [الدومين]
# إذا ما عندك دومين، يستخدم عنوان مجاني من sslip.io مبني على IP السيرفر.
# تكدر تعيد تشغيله بأمان: ما يمسح البيانات ولا ملف .env
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "❌ شغّله كـ root (اكتب sudo -i أول)"; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/amir
[ -f "$SRC/reception/app.py" ] || { echo "❌ ما لكيت الكود. شغّل السكربت من داخل مجلد النظام."; exit 1; }

IP="$(curl -fsS4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
DOMAIN="${1:-${IP//./-}.sslip.io}"
echo "🌐 عنوان النظام راح يكون: https://$DOMAIN"

# سيرفرات Oracle المجانية تجي بجدار iptables خاص بيها (يسد 80 و443)، فنفتح المنافذ بيه بدل ufw
ORACLE=0
[ -f /etc/iptables/rules.v4 ] && command -v netfilter-persistent >/dev/null && ORACLE=1

echo "📦 تنصيب البرامج..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip sqlite3 rsync curl debian-keyring debian-archive-keyring apt-transport-https gnupg
[ "$ORACLE" = 1 ] || apt-get install -y -q ufw
if ! command -v caddy >/dev/null; then
  if ! apt-get install -y -q caddy; then
    # أوبونتو 22.04 ما بيه caddy، ناخذه من المصدر الرسمي
    curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -q && apt-get install -y -q caddy
  fi
fi

# وقت السيرفر = وقت بغداد (الحضور والتقارير والقفل كلها تعتمد عليه)
timedatectl set-timezone Asia/Baghdad || ln -sf /usr/share/zoneinfo/Asia/Baghdad /etc/localtime

id amir >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin amir
mkdir -p "$APP"
if [ "$SRC" != "$APP" ]; then
  rsync -a --delete --exclude data/ --exclude .env --exclude .venv/ --exclude logs/ --exclude .git/ \
    --exclude 'reception/static/fonts/*.woff2' --exclude 'reception/static/fonts/*.otf' "$SRC/" "$APP/"
fi
mkdir -p "$APP/data/fonts" "$APP/data/backups" "$APP/logs"

echo "🐍 تنصيب مكتبات بايثون..."
[ -d "$APP/.venv" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

NEW_PASSWORD=""
if [ ! -f "$APP/.env" ]; then
  echo
  echo "🤖 الصق توكن البوت من @BotFather (ما يطلع على الشاشة) واضغط Enter:"
  { read -rs TOKEN </dev/tty; } 2>/dev/null || TOKEN=""
  # Ctrl+V بالخانة المخفية يضيف رموز مخفية ويا التوكن، فنخلي بس حروف التوكن الصحيحة
  TOKEN="$(printf '%s' "$TOKEN" | tr -cd 'A-Za-z0-9:_-')"
  echo
  NEW_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(9))')"
  cat > "$APP/.env" <<ENV
RECEPTION_BOT_TOKEN=$TOKEN
RECEPTION_HOST=127.0.0.1
RECEPTION_PORT=8000
RECEPTION_BEHIND_PROXY=1
RECEPTION_SERVE_FONTS=0
RECEPTION_ADMIN_PASSWORD=$NEW_PASSWORD
RECEPTION_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
RECEPTION_FIRST_CENTER=المركز الأول
ENV
  chmod 600 "$APP/.env"
fi
chown -R amir:amir "$APP"

echo "⚙️ تشغيل الخدمات..."
cat > /etc/systemd/system/amir-web.service <<UNIT
[Unit]
Description=نظام مراكز الأمير (الويب)
After=network-online.target

[Service]
User=amir
WorkingDirectory=$APP
Environment=TZ=Asia/Baghdad PYTHONUTF8=1
ExecStart=$APP/.venv/bin/python -m reception
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/amir-bot.service <<UNIT
[Unit]
Description=بوت تليكرام مراكز الأمير
After=network-online.target amir-web.service

[Service]
User=amir
WorkingDirectory=$APP
Environment=TZ=Asia/Baghdad PYTHONUTF8=1
ExecStart=$APP/.venv/bin/python -m reception.bot
Restart=always
RestartSec=15
# 3 = ما أكو توكن أو التوكن غلط: ما نعيد التشغيل لحد ما يتصلّح
RestartPreventExitStatus=3

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode gzip
	# خط ثمانية ما ينعرض للتحميل (الرخصة)
	@fonts path /static/fonts/*
	respond @fonts 404
	reverse_proxy 127.0.0.1:8000
}
CADDY

# نسخة احتياطية كل ليلة الساعة 3:15 (تنحفظ 30 يوم)
cat > /etc/cron.d/amir-backup <<CRON
15 3 * * * amir $APP/deploy/backup.sh >> $APP/logs/backup.log 2>&1
CRON
chmod +x "$APP/deploy/"*.sh

systemctl daemon-reload
systemctl enable -q amir-web amir-bot caddy
systemctl restart amir-web
sleep 3
systemctl restart amir-bot caddy

if [ "$ORACLE" = 1 ]; then
  for port in 80 443; do
    iptables -C INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT 2>/dev/null \
      || iptables -I INPUT 1 -p tcp --dport "$port" -m state --state NEW -j ACCEPT
  done
  netfilter-persistent save >/dev/null
  echo "ℹ️ سيرفر Oracle: لا تنسى تفتح المنفذين 80 و443 من Security List بموقع Oracle (شوف الدليل)."
else
  ufw allow OpenSSH >/dev/null
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  ufw --force enable >/dev/null
fi

echo
echo "✅ خلص التنصيب"
echo "   افتح:  https://$DOMAIN   (أول مرة ممكن ياخذ دقيقة لحد ما تطلع شهادة https)"
if [ -n "$NEW_PASSWORD" ]; then
  echo "   الدخول:  admin   /   $NEW_PASSWORD"
  echo "   (اكتب كلمة السر بمكان آمن، وغيّرها من صفحة المستخدمين)"
fi
echo "   حالة الخدمات:  systemctl status amir-web amir-bot"
