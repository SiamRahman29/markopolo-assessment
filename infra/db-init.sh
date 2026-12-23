#!/bin/sh
# Runs once, when the database is created. The service logs in as `app`: it owns its own tables but is not a
# superuser, so a bug in the service cannot touch the rest of the server.
set -eu
psql -v ON_ERROR_STOP=1 -v pw="$APP_DB_PASSWORD" -U postgres -d support <<'SQL'
CREATE ROLE app LOGIN CREATEROLE PASSWORD :'pw';
ALTER DATABASE support OWNER TO app;
SQL
