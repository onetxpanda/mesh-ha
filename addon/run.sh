#!/usr/bin/env bash
set -euo pipefail

CONFIG_ROOT="/config"
if [[ ! -d "$CONFIG_ROOT" ]]; then
    CONFIG_ROOT="/data"
fi

mkdir -p "$CONFIG_ROOT/plugins"

# Seed example plugin on first boot if plugins directory is empty
if [[ -z "$(ls -A "$CONFIG_ROOT/plugins" 2>/dev/null)" && -f /app/plugins/example_plugins.py ]]; then
    cp /app/plugins/example_plugins.py "$CONFIG_ROOT/plugins/example_plugins.py"
fi

export MESH_BASE_DIR="/app"
export MESH_DB_PATH="$CONFIG_ROOT/mesh.db"
export MESH_PLUGINS_DIR="$CONFIG_ROOT/plugins"
export MESH_HOST="0.0.0.0"
export MESH_PORT="8830"
export MESH_TRUST_PROXY_HEADERS="true"

# Seed initial transport options from Home Assistant add-on options only on first boot
if [[ -f /data/options.json && ! -f "$MESH_DB_PATH" ]]; then
    python3 - << 'PY'
import json
import os
from pathlib import Path
from mesh_gateway.db import Database

opts = json.loads(Path("/data/options.json").read_text(encoding="utf-8"))
db = Database(Path(os.environ["MESH_DB_PATH"]))
updates = {}
if opts.get("transport_mode") in ("ble", "serial", "tcp"):
    updates["transport_mode"] = opts["transport_mode"]
if opts.get("ble_address"):
    updates["ble_address"] = str(opts["ble_address"]).strip()
if opts.get("serial_port"):
    updates["serial_port"] = str(opts["serial_port"]).strip()
if opts.get("tcp_host"):
    updates["tcp_host"] = str(opts["tcp_host"]).strip()
if opts.get("tcp_port"):
    updates["tcp_port"] = int(opts["tcp_port"])
if "auto_connect" in opts:
    updates["auto_connect"] = bool(opts["auto_connect"])
if updates:
    db.update_settings(updates)
db.close()
PY
fi

exec python3 -m mesh_gateway.server --host "$MESH_HOST" --port "$MESH_PORT"
