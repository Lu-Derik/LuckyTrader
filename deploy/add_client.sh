#!/usr/bin/env bash
# Generate a keypair for a new terminal, register it in backend/clients.json, and
# push the updated whitelist to the server. No backend restart is needed --
# clients.json is read fresh on every request.
#
# Usage:
#   ./deploy/add_client.sh <client_id> [allowed_ip ...]
#
# Examples:
#   ./deploy/add_client.sh my-ipad                   # any IP (dynamic/mobile)
#   ./deploy/add_client.sh office-pc 203.0.113.10     # locked to one IP
set -euo pipefail

# --- Configuration: keep in sync with deploy.sh ---
SERVER="root@74.113.234.235"
REMOTE_DIR="/opt/luckytrading"
# ---------------------------------------------------

if [ $# -lt 1 ]; then
  echo "Usage: $0 <client_id> [allowed_ip ...]"
  exit 1
fi

LOCAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Generating keypair and registering client locally"
(cd "$LOCAL_DIR/backend" && .venv/bin/python scripts/add_client.py "$@")

echo "==> Syncing clients.json to server"
scp -q "$LOCAL_DIR/backend/clients.json" "$SERVER:$REMOTE_DIR/backend/clients.json"
ssh "$SERVER" "chown luckytrading:luckytrading $REMOTE_DIR/backend/clients.json && chmod 644 $REMOTE_DIR/backend/clients.json"

echo "==> Done -- the server picks up the new client on its next request, no restart needed."
