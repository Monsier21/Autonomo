#!/bin/sh
# Копия базы каждые 5 часов. Копии старше 30 дней удаляются.
# Раз в 7 дней последняя копия проверяется: она разворачивается во временную базу и считаются таблицы/строки
# (результат дописывается в /backups/restore_check.log). Рабочая база не затрагивается.
set -e
mkdir -p /backups
STAMP=/backups/.last_restore_check
LOG=/backups/restore_check.log

restore_check() {
  latest=$(ls -1t /backups/game-tracker_*.sql 2>/dev/null | head -n 1)
  [ -n "$latest" ] || return 0
  db="restore_check_tmp"
  psql -h db -U "$POSTGRES_USER" -d postgres -q -c "DROP DATABASE IF EXISTS $db" -c "CREATE DATABASE $db" >/dev/null 2>&1 || { echo "$(date '+%F %T') FAIL: не удалось создать временную базу" >> "$LOG"; return 0; }
  if psql -h db -U "$POSTGRES_USER" -d "$db" -q -v ON_ERROR_STOP=1 -f "$latest" >/dev/null 2>&1; then
    accounts=$(psql -h db -U "$POSTGRES_USER" -d "$db" -tAc "SELECT count(*) FROM game_accounts" 2>/dev/null || echo "?")
    sales=$(psql -h db -U "$POSTGRES_USER" -d "$db" -tAc "SELECT count(*) FROM sales" 2>/dev/null || echo "?")
    echo "$(date '+%F %T') OK: $(basename "$latest") разворачивается; аккаунтов: $accounts, продаж: $sales" >> "$LOG"
  else
    echo "$(date '+%F %T') FAIL: $(basename "$latest") не разворачивается (файл повреждён?)" >> "$LOG"
  fi
  psql -h db -U "$POSTGRES_USER" -d postgres -q -c "DROP DATABASE IF EXISTS $db" >/dev/null 2>&1 || true
  touch "$STAMP"
}

while true; do
  ts=$(date +%Y%m%d_%H%M%S)
  echo "[backup] dumping at $ts"
  pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -F p -f "/backups/game-tracker_${ts}.sql"
  # удаляем копии старше 30 дней (свежая только что создана, поэтому хотя бы одна копия всегда остаётся)
  find /backups -maxdepth 1 -name 'game-tracker_*.sql' -mtime +30 -delete
  if [ ! -f "$STAMP" ] || [ -n "$(find "$STAMP" -mtime +7 2>/dev/null)" ]; then
    echo "[backup] проверка восстановления"
    restore_check
  fi
  echo "[backup] done, sleeping 5h"
  sleep 18000
done
