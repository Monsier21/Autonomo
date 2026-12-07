#!/bin/sh
# A copy of the database every 5 hours. Copies older than 30 days are deleted.
# Once every 7 days the latest copy is checked: it is restored into a temporary database and tables/rows are counted
# (the result is appended to /backups/restore_check.log). The working database is not touched.
set -e
mkdir -p /backups
STAMP=/backups/.last_restore_check
LOG=/backups/restore_check.log

restore_check() {
  latest=$(ls -1t /backups/game-tracker_*.sql 2>/dev/null | head -n 1)
  [ -n "$latest" ] || return 0
  db="restore_check_tmp"
  psql -h db -U "$POSTGRES_USER" -d postgres -q -c "DROP DATABASE IF EXISTS $db" -c "CREATE DATABASE $db" >/dev/null 2>&1 || { echo "$(date '+%F %T') FAIL: could not create a temporary database" >> "$LOG"; return 0; }
  if psql -h db -U "$POSTGRES_USER" -d "$db" -q -v ON_ERROR_STOP=1 -f "$latest" >/dev/null 2>&1; then
    accounts=$(psql -h db -U "$POSTGRES_USER" -d "$db" -tAc "SELECT count(*) FROM game_accounts" 2>/dev/null || echo "?")
    sales=$(psql -h db -U "$POSTGRES_USER" -d "$db" -tAc "SELECT count(*) FROM sales" 2>/dev/null || echo "?")
    echo "$(date '+%F %T') OK: $(basename "$latest") restores; accounts: $accounts, sales: $sales" >> "$LOG"
  else
    echo "$(date '+%F %T') FAIL: $(basename "$latest") does not restore (file corrupted?)" >> "$LOG"
  fi
  psql -h db -U "$POSTGRES_USER" -d postgres -q -c "DROP DATABASE IF EXISTS $db" >/dev/null 2>&1 || true
  touch "$STAMP"
}

while true; do
  ts=$(date +%Y%m%d_%H%M%S)
  echo "[backup] dumping at $ts"
  pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -F p -f "/backups/game-tracker_${ts}.sql"
  # delete copies older than 30 days (the fresh one has just been created, so at least one copy always remains)
  find /backups -maxdepth 1 -name 'game-tracker_*.sql' -mtime +30 -delete
  if [ ! -f "$STAMP" ] || [ -n "$(find "$STAMP" -mtime +7 2>/dev/null)" ]; then
    echo "[backup] restore check"
    restore_check
  fi
  echo "[backup] done, sleeping 5h"
  sleep 18000
done
