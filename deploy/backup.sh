#!/usr/bin/env bash
# نسخة احتياطية من قاعدة البيانات (آمنة حتى والنظام شغّال). تنحفظ آخر 30 نسخة.
set -euo pipefail
APP=/opt/amir
TAG="${1:-$(date +%F)}"
mkdir -p "$APP/data/backups"
sqlite3 "$APP/data/reception.db" ".backup '$APP/data/backups/reception-$TAG.db'"
gzip -f "$APP/data/backups/reception-$TAG.db"
ls -1t "$APP/data/backups"/reception-*.db.gz | tail -n +31 | xargs -r rm -f
echo "$(date '+%F %T') backup ok: reception-$TAG.db.gz"
