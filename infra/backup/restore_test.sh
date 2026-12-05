#!/usr/bin/env bash
# Monthly restore verification drill.
# SAFETY RULE: After any recovery, entries remain PAUSED until operator explicitly confirms!
set -euo pipefail

BACKUP_FILE="${1:?Usage: restore_test.sh /path/to/backup.sql.gz.enc}"
: "${BACKUP_PASSPHRASE:?Set BACKUP_PASSPHRASE}"
: "${POSTGRES_USER:=trader}"

sha256sum -c "${BACKUP_FILE}.sha256"

TMP_DB="trading_restore_drill_$(date -u +%Y%m%d)"
docker compose exec -T postgres createdb -U "${POSTGRES_USER}" "${TMP_DB}"

openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "${BACKUP_FILE}" \
  | gunzip \
  | docker compose exec -T postgres psql -U "${POSTGRES_USER}" "${TMP_DB}" >/dev/null

echo "Restore drill succeeded into temporary database ${TMP_DB}."
docker compose exec -T postgres dropdb -U "${POSTGRES_USER}" "${TMP_DB}"
echo "Reminder: In production recovery, keep entries PAUSED until operator confirms reconciliation."
