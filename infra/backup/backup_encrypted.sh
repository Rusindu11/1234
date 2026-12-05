#!/usr/bin/env bash
# Daily AES-256 encrypted off-box backup of PostgreSQL and audited artifacts.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/ai-futures-trader}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/trading_db_${TIMESTAMP}.sql.gz.enc"

: "${BACKUP_PASSPHRASE:?Set BACKUP_PASSPHRASE via secret manager or root-only env file}"
: "${POSTGRES_USER:=trader}"
: "${POSTGRES_DB:=trading_db}"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

docker compose exec -T postgres pg_dump -U "${POSTGRES_USER}" "${POSTGRES_DB}" \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_PASSPHRASE \
  -out "${OUT_FILE}"

sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"

# Optional off-box upload (rclone / s3 / rsync)
if [[ -n "${OFFBOX_TARGET:-}" ]]; then
  rclone copy "${OUT_FILE}" "${OFFBOX_TARGET}"
  rclone copy "${OUT_FILE}.sha256" "${OFFBOX_TARGET}"
fi

# Retain last 30 days locally
find "${BACKUP_DIR}" -type f -mtime +30 -delete
echo "Encrypted backup created: ${OUT_FILE}"
