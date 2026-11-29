#!/bin/sh
# Daily consistent snapshots; verify readability before publishing the file.
set -eu
umask 077
while :; do
  name="/backups/rs-ai-$(date -u +%Y%m%dT%H%M%SZ).dump"
  pg_dump --format=custom --no-owner --file="$name.part" --dbname="$PGDATABASE"
  pg_restore --list "$name.part" >/dev/null
  mv "$name.part" "$name"
  find /backups -name 'rs-ai-*.dump' -mtime +14 -delete
  echo 'Database snapshot written; replicate to encrypted off-site storage.'
  sleep 86400
done
