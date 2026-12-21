#!/bin/bash
# Demo only: a throwaway in-container Redis for CARE's cache and locks (state is lost on scale-to-zero).
set -e
redis-server --daemonize yes --save "" --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru
export REDIS_URL=redis://localhost:6379/0
# upstream wait_for_db.sh reads POSTGRES_*; derive them from DATABASE_URL (Neon)
eval "$(python - <<'PY'
import os, shlex, urllib.parse as u
d = u.urlparse(os.environ["DATABASE_URL"])
for k, v in {"POSTGRES_USER": d.username, "POSTGRES_PASSWORD": u.unquote(d.password or ""), "POSTGRES_HOST": d.hostname,
             "POSTGRES_PORT": str(d.port or 5432), "POSTGRES_DB": d.path.lstrip("/")}.items():
    print(f"export {k}={shlex.quote(v)}")
PY
)"
exec ./start.sh
