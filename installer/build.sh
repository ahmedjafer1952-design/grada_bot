#!/usr/bin/env bash
# يبني ملف التنصيب (AmirReception-Setup.exe) على لينكس: يحتاج makensis و pip و curl.
#   RECEPTION_BOT_TOKEN=xxx ./installer/build.sh
# الخط (ثمانية) لازم يكون موجود محلياً بـ reception/static/fonts — ما ينرفع للريبو.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; HERE="$ROOT/installer"; B="$HERE/build"
rm -rf "$B"; mkdir -p "$B/app" "$B/out"
curl -sSL -o "$B/python.nupkg" https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg
(cd "$B" && python3 -m zipfile -e python.nupkg nupkg) && mv "$B/nupkg/tools" "$B/app/python"
pip install -q --target "$B/app/python/Lib/site-packages" --platform win_amd64 --python-version 3.12 \
  --implementation cp --only-binary=:all: "Flask==3.0.3" "waitress==3.0.0" "SQLAlchemy==2.0.34" \
  "python-dotenv==1.0.1" "qrcode==7.4.2" "socksio==1.0.0" "python-telegram-bot==21.6" "PyMuPDF==1.28.2" \
  "colorama==0.4.6" "greenlet==3.1.1"
P="$B/app/python"; rm -rf "$P/include" "$P/libs" "$P"/Lib/site-packages/pip* "$P/Lib/idlelib" "$P/Lib/tkinter" \
  "$P/Lib/turtledemo" "$P/Lib/ensurepip" "$P/Lib/lib2to3" "$P/Lib/test" "$P/Lib/site-packages/greenlet/tests"
cp -r "$ROOT/reception" "$B/app/"; find "$B/app" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$HERE"/{server.bat,bot.bat,stop.bat,start.vbs,amir.ico} "$B/app/"
sed -e "s|^RECEPTION_BOT_TOKEN=.*|RECEPTION_BOT_TOKEN=${RECEPTION_BOT_TOKEN:-}|" "$HERE/env.template" > "$B/app/.env"
cp "$HERE/installer.nsi" "$HERE/update.nsi" "$B/"; (cd "$B" && makensis -V2 installer.nsi && makensis -V2 update.nsi)
echo "✅ $B/out/AmirReception-Setup.exe  +  $B/out/AmirReception-Update.exe"
