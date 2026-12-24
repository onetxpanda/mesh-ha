"""SQLite persistence layer for MeshCore Command Gateway."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "transport_mode": "serial",
    "serial_port": "",
    "serial_baudrate": 115200,
    "tcp_host": "",
    "tcp_port": 5000,
    "ble_address": "",
    "ble_pin": "",
    "auto_connect": True,
    "auto_sync_clock": True,
    "stats_poll_seconds": 120,
    "node_retention_days": 30,
    "confirmation_timeout_seconds": 60,
    "alert_webhook_token": "",
    "command_prefix": "!",
    "unknown_sender_policy": "ignore",
    "unknown_sender_reply": "Access denied.",
    "reply_on_unauthorized": True,
    "unauthorized_reply": "Unauthorized for this command.",
    "reply_on_unknown_command": True,
    "max_reply_bytes": 140,
    "max_reply_chunks": 3,
    "chunk_delay_ms": 1500,
    "use_retry_delivery": True,
    "ha_url": "",
    "ha_token": "",
    "ha_verify_ssl": True,
    "ha_timeout_seconds": 10,
    "traffic_policy_enabled": True,
    "traffic_direct_burst": 15,
    "traffic_direct_refill_seconds": 30,
    "traffic_messages_burst": 8,
    "traffic_messages_refill_seconds": 60,
    "traffic_flood_burst": 4,
    "traffic_flood_refill_seconds": 180,
    "traffic_min_tx_interval_ms": 1200,
    "traffic_dedupe_seconds": 15,
    "traffic_max_retry_attempts": 2,
    "traffic_max_flood_retries": 1,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._init_schema()
            self._seed_if_empty()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS clients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                public_key TEXT NOT NULL UNIQUE,
                pubkey_prefix TEXT NOT NULL UNIQUE,
                enabled INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                last_seen_at TEXT,
                last_snr REAL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS client_roles (
                client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
                PRIMARY KEY (client_id, role_id)
            );

            CREATE TABLE IF NOT EXISTS commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                description TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                action_type TEXT NOT NULL,
                config_json TEXT NOT NULL,
                cooldown_seconds INTEGER NOT NULL DEFAULT 0,
                reply_enabled INTEGER NOT NULL DEFAULT 1,
                requires_confirmation INTEGER NOT NULL DEFAULT 0,
                arg_validation_regex TEXT NOT NULL DEFAULT '',
                arg_allowed_values TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS role_commands (
                role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
                command_id INTEGER NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
                PRIMARY KEY (role_id, command_id)
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                direction TEXT NOT NULL,
                sender_key TEXT,
                sender_name TEXT,
                client_id INTEGER,
                raw_text TEXT,
                command_name TEXT,
                args TEXT,
                status TEXT NOT NULL,
                reply_text TEXT,
                duration_ms INTEGER,
                snr REAL,
                path_len INTEGER,
                meta_json TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_audit_logs_ts ON audit_logs(id DESC);
            CREATE INDEX IF NOT EXISTS idx_audit_logs_status ON audit_logs(status);
            CREATE INDEX IF NOT EXISTS idx_clients_prefix ON clients(pubkey_prefix);

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                kind TEXT NOT NULL,
                direction TEXT NOT NULL,
                channel_idx INTEGER,
                channel_name TEXT,
                peer_key TEXT,
                peer_prefix TEXT,
                sender_name TEXT NOT NULL,
                text TEXT NOT NULL,
                snr REAL,
                path_len INTEGER,
                is_command INTEGER NOT NULL DEFAULT 0,
                command_status TEXT,
                simulated INTEGER NOT NULL DEFAULT 0,
                reply_to_msg_id INTEGER,
                repeat_count INTEGER NOT NULL DEFAULT 0,
                repeats_json TEXT NOT NULL DEFAULT '[]',
                acked INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_messages_chan ON messages(kind, channel_idx, id DESC);
            CREATE INDEX IF NOT EXISTS idx_messages_peer ON messages(kind, peer_prefix, id DESC);

            CREATE TABLE IF NOT EXISTS discovered_nodes (
                public_key TEXT PRIMARY KEY,
                pubkey_prefix TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                node_type INTEGER NOT NULL DEFAULT 0,
                lat REAL,
                lon REAL,
                is_radio_contact INTEGER NOT NULL DEFAULT 0,
                out_path TEXT NOT NULL DEFAULT '',
                out_path_len INTEGER NOT NULL DEFAULT -1,
                out_path_hash_mode INTEGER NOT NULL DEFAULT 0,
                last_snr REAL,
                last_rssi INTEGER,
                last_advert_ts INTEGER,
                last_seen_at TEXT NOT NULL,
                advert_count INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'advert'
            );

            CREATE INDEX IF NOT EXISTS idx_nodes_prefix ON discovered_nodes(pubkey_prefix);
            CREATE INDEX IF NOT EXISTS idx_nodes_type ON discovered_nodes(node_type);
            """
        )
        # Online migrations for existing databases
        existing_cmd_cols = {
            r["name"] for r in self._conn.execute("PRAGMA table_info(commands)").fetchall()
        }
        if "requires_confirmation" not in existing_cmd_cols:
            self._conn.execute(
                "ALTER TABLE commands ADD COLUMN requires_confirmation INTEGER NOT NULL DEFAULT 0"
            )
        if "arg_validation_regex" not in existing_cmd_cols:
            self._conn.execute(
                "ALTER TABLE commands ADD COLUMN arg_validation_regex TEXT NOT NULL DEFAULT ''"
            )
        if "arg_allowed_values" not in existing_cmd_cols:
            self._conn.execute(
                "ALTER TABLE commands ADD COLUMN arg_allowed_values TEXT NOT NULL DEFAULT ''"
            )
        existing_msg_cols = {
            r["name"] for r in self._conn.execute("PRAGMA table_info(messages)").fetchall()
        }
        if "reply_to_msg_id" not in existing_msg_cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN reply_to_msg_id INTEGER"
            )
        if "repeat_count" not in existing_msg_cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN repeat_count INTEGER NOT NULL DEFAULT 0"
            )
        if "repeats_json" not in existing_msg_cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN repeats_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "acked" not in existing_msg_cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN acked INTEGER"
            )
        self._conn.commit()

    def _seed_if_empty(self) -> None:
        # Ensure all default settings exist; migrate legacy 'mock' transport to 'serial'
        for k, v in DEFAULT_SETTINGS.items():
            self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (k, json.dumps(v)),
            )
        self._conn.execute(
            "UPDATE settings SET value_json = ? WHERE key = 'transport_mode' AND value_json = ?",
            (json.dumps("serial"), json.dumps("mock")),
        )
        self._conn.execute("DELETE FROM settings WHERE key = 'mock_node_name'")

        role_count = self._conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0]
        cmd_count = self._conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0]
        if role_count > 0 or cmd_count > 0:
            self._conn.commit()
            return

        now = utc_now_iso()

        # Default roles
        roles_seed = [
            ("admin", "Full access to all gateway commands"),
            ("operator", "Operational monitoring and safe host commands"),
            ("viewer", "Basic read-only diagnostics"),
        ]
        role_ids: dict[str, int] = {}
        for name, desc in roles_seed:
            cur = self._conn.execute(
                "INSERT INTO roles (name, description, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (name, desc, now, now),
            )
            role_ids[name] = int(cur.lastrowid)

        # Default commands showcasing all 3 action categories
        commands_seed = [
            (
                "ping",
                "Reply with pong and RF signal info",
                "builtin",
                {"handler": "ping"},
                ["admin", "operator", "viewer"],
            ),
            (
                "help",
                "List commands allowed for your roles",
                "builtin",
                {"handler": "help"},
                ["admin", "operator", "viewer"],
            ),
            (
                "whoami",
                "Show your client name, key prefix, and assigned roles",
                "builtin",
                {"handler": "whoami"},
                ["admin", "operator", "viewer"],
            ),
            (
                "status",
                "Host CPU, memory, load, and disk summary",
                "builtin",
                {"handler": "status"},
                ["admin", "operator"],
            ),
            (
                "uptime",
                "Run host uptime -p via shell action",
                "shell",
                {
                    "command": "uptime -p",
                    "shell": True,
                    "cwd": "",
                    "timeout_seconds": 10,
                    "allow_args": False,
                    "max_output_chars": 400,
                },
                ["admin", "operator"],
            ),
            (
                "motd",
                "Templated status greeting",
                "template",
                {
                    "text": "MeshCore Gateway online. Hi {sender_name} ({time_utc}).",
                },
                ["admin", "operator", "viewer"],
            ),
            (
                "echo",
                "Echo arguments back via Python plugin",
                "plugin",
                {"plugin": "example_plugins:echo"},
                ["admin", "operator"],
            ),
        ]

        for name, desc, action_type, cfg, granted_roles in commands_seed:
            cur = self._conn.execute(
                """
                INSERT INTO commands
                    (name, description, enabled, action_type, config_json, cooldown_seconds, reply_enabled, created_at, updated_at)
                VALUES (?, ?, 1, ?, ?, 0, 1, ?, ?)
                """,
                (name, desc, action_type, json.dumps(cfg), now, now),
            )
            cmd_id = int(cur.lastrowid)
            for rname in granted_roles:
                self._conn.execute(
                    "INSERT INTO role_commands (role_id, command_id) VALUES (?, ?)",
                    (role_ids[rname], cmd_id),
                )

        self._conn.commit()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
            out = dict(DEFAULT_SETTINGS)
            for row in rows:
                if row["key"] not in DEFAULT_SETTINGS:
                    continue
                try:
                    out[row["key"]] = json.loads(row["value_json"])
                except json.JSONDecodeError:
                    out[row["key"]] = row["value_json"]
            if out.get("transport_mode") not in ("serial", "tcp", "ble"):
                out["transport_mode"] = "serial"
            return out

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for key, val in updates.items():
                if val is None or key not in DEFAULT_SETTINGS:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value_json) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                    """,
                    (key, json.dumps(val)),
                )
            self._conn.commit()
            return self.get_settings()

    # ------------------------------------------------------------------
    # Roles
    # ------------------------------------------------------------------
    def list_roles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM roles ORDER BY LOWER(name) ASC"
            ).fetchall()
            return [self._hydrate_role(r) for r in rows]

    def get_role(self, role_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
            return self._hydrate_role(row) if row else None

    def _hydrate_role(self, row: sqlite3.Row) -> dict[str, Any]:
        role_id = row["id"]
        cmds = self._conn.execute(
            """
            SELECT c.id, c.name
            FROM commands c
            JOIN role_commands rc ON rc.command_id = c.id
            WHERE rc.role_id = ?
            ORDER BY LOWER(c.name) ASC
            """,
            (role_id,),
        ).fetchall()
        clients = self._conn.execute(
            """
            SELECT cl.id, cl.name
            FROM clients cl
            JOIN client_roles cr ON cr.client_id = cl.id
            WHERE cr.role_id = ?
            ORDER BY LOWER(cl.name) ASC
            """,
            (role_id,),
        ).fetchall()
        return {
            "id": role_id,
            "name": row["name"],
            "description": row["description"],
            "command_ids": [c["id"] for c in cmds],
            "commands": [{"id": c["id"], "name": c["name"]} for c in cmds],
            "client_count": len(clients),
            "clients": [{"id": c["id"], "name": c["name"]} for c in clients],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_role(self, name: str, description: str, command_ids: list[int]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO roles (name, description, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (name, description, now, now),
            )
            role_id = int(cur.lastrowid)
            self._set_role_commands_unlocked(role_id, command_ids)
            self._conn.commit()
            return self.get_role(role_id)  # type: ignore[return-value]

    def update_role(
        self,
        role_id: int,
        name: str | None = None,
        description: str | None = None,
        command_ids: list[int] | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
            if not existing:
                return None
            new_name = name if name is not None else existing["name"]
            new_desc = description if description is not None else existing["description"]
            now = utc_now_iso()
            self._conn.execute(
                "UPDATE roles SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                (new_name, new_desc, now, role_id),
            )
            if command_ids is not None:
                self._set_role_commands_unlocked(role_id, command_ids)
            self._conn.commit()
            return self.get_role(role_id)

    def delete_role(self, role_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def _set_role_commands_unlocked(self, role_id: int, command_ids: list[int]) -> None:
        self._conn.execute("DELETE FROM role_commands WHERE role_id = ?", (role_id,))
        for cid in sorted(set(command_ids)):
            self._conn.execute(
                "INSERT OR IGNORE INTO role_commands (role_id, command_id) VALUES (?, ?)",
                (role_id, cid),
            )

    # ------------------------------------------------------------------
    # Clients
    # ------------------------------------------------------------------
    def list_clients(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM clients ORDER BY LOWER(name) ASC"
            ).fetchall()
            return [self._hydrate_client(r) for r in rows]

    def get_client(self, client_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            return self._hydrate_client(row) if row else None

    def find_client_by_key(self, key_or_prefix: str) -> dict[str, Any] | None:
        cleaned = key_or_prefix.strip().lower()
        if len(cleaned) < 12:
            return None
        prefix = cleaned[:12]
        with self._lock:
            if len(cleaned) == 64:
                row = self._conn.execute(
                    "SELECT * FROM clients WHERE public_key = ?", (cleaned,)
                ).fetchone()
                if row:
                    return self._hydrate_client(row)
            row = self._conn.execute(
                "SELECT * FROM clients WHERE pubkey_prefix = ?", (prefix,)
            ).fetchone()
            return self._hydrate_client(row) if row else None

    def _hydrate_client(self, row: sqlite3.Row) -> dict[str, Any]:
        cid = row["id"]
        roles = self._conn.execute(
            """
            SELECT r.id, r.name
            FROM roles r
            JOIN client_roles cr ON cr.role_id = r.id
            WHERE cr.client_id = ?
            ORDER BY LOWER(r.name) ASC
            """,
            (cid,),
        ).fetchall()
        allowed_cmds = self._conn.execute(
            """
            SELECT DISTINCT c.id, c.name
            FROM commands c
            JOIN role_commands rc ON rc.command_id = c.id
            JOIN client_roles cr ON cr.role_id = rc.role_id
            WHERE cr.client_id = ? AND c.enabled = 1
            ORDER BY LOWER(c.name) ASC
            """,
            (cid,),
        ).fetchall()
        return {
            "id": cid,
            "name": row["name"],
            "public_key": row["public_key"],
            "pubkey_prefix": row["pubkey_prefix"],
            "enabled": bool(row["enabled"]),
            "notes": row["notes"],
            "last_seen_at": row["last_seen_at"],
            "last_snr": row["last_snr"],
            "role_ids": [r["id"] for r in roles],
            "roles": [{"id": r["id"], "name": r["name"]} for r in roles],
            "allowed_commands": [c["name"] for c in allowed_cmds],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_client(
        self,
        name: str,
        public_key: str,
        enabled: bool,
        notes: str,
        role_ids: list[int],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        pkey = public_key.strip().lower()
        prefix = pkey[:12]
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO clients
                    (name, public_key, pubkey_prefix, enabled, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, pkey, prefix, 1 if enabled else 0, notes, now, now),
            )
            cid = int(cur.lastrowid)
            self._set_client_roles_unlocked(cid, role_ids)
            self._conn.commit()
            return self.get_client(cid)  # type: ignore[return-value]

    def update_client(
        self,
        client_id: int,
        name: str | None = None,
        public_key: str | None = None,
        enabled: bool | None = None,
        notes: str | None = None,
        role_ids: list[int] | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            if not existing:
                return None
            new_name = name if name is not None else existing["name"]
            new_pkey = public_key.strip().lower() if public_key is not None else existing["public_key"]
            new_prefix = new_pkey[:12]
            new_enabled = (1 if enabled else 0) if enabled is not None else existing["enabled"]
            new_notes = notes if notes is not None else existing["notes"]
            now = utc_now_iso()
            self._conn.execute(
                """
                UPDATE clients
                SET name = ?, public_key = ?, pubkey_prefix = ?, enabled = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_pkey, new_prefix, new_enabled, new_notes, now, client_id),
            )
            if role_ids is not None:
                self._set_client_roles_unlocked(client_id, role_ids)
            self._conn.commit()
            return self.get_client(client_id)

    def touch_client_seen(
        self,
        client_id: int,
        snr: float | None = None,
        full_public_key: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            if full_public_key and len(full_public_key) == 64:
                # Upgrade 12-char stored prefix to full 64-char key if learned from radio contacts
                existing = self._conn.execute(
                    "SELECT public_key, pubkey_prefix FROM clients WHERE id = ?", (client_id,)
                ).fetchone()
                if existing and len(existing["public_key"]) == 12 and full_public_key.startswith(existing["pubkey_prefix"]):
                    self._conn.execute(
                        "UPDATE clients SET public_key = ?, updated_at = ? WHERE id = ?",
                        (full_public_key.lower(), now, client_id),
                    )
            if snr is not None:
                self._conn.execute(
                    "UPDATE clients SET last_seen_at = ?, last_snr = ? WHERE id = ?",
                    (now, snr, client_id),
                )
            else:
                self._conn.execute(
                    "UPDATE clients SET last_seen_at = ? WHERE id = ?",
                    (now, client_id),
                )
            self._conn.commit()

    def delete_client(self, client_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def _set_client_roles_unlocked(self, client_id: int, role_ids: list[int]) -> None:
        self._conn.execute("DELETE FROM client_roles WHERE client_id = ?", (client_id,))
        for rid in sorted(set(role_ids)):
            self._conn.execute(
                "INSERT OR IGNORE INTO client_roles (client_id, role_id) VALUES (?, ?)",
                (client_id, rid),
            )

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def list_commands(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM commands ORDER BY LOWER(name) ASC"
            ).fetchall()
            return [self._hydrate_command(r) for r in rows]

    def get_command(self, command_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM commands WHERE id = ?", (command_id,)).fetchone()
            return self._hydrate_command(row) if row else None

    def get_command_by_name(self, name: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM commands WHERE LOWER(name) = LOWER(?)", (name.strip(),)
            ).fetchone()
            return self._hydrate_command(row) if row else None

    def _hydrate_command(self, row: sqlite3.Row) -> dict[str, Any]:
        cid = row["id"]
        roles = self._conn.execute(
            """
            SELECT r.id, r.name
            FROM roles r
            JOIN role_commands rc ON rc.role_id = r.id
            WHERE rc.command_id = ?
            ORDER BY LOWER(r.name) ASC
            """,
            (cid,),
        ).fetchall()
        try:
            cfg = json.loads(row["config_json"])
        except json.JSONDecodeError:
            cfg = {}
        return {
            "id": cid,
            "name": row["name"],
            "description": row["description"],
            "enabled": bool(row["enabled"]),
            "action_type": row["action_type"],
            "config": cfg,
            "cooldown_seconds": row["cooldown_seconds"],
            "reply_enabled": bool(row["reply_enabled"]),
            "requires_confirmation": bool(row["requires_confirmation"]),
            "arg_validation_regex": row["arg_validation_regex"] or "",
            "arg_allowed_values": row["arg_allowed_values"] or "",
            "role_ids": [r["id"] for r in roles],
            "roles": [{"id": r["id"], "name": r["name"]} for r in roles],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_command(
        self,
        name: str,
        description: str,
        enabled: bool,
        action_type: str,
        config: dict[str, Any],
        cooldown_seconds: int,
        reply_enabled: bool,
        role_ids: list[int] | None = None,
        requires_confirmation: bool = False,
        arg_validation_regex: str = "",
        arg_allowed_values: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO commands
                    (name, description, enabled, action_type, config_json, cooldown_seconds, reply_enabled,
                     requires_confirmation, arg_validation_regex, arg_allowed_values, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip().lower(),
                    description,
                    1 if enabled else 0,
                    action_type,
                    json.dumps(config),
                    cooldown_seconds,
                    1 if reply_enabled else 0,
                    1 if requires_confirmation else 0,
                    arg_validation_regex.strip(),
                    arg_allowed_values.strip(),
                    now,
                    now,
                ),
            )
            cmd_id = int(cur.lastrowid)
            if role_ids is not None:
                self._set_command_roles_unlocked(cmd_id, role_ids)
            self._conn.commit()
            return self.get_command(cmd_id)  # type: ignore[return-value]

    def update_command(
        self,
        command_id: int,
        name: str | None = None,
        description: str | None = None,
        enabled: bool | None = None,
        action_type: str | None = None,
        config: dict[str, Any] | None = None,
        cooldown_seconds: int | None = None,
        reply_enabled: bool | None = None,
        role_ids: list[int] | None = None,
        requires_confirmation: bool | None = None,
        arg_validation_regex: str | None = None,
        arg_allowed_values: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute("SELECT * FROM commands WHERE id = ?", (command_id,)).fetchone()
            if not existing:
                return None
            new_name = name.strip().lower() if name is not None else existing["name"]
            new_desc = description if description is not None else existing["description"]
            new_enabled = (1 if enabled else 0) if enabled is not None else existing["enabled"]
            new_type = action_type if action_type is not None else existing["action_type"]
            new_cfg = json.dumps(config) if config is not None else existing["config_json"]
            new_cd = cooldown_seconds if cooldown_seconds is not None else existing["cooldown_seconds"]
            new_reply = (1 if reply_enabled else 0) if reply_enabled is not None else existing["reply_enabled"]
            new_confirm = (
                (1 if requires_confirmation else 0)
                if requires_confirmation is not None
                else existing["requires_confirmation"]
            )
            new_regex = (
                arg_validation_regex.strip()
                if arg_validation_regex is not None
                else existing["arg_validation_regex"]
            )
            new_allowed = (
                arg_allowed_values.strip()
                if arg_allowed_values is not None
                else existing["arg_allowed_values"]
            )
            now = utc_now_iso()
            self._conn.execute(
                """
                UPDATE commands
                SET name = ?, description = ?, enabled = ?, action_type = ?, config_json = ?,
                    cooldown_seconds = ?, reply_enabled = ?, requires_confirmation = ?,
                    arg_validation_regex = ?, arg_allowed_values = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_desc,
                    new_enabled,
                    new_type,
                    new_cfg,
                    new_cd,
                    new_reply,
                    new_confirm,
                    new_regex,
                    new_allowed,
                    now,
                    command_id,
                ),
            )
            if role_ids is not None:
                self._set_command_roles_unlocked(command_id, role_ids)
            self._conn.commit()
            return self.get_command(command_id)

    def delete_command(self, command_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM commands WHERE id = ?", (command_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def _set_command_roles_unlocked(self, command_id: int, role_ids: list[int]) -> None:
        self._conn.execute("DELETE FROM role_commands WHERE command_id = ?", (command_id,))
        for rid in sorted(set(role_ids)):
            self._conn.execute(
                "INSERT OR IGNORE INTO role_commands (role_id, command_id) VALUES (?, ?)",
                (rid, command_id),
            )

    # ------------------------------------------------------------------
    # Authorization (strictly role-based)
    # ------------------------------------------------------------------
    def is_client_authorized(self, client_id: int, command_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1
                FROM client_roles cr
                JOIN role_commands rc ON rc.role_id = cr.role_id
                WHERE cr.client_id = ? AND rc.command_id = ?
                LIMIT 1
                """,
                (client_id, command_id),
            ).fetchone()
            return row is not None

    def get_authorized_commands_for_client(self, client_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT DISTINCT c.*
                FROM commands c
                JOIN role_commands rc ON rc.command_id = c.id
                JOIN client_roles cr ON cr.role_id = rc.role_id
                WHERE cr.client_id = ? AND c.enabled = 1
                ORDER BY LOWER(c.name) ASC
                """,
                (client_id,),
            ).fetchall()
            return [self._hydrate_command(r) for r in rows]

    # ------------------------------------------------------------------
    # Audit Logs
    # ------------------------------------------------------------------
    def add_audit_log(
        self,
        *,
        direction: str,
        status: str,
        sender_key: str | None = None,
        sender_name: str | None = None,
        client_id: int | None = None,
        raw_text: str | None = None,
        command_name: str | None = None,
        args: str | None = None,
        reply_text: str | None = None,
        duration_ms: int | None = None,
        snr: float | None = None,
        path_len: int | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        meta_json = json.dumps(meta) if meta else None
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO audit_logs
                    (timestamp, direction, sender_key, sender_name, client_id, raw_text,
                     command_name, args, status, reply_text, duration_ms, snr, path_len, meta_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    direction,
                    sender_key,
                    sender_name,
                    client_id,
                    raw_text,
                    command_name,
                    args,
                    status,
                    reply_text,
                    duration_ms,
                    snr,
                    path_len,
                    meta_json,
                ),
            )
            log_id = int(cur.lastrowid)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM audit_logs WHERE id = ?", (log_id,)).fetchone()
            return self._row_to_log(row)

    def list_audit_logs(
        self,
        limit: int = 100,
        status: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(500, limit))
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if search:
            like = f"%{search}%"
            clauses.append(
                "(COALESCE(sender_name,'') LIKE ? OR COALESCE(sender_key,'') LIKE ? OR "
                "COALESCE(raw_text,'') LIKE ? OR COALESCE(command_name,'') LIKE ? OR COALESCE(reply_text,'') LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_log(r) for r in rows]

    def clear_audit_logs(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM audit_logs")
            self._conn.commit()
            return cur.rowcount

    def get_summary_counts(self) -> dict[str, int]:
        with self._lock:
            return {
                "clients_total": self._conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0],
                "clients_enabled": self._conn.execute("SELECT COUNT(*) FROM clients WHERE enabled = 1").fetchone()[0],
                "roles_total": self._conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0],
                "commands_total": self._conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0],
                "commands_enabled": self._conn.execute("SELECT COUNT(*) FROM commands WHERE enabled = 1").fetchone()[0],
                "logs_total": self._conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0],
                "messages_total": self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
                "nodes_total": self._conn.execute("SELECT COUNT(*) FROM discovered_nodes").fetchone()[0],
            }

    # ------------------------------------------------------------------
    # Discovered Mesh Nodes (Map + Contacts)
    # ------------------------------------------------------------------
    def upsert_node(
        self,
        *,
        public_key: str,
        name: str | None = None,
        node_type: int | None = None,
        lat: float | None = None,
        lon: float | None = None,
        is_radio_contact: bool | None = None,
        out_path: str | None = None,
        out_path_len: int | None = None,
        out_path_hash_mode: int | None = None,
        last_snr: float | None = None,
        last_rssi: int | None = None,
        last_advert_ts: int | None = None,
        source: str = "advert",
        increment_advert: bool = False,
    ) -> dict[str, Any]:
        pkey = public_key.strip().lower()
        prefix = pkey[:12]
        now = utc_now_iso()

        # Treat (0.0, 0.0) as no GPS fix advertised
        valid_coords = (
            lat is not None
            and lon is not None
            and -90.0 <= lat <= 90.0
            and -180.0 <= lon <= 180.0
            and not (abs(lat) < 1e-6 and abs(lon) < 1e-6)
        )
        clean_lat = float(lat) if valid_coords else None
        clean_lon = float(lon) if valid_coords else None

        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM discovered_nodes WHERE public_key = ?", (pkey,)
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_nodes
                        (public_key, pubkey_prefix, name, node_type, lat, lon, is_radio_contact,
                         out_path, out_path_len, out_path_hash_mode, last_snr, last_rssi,
                         last_advert_ts, last_seen_at, advert_count, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pkey,
                        prefix,
                        (name or "").strip(),
                        int(node_type) if node_type is not None else 0,
                        clean_lat,
                        clean_lon,
                        1 if is_radio_contact else 0,
                        out_path or "",
                        int(out_path_len) if out_path_len is not None else -1,
                        int(out_path_hash_mode) if out_path_hash_mode is not None else 0,
                        last_snr,
                        last_rssi,
                        last_advert_ts,
                        now,
                        1,
                        source,
                    ),
                )
            else:
                new_name = (name or "").strip() or existing["name"]
                new_type = int(node_type) if (node_type is not None and node_type > 0) else existing["node_type"]
                new_lat = clean_lat if clean_lat is not None else existing["lat"]
                new_lon = clean_lon if clean_lon is not None else existing["lon"]
                new_contact = (
                    (1 if is_radio_contact else 0)
                    if is_radio_contact is not None
                    else existing["is_radio_contact"]
                )
                new_path = out_path if out_path is not None else existing["out_path"]
                new_path_len = int(out_path_len) if out_path_len is not None else existing["out_path_len"]
                new_hash_mode = (
                    int(out_path_hash_mode)
                    if out_path_hash_mode is not None
                    else existing["out_path_hash_mode"]
                )
                new_snr = last_snr if last_snr is not None else existing["last_snr"]
                new_rssi = last_rssi if last_rssi is not None else existing["last_rssi"]
                new_adv_ts = last_advert_ts if last_advert_ts is not None else existing["last_advert_ts"]
                new_count = existing["advert_count"] + (1 if increment_advert else 0)
                self._conn.execute(
                    """
                    UPDATE discovered_nodes
                    SET name = ?, node_type = ?, lat = ?, lon = ?, is_radio_contact = ?,
                        out_path = ?, out_path_len = ?, out_path_hash_mode = ?,
                        last_snr = ?, last_rssi = ?, last_advert_ts = ?,
                        last_seen_at = ?, advert_count = ?, source = ?
                    WHERE public_key = ?
                    """,
                    (
                        new_name,
                        new_type,
                        new_lat,
                        new_lon,
                        new_contact,
                        new_path,
                        new_path_len,
                        new_hash_mode,
                        new_snr,
                        new_rssi,
                        new_adv_ts,
                        now,
                        new_count,
                        source or existing["source"],
                        pkey,
                    ),
                )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM discovered_nodes WHERE public_key = ?", (pkey,)
            ).fetchone()
            return self._hydrate_node(row)

    def sync_radio_contacts(self, contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Sync full contact list from the companion radio into discovered_nodes."""
        radio_keys: set[str] = set()
        results: list[dict[str, Any]] = []
        for c in contacts:
            pkey = str(c.get("public_key") or "").strip().lower()
            if len(pkey) < 12:
                continue
            radio_keys.add(pkey)
            results.append(
                self.upsert_node(
                    public_key=pkey,
                    name=c.get("adv_name") or "",
                    node_type=c.get("type"),
                    lat=c.get("adv_lat"),
                    lon=c.get("adv_lon"),
                    is_radio_contact=True,
                    out_path=c.get("out_path") or "",
                    out_path_len=c.get("out_path_len"),
                    out_path_hash_mode=c.get("out_path_hash_mode"),
                    last_advert_ts=c.get("last_advert"),
                    source=str(c.get("source") or "radio_contact"),
                )
            )
        # Clear is_radio_contact flag for nodes no longer on the radio's contact table
        if radio_keys:
            with self._lock:
                placeholders = ",".join("?" for _ in radio_keys)
                self._conn.execute(
                    f"UPDATE discovered_nodes SET is_radio_contact = 0 WHERE public_key NOT IN ({placeholders})",
                    list(radio_keys),
                )
                self._conn.commit()
        return results

    def list_nodes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM discovered_nodes ORDER BY last_seen_at DESC"
            ).fetchall()
            clients_by_prefix = {c["pubkey_prefix"]: c for c in self.list_clients()}
            return [self._hydrate_node(r, clients_by_prefix) for r in rows]

    def delete_node(self, public_key: str) -> bool:
        pkey = public_key.strip().lower()
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM discovered_nodes WHERE public_key = ? OR pubkey_prefix = ?",
                (pkey, pkey[:12]),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def clear_discovered_nodes(self, keep_contacts: bool = True) -> int:
        with self._lock:
            if keep_contacts:
                cur = self._conn.execute("DELETE FROM discovered_nodes WHERE is_radio_contact = 0")
            else:
                cur = self._conn.execute("DELETE FROM discovered_nodes")
            self._conn.commit()
            return cur.rowcount

    def prune_stale_nodes(self, max_age_days: int) -> int:
        """Delete non-contact discovered nodes not seen within max_age_days."""
        if max_age_days <= 0:
            return 0
        from datetime import timedelta

        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM discovered_nodes WHERE is_radio_contact = 0 AND last_seen_at < ?",
                (cutoff,),
            )
            self._conn.commit()
            return cur.rowcount

    def get_enabled_clients_for_role(self, role_ref: int | str) -> list[dict[str, Any]]:
        """Return all enabled clients belonging to a role (by ID or case-insensitive name)."""
        with self._lock:
            if isinstance(role_ref, int) or str(role_ref).isdigit():
                role_row = self._conn.execute(
                    "SELECT id FROM roles WHERE id = ?", (int(role_ref),)
                ).fetchone()
            else:
                role_row = self._conn.execute(
                    "SELECT id FROM roles WHERE LOWER(name) = LOWER(?)", (str(role_ref).strip(),)
                ).fetchone()
            if not role_row:
                return []
            rows = self._conn.execute(
                """
                SELECT cl.*
                FROM clients cl
                JOIN client_roles cr ON cr.client_id = cl.id
                WHERE cr.role_id = ? AND cl.enabled = 1
                ORDER BY LOWER(cl.name) ASC
                """,
                (role_row["id"],),
            ).fetchall()
            return [self._hydrate_client(r) for r in rows]

    # ------------------------------------------------------------------
    # Config Backup / Export & Import (excludes secrets)
    # ------------------------------------------------------------------
    def export_config(self) -> dict[str, Any]:
        settings = self.get_settings()
        for secret_key in ("ha_token", "ble_pin", "alert_webhook_token"):
            settings.pop(secret_key, None)
        return {
            "version": 1,
            "exported_at": utc_now_iso(),
            "settings": settings,
            "roles": [
                {
                    "name": r["name"],
                    "description": r["description"],
                }
                for r in self.list_roles()
            ],
            "commands": [
                {
                    "name": c["name"],
                    "description": c["description"],
                    "enabled": c["enabled"],
                    "action_type": c["action_type"],
                    "config": c["config"],
                    "cooldown_seconds": c["cooldown_seconds"],
                    "reply_enabled": c["reply_enabled"],
                    "requires_confirmation": c["requires_confirmation"],
                    "arg_validation_regex": c["arg_validation_regex"],
                    "arg_allowed_values": c["arg_allowed_values"],
                    "roles": [r["name"] for r in c["roles"]],
                }
                for c in self.list_commands()
            ],
            "clients": [
                {
                    "name": cl["name"],
                    "public_key": cl["public_key"],
                    "enabled": cl["enabled"],
                    "notes": cl["notes"],
                    "roles": [r["name"] for r in cl["roles"]],
                }
                for cl in self.list_clients()
            ],
        }

    def import_config(self, data: dict[str, Any]) -> dict[str, int]:
        """Upsert roles, commands, clients, and non-secret settings from an export JSON."""
        counts = {"roles": 0, "commands": 0, "clients": 0, "settings": 0}
        secret_keys = {"ha_token", "ble_pin", "alert_webhook_token"}

        raw_settings = data.get("settings")
        if isinstance(raw_settings, dict):
            safe_settings = {
                k: v for k, v in raw_settings.items() if k in DEFAULT_SETTINGS and k not in secret_keys
            }
            if safe_settings:
                self.update_settings(safe_settings)
                counts["settings"] = len(safe_settings)

        # 1. Roles
        role_name_to_id: dict[str, int] = {r["name"].lower(): r["id"] for r in self.list_roles()}
        for r in data.get("roles") or []:
            rname = str(r.get("name") or "").strip()
            if not rname:
                continue
            rdesc = str(r.get("description") or "")
            if rname.lower() in role_name_to_id:
                self.update_role(role_name_to_id[rname.lower()], description=rdesc)
            else:
                created = self.create_role(rname, rdesc, [])
                role_name_to_id[rname.lower()] = created["id"]
            counts["roles"] += 1

        # 2. Commands
        for c in data.get("commands") or []:
            cname = str(c.get("name") or "").strip().lower()
            if not cname:
                continue
            r_ids = [
                role_name_to_id[rn.lower()]
                for rn in (c.get("roles") or [])
                if isinstance(rn, str) and rn.lower() in role_name_to_id
            ]
            existing = self.get_command_by_name(cname)
            if existing:
                self.update_command(
                    existing["id"],
                    description=str(c.get("description") or ""),
                    enabled=bool(c.get("enabled", True)),
                    action_type=str(c.get("action_type") or existing["action_type"]),
                    config=c.get("config") if isinstance(c.get("config"), dict) else existing["config"],
                    cooldown_seconds=int(c.get("cooldown_seconds") or 0),
                    reply_enabled=bool(c.get("reply_enabled", True)),
                    requires_confirmation=bool(c.get("requires_confirmation", False)),
                    arg_validation_regex=str(c.get("arg_validation_regex") or ""),
                    arg_allowed_values=str(c.get("arg_allowed_values") or ""),
                    role_ids=r_ids,
                )
            else:
                self.create_command(
                    name=cname,
                    description=str(c.get("description") or ""),
                    enabled=bool(c.get("enabled", True)),
                    action_type=str(c.get("action_type") or "template"),
                    config=c.get("config") if isinstance(c.get("config"), dict) else {},
                    cooldown_seconds=int(c.get("cooldown_seconds") or 0),
                    reply_enabled=bool(c.get("reply_enabled", True)),
                    role_ids=r_ids,
                    requires_confirmation=bool(c.get("requires_confirmation", False)),
                    arg_validation_regex=str(c.get("arg_validation_regex") or ""),
                    arg_allowed_values=str(c.get("arg_allowed_values") or ""),
                )
            counts["commands"] += 1

        # 3. Clients
        for cl in data.get("clients") or []:
            pkey = str(cl.get("public_key") or "").strip().lower()
            clname = str(cl.get("name") or "").strip()
            if not clname or len(pkey) not in (12, 64):
                continue
            r_ids = [
                role_name_to_id[rn.lower()]
                for rn in (cl.get("roles") or [])
                if isinstance(rn, str) and rn.lower() in role_name_to_id
            ]
            existing = self.find_client_by_key(pkey)
            if existing:
                self.update_client(
                    existing["id"],
                    name=clname,
                    public_key=pkey,
                    enabled=bool(cl.get("enabled", True)),
                    notes=str(cl.get("notes") or ""),
                    role_ids=r_ids,
                )
            else:
                self.create_client(
                    name=clname,
                    public_key=pkey,
                    enabled=bool(cl.get("enabled", True)),
                    notes=str(cl.get("notes") or ""),
                    role_ids=r_ids,
                )
            counts["clients"] += 1

        return counts

    def _hydrate_node(
        self,
        row: sqlite3.Row,
        clients_by_prefix: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        type_names = {
            0: "unknown",
            1: "chat",
            2: "repeater",
            3: "room_server",
            4: "sensor",
        }
        prefix = row["pubkey_prefix"]
        cl = (
            clients_by_prefix.get(prefix)
            if clients_by_prefix is not None
            else self.find_client_by_key(prefix)
        )
        ntype = int(row["node_type"] or 0)
        is_radio = bool(row["is_radio_contact"])
        return {
            "public_key": row["public_key"],
            "pubkey_prefix": prefix,
            "name": row["name"] or f"Node-{prefix[:6]}",
            "node_type": ntype,
            "node_type_name": type_names.get(ntype, "unknown"),
            "lat": row["lat"],
            "lon": row["lon"],
            "has_location": row["lat"] is not None and row["lon"] is not None,
            "is_radio_contact": is_radio,
            "is_allowed_client": cl is not None and bool(cl["enabled"]),
            "is_contact": is_radio or (cl is not None),
            "client_id": cl["id"] if cl else None,
            "client_roles": [r["name"] for r in cl["roles"]] if cl else [],
            "out_path": row["out_path"] or "",
            "out_path_len": int(row["out_path_len"]) if row["out_path_len"] is not None else -1,
            "out_path_hash_mode": int(row["out_path_hash_mode"] or 0),
            "last_snr": row["last_snr"],
            "last_rssi": row["last_rssi"],
            "last_advert_ts": row["last_advert_ts"],
            "last_seen_at": row["last_seen_at"],
            "advert_count": int(row["advert_count"] or 1),
            "source": row["source"] or "advert",
        }

    # ------------------------------------------------------------------
    # Chat Messages (Channels + Direct Messages)
    # ------------------------------------------------------------------
    def add_message(
        self,
        *,
        kind: str,
        direction: str,
        sender_name: str,
        text: str,
        channel_idx: int | None = None,
        channel_name: str | None = None,
        peer_key: str | None = None,
        snr: float | None = None,
        path_len: int | None = None,
        is_command: bool = False,
        command_status: str | None = None,
        simulated: bool = False,
        reply_to_msg_id: int | None = None,
        repeats: list[dict[str, Any]] | None = None,
        acked: bool | None = None,
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        norm_key = peer_key.strip().lower() if peer_key else None
        norm_prefix = norm_key[:12] if norm_key else None
        rep_list = list(repeats or [])[:50]
        acked_val = None if acked is None else (1 if acked else 0)
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO messages
                    (timestamp, kind, direction, channel_idx, channel_name, peer_key, peer_prefix,
                     sender_name, text, snr, path_len, is_command, command_status, simulated,
                     reply_to_msg_id, repeat_count, repeats_json, acked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    kind,
                    direction,
                    channel_idx,
                    channel_name,
                    norm_key,
                    norm_prefix,
                    sender_name,
                    text,
                    snr,
                    path_len,
                    1 if is_command else 0,
                    command_status,
                    1 if simulated else 0,
                    reply_to_msg_id,
                    len(rep_list),
                    json.dumps(rep_list),
                    acked_val,
                ),
            )
            mid = int(cur.lastrowid)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
            return self._row_to_message(row)

    def record_message_repeat(self, msg_id: int, repeat: dict[str, Any]) -> dict[str, Any] | None:
        """Append a heard flood-repeat echo to an outbound message and increment repeat_count."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
            if row is None:
                return None
            try:
                reps = json.loads(row["repeats_json"]) if row["repeats_json"] else []
                if not isinstance(reps, list):
                    reps = []
            except json.JSONDecodeError:
                reps = []
            if len(reps) < 50:
                reps.append(repeat)
            new_count = int(row["repeat_count"] or 0) + 1
            self._conn.execute(
                "UPDATE messages SET repeat_count = ?, repeats_json = ? WHERE id = ?",
                (new_count, json.dumps(reps), msg_id),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
            return self._row_to_message(updated) if updated is not None else None

    def list_messages(
        self,
        *,
        kind: str | None = None,
        channel_idx: int | None = None,
        peer_key: str | None = None,
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(500, limit))
        clauses: list[str] = []
        params: list[Any] = []
        if kind in ("channel", "dm"):
            clauses.append("kind = ?")
            params.append(kind)
        if channel_idx is not None:
            clauses.append("channel_idx = ?")
            params.append(channel_idx)
        if peer_key:
            prefix = peer_key.strip().lower()[:12]
            clauses.append("peer_prefix = ?")
            params.append(prefix)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM messages {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
            # Return oldest-first for chat display
            return [self._row_to_message(r) for r in reversed(rows)]

    def list_conversations(self, radio_channels: list[dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            # 1. Channels: merge radio channels + any channels in DB history
            chan_map: dict[int, dict[str, Any]] = {}
            for ch in radio_channels:
                idx = int(ch.get("channel_idx", 0))
                chan_map[idx] = {
                    "channel_idx": idx,
                    "name": str(ch.get("name") or ("Public" if idx == 0 else f"Channel {idx}")),
                    "message_count": 0,
                    "last_message": None,
                    "last_sender": None,
                    "last_timestamp": None,
                }
            if 0 not in chan_map:
                chan_map[0] = {
                    "channel_idx": 0,
                    "name": "Public",
                    "message_count": 0,
                    "last_message": None,
                    "last_sender": None,
                    "last_timestamp": None,
                }

            chan_rows = self._conn.execute(
                """
                SELECT m.channel_idx, m.channel_name, m.sender_name, m.text, m.timestamp, stats.cnt
                FROM (
                    SELECT channel_idx, MAX(id) AS max_id, COUNT(*) AS cnt
                    FROM messages
                    WHERE kind = 'channel' AND channel_idx IS NOT NULL
                    GROUP BY channel_idx
                ) stats
                JOIN messages m ON m.id = stats.max_id
                """
            ).fetchall()
            for r in chan_rows:
                idx = int(r["channel_idx"])
                entry = chan_map.setdefault(
                    idx,
                    {
                        "channel_idx": idx,
                        "name": r["channel_name"] or ("Public" if idx == 0 else f"Channel {idx}"),
                        "message_count": 0,
                        "last_message": None,
                        "last_sender": None,
                        "last_timestamp": None,
                    },
                )
                entry["message_count"] = r["cnt"]
                entry["last_message"] = r["text"]
                entry["last_sender"] = r["sender_name"]
                entry["last_timestamp"] = r["timestamp"]

            channels = sorted(chan_map.values(), key=lambda c: c["channel_idx"])

            # 2. DMs: merge registered clients + any peer_prefix seen in messages
            clients = self.list_clients()
            dm_map: dict[str, dict[str, Any]] = {}
            for cl in clients:
                dm_map[cl["pubkey_prefix"]] = {
                    "peer_key": cl["public_key"],
                    "peer_prefix": cl["pubkey_prefix"],
                    "name": cl["name"],
                    "registered": True,
                    "client_id": cl["id"],
                    "enabled": cl["enabled"],
                    "roles": [r["name"] for r in cl["roles"]],
                    "last_snr": cl["last_snr"],
                    "message_count": 0,
                    "last_message": None,
                    "last_direction": None,
                    "last_timestamp": None,
                }

            dm_rows = self._conn.execute(
                """
                SELECT m.peer_key, m.peer_prefix, m.sender_name, m.text, m.direction, m.timestamp, m.snr, stats.cnt
                FROM (
                    SELECT peer_prefix, MAX(id) AS max_id, COUNT(*) AS cnt
                    FROM messages
                    WHERE kind = 'dm' AND peer_prefix IS NOT NULL
                    GROUP BY peer_prefix
                ) stats
                JOIN messages m ON m.id = stats.max_id
                """
            ).fetchall()
            for r in dm_rows:
                prefix = r["peer_prefix"]
                entry = dm_map.get(prefix)
                if entry is None:
                    entry = {
                        "peer_key": r["peer_key"] or prefix,
                        "peer_prefix": prefix,
                        "name": r["sender_name"] if r["direction"] == "inbound" else f"Node-{prefix[:6]}",
                        "registered": False,
                        "client_id": None,
                        "enabled": False,
                        "roles": [],
                        "last_snr": r["snr"],
                        "message_count": 0,
                        "last_message": None,
                        "last_direction": None,
                        "last_timestamp": None,
                    }
                    dm_map[prefix] = entry
                entry["message_count"] = r["cnt"]
                entry["last_message"] = r["text"]
                entry["last_direction"] = r["direction"]
                entry["last_timestamp"] = r["timestamp"]
                if r["snr"] is not None:
                    entry["last_snr"] = r["snr"]

            dms = sorted(
                dm_map.values(),
                key=lambda d: (d["last_timestamp"] or "", d["name"].lower()),
                reverse=True,
            )
            return {"channels": channels, "dms": dms}

    def clear_messages(
        self,
        *,
        kind: str | None = None,
        channel_idx: int | None = None,
        peer_key: str | None = None,
    ) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if kind in ("channel", "dm"):
            clauses.append("kind = ?")
            params.append(kind)
        if channel_idx is not None:
            clauses.append("channel_idx = ?")
            params.append(channel_idx)
        if peer_key:
            clauses.append("peer_prefix = ?")
            params.append(peer_key.strip().lower()[:12])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            cur = self._conn.execute(f"DELETE FROM messages {where}", params)
            self._conn.commit()
            return cur.rowcount

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> dict[str, Any]:
        repeats: list[dict[str, Any]] = []
        raw_reps = row["repeats_json"] if "repeats_json" in row.keys() else None
        if raw_reps:
            try:
                parsed = json.loads(raw_reps)
                if isinstance(parsed, list):
                    repeats = parsed
            except json.JSONDecodeError:
                repeats = []
        raw_acked = row["acked"] if "acked" in row.keys() else None
        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "kind": row["kind"],
            "direction": row["direction"],
            "channel_idx": row["channel_idx"],
            "channel_name": row["channel_name"],
            "peer_key": row["peer_key"],
            "peer_prefix": row["peer_prefix"],
            "sender_name": row["sender_name"],
            "text": row["text"],
            "snr": row["snr"],
            "path_len": row["path_len"],
            "is_command": bool(row["is_command"]),
            "command_status": row["command_status"],
            "simulated": bool(row["simulated"]),
            "reply_to_msg_id": row["reply_to_msg_id"],
            "repeat_count": int(row["repeat_count"] or 0) if "repeat_count" in row.keys() else 0,
            "repeats": repeats,
            "acked": None if raw_acked is None else bool(raw_acked),
        }

    @staticmethod
    def _row_to_log(row: sqlite3.Row) -> dict[str, Any]:
        meta = None
        if row["meta_json"]:
            try:
                meta = json.loads(row["meta_json"])
            except json.JSONDecodeError:
                meta = None
        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "direction": row["direction"],
            "sender_key": row["sender_key"],
            "sender_name": row["sender_name"],
            "client_id": row["client_id"],
            "raw_text": row["raw_text"],
            "command_name": row["command_name"],
            "args": row["args"],
            "status": row["status"],
            "reply_text": row["reply_text"],
            "duration_ms": row["duration_ms"],
            "snr": row["snr"],
            "path_len": row["path_len"],
            "meta": meta,
        }
