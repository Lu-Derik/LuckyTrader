#!/usr/bin/env bash
# Deploy the current local frontend + backend to the production server.
#
# Usage: ./deploy/deploy.sh
#
# What it does, in order:
#   1. Builds the frontend locally (npm run build)
#   2. Syncs backend source to the server (secrets, .venv, __pycache__, the local
#      SQLite db, and *.pem private keys are never touched or overwritten)
#   3. Syncs the built frontend to the server's nginx webroot
#   4. Installs backend dependencies on the server in case requirements.txt changed
#   5. Sanity-checks that the new backend code actually imports before restarting
#      the live service -- a broken deploy is left un-restarted (old code keeps
#      running) instead of taking the site down
#   6. Restarts the backend service and fixes file ownership/permissions
#   7. Hits the public health endpoint to confirm the deploy actually worked
set -euo pipefail

# --- Configuration: edit these for your server ---
SERVER="root@74.113.234.235"
REMOTE_DIR="/opt/luckytrading"
HEALTH_URL="https://lucky.unibuy.fun/api/health"
# ---------------------------------------------------

LOCAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Building frontend"
(cd "$LOCAL_DIR/frontend" && npm run build)

echo "==> Syncing backend source (secrets and local data are never touched)"
# NOTE: excludes "data/" entirely, not just "data/*.db" -- rsync -a still updates an
# excluded directory's own ownership/permissions from the local source unless the
# directory itself is excluded, which previously clobbered the server's data/ dir
# to be owned by the local dev user instead of the luckytrading service account.
rsync -az --delete \
  --exclude='.venv' \
  --exclude='__pycache__' \
  --exclude='data/' \
  --exclude='*.pem' \
  --exclude='.env' \
  --exclude='master.key' \
  --exclude='clients.json' \
  "$LOCAL_DIR/backend/" "$SERVER:$REMOTE_DIR/backend/"

echo "==> Syncing frontend build"
rsync -az --delete "$LOCAL_DIR/frontend/dist/" "$SERVER:$REMOTE_DIR/frontend/dist/"

echo "==> Installing dependencies, sanity-checking, and restarting backend on server"
ssh "$SERVER" bash -s <<'REMOTE'
set -euo pipefail
cd /opt/luckytrading/backend

chown -R luckytrading:luckytrading /opt/luckytrading/backend/app \
  /opt/luckytrading/backend/scripts /opt/luckytrading/backend/requirements.txt

sudo -u luckytrading .venv/bin/pip install -q -r requirements.txt

if ! sudo -u luckytrading .venv/bin/python -c "from app import main" 2>/tmp/luckytrading_deploy_error.log; then
  echo "!! New backend code failed to import -- NOT restarting the service."
  echo "!! The previously running version is still live. Error:"
  cat /tmp/luckytrading_deploy_error.log
  exit 1
fi

chown -R www-data:www-data /opt/luckytrading/frontend/dist
find /opt/luckytrading/frontend/dist -type d -exec chmod 755 {} \;
find /opt/luckytrading/frontend/dist -type f -exec chmod 644 {} \;

systemctl restart luckytrading-backend
sleep 1
if systemctl is-active --quiet luckytrading-backend; then
  echo "backend service: active"
else
  echo "!! backend service failed to start:"
  systemctl status luckytrading-backend --no-pager
  exit 1
fi
REMOTE

echo "==> Health check"
sleep 1
if curl -sf "$HEALTH_URL"; then
  echo
  echo "==> Deploy complete."
else
  echo
  echo "!! Health check failed against $HEALTH_URL"
  exit 1
fi
