#!/bin/sh
# First-boot PostgreSQL entrypoint script. The runtime role has no DDL privileges.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=runtime_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE rs_app LOGIN PASSWORD :'runtime_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO rs_app;
SQL
