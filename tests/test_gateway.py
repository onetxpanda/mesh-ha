"""End-to-end and unit tests for MeshCore Command Gateway."""

from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from mesh_gateway.chunker import chunk_message
from mesh_gateway.config import AppConfig
from mesh_gateway.server import create_app
from mesh_gateway.traffic import MessageDeduplicator
from mesh_gateway.transport import (
    BaseMeshTransport,
    IncomingChannelMessage,
    IncomingMessage,
    IncomingNodeDiscovery,
    IncomingRfPacket,
)


class _StubTransport(BaseMeshTransport):
    """Test-only transport stub for exercising dispatcher & API without physical RF hardware."""

    mode = "serial"

    def __init__(self, on_message, on_status_change, on_channel_message, on_node_discovered=None, on_rf_packet=None) -> None:
        super().__init__(on_message, on_status_change, on_channel_message, on_node_discovered, on_rf_packet)
        self._connected = True
        self.sent_dms: list[tuple[str, str]] = []
        self.sent_channels: list[tuple[int, str]] = []
        self.adverts: list[bool] = []
        self._channels = [
            {"channel_idx": 0, "name": "Public"},
            {"channel_idx": 1, "name": "#ops"},
        ]
        self._contacts = [
            {
                "public_key": "deadbeefcafe0123456789abcdef0123deadbeefcafe0123456789abcdef0123",
                "pubkey_prefix": "deadbeefcafe",
                "adv_name": "Rooftop-Repeater",
                "type": 2,
                "adv_lat": 37.7749,
                "adv_lon": -122.4194,
                "out_path": "",
                "out_path_len": 0,
                "out_path_hash_mode": 0,
                "last_advert": int(time.time()),
                "source": "serial_radio",
            }
        ]

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def send_message(
        self,
        destination_key: str,
        text: str,
        use_retry: bool = True,
        max_attempts: int = 2,
        max_flood_attempts: int = 1,
    ) -> dict[str, Any]:
        self.sent_dms.append((destination_key, text))
        return {"destination": destination_key, "text": text, "acked": True}

    async def send_channel_message(self, channel_idx: int, text: str) -> dict[str, Any]:
        self.sent_channels.append((channel_idx, text))
        return {"channel_idx": channel_idx, "text": text}

    async def get_contacts(self, refresh: bool = False) -> list[dict[str, Any]]:
        return list(self._contacts)

    async def get_channels(self, refresh: bool = False) -> list[dict[str, Any]]:
        return list(self._channels)

    async def send_advert(self, flood: bool = True) -> dict[str, Any]:
        self.adverts.append(flood)
        return {"ok": True, "flood": flood}

    async def sync_clock(self) -> dict[str, Any]:
        return {"ok": True, "timestamp": int(time.time())}

    async def set_identity(
        self, name: str | None = None, lat: float | None = None, lon: float | None = None
    ) -> dict[str, Any]:
        self._identity = {"name": name, "lat": lat, "lon": lon}
        return self.get_status()

    async def set_device_pin(self, pin: int) -> dict[str, Any]:
        self._device_pin = pin
        return {"ok": True, "dynamic": pin == 0}

    async def reboot_device(self) -> dict[str, Any]:
        self._rebooted = True
        return {"ok": True}

    async def set_radio_params(
        self,
        *,
        freq: float,
        bw: float,
        sf: int,
        cr: int,
        tx_power: int | None = None,
    ) -> dict[str, Any]:
        self._rf = {"freq": freq, "bw": bw, "sf": sf, "cr": cr, "tx_power": tx_power}
        return self.get_status()

    async def export_contact_uri(self, key: str | None = None) -> str:
        return "meshcore://11223344556677889900aabbccddeeff"

    async def import_contact_uri(self, uri: str) -> dict[str, Any]:
        return {"ok": True, "uri": uri}

    async def ensure_contact(self, *, public_key: str, name: str, node_type: int = 1) -> dict[str, Any]:
        pub = public_key.lower()
        if any(c["public_key"].lower() == pub for c in self._contacts):
            return {"ok": True, "added": False, "already_present": True}
        self._contacts.append(
            {
                "public_key": pub,
                "pubkey_prefix": pub[:12],
                "adv_name": name,
                "type": node_type,
                "adv_lat": 0.0,
                "adv_lon": 0.0,
                "out_path": "",
                "out_path_len": -1,
                "out_path_hash_mode": 0,
                "last_advert": int(time.time()),
                "source": "serial_radio",
            }
        )
        return {"ok": True, "added": True}

    async def set_channel(self, channel_idx: int, name: str, secret_hex: str | None = None) -> dict[str, Any]:
        self._channels = [c for c in self._channels if c["channel_idx"] != channel_idx]
        self._channels.append({"channel_idx": channel_idx, "name": name})
        return {"ok": True, "channels": self._channels}

    async def delete_channel(self, channel_idx: int) -> dict[str, Any]:
        self._channels = [c for c in self._channels if c["channel_idx"] != channel_idx]
        return {"ok": True, "channels": self._channels}

    async def remove_contact(self, key: str) -> dict[str, Any]:
        return {"ok": True}

    async def reset_contact_path(self, key: str) -> dict[str, Any]:
        return {"ok": True}

    async def discover_contact_path(self, key: str) -> dict[str, Any]:
        return {"ok": True, "result": {"path_len": 1}}

    async def request_contact_status(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        return {"ok": True, "status": {"bat": 4120, "noise_floor": -118}}

    async def request_contact_telemetry(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        return {"ok": True, "telemetry": {"lpp": [{"type": "temperature", "value": 21.5}]}}

    async def trace_path(self, path_hex: str = "", timeout: float = 12.0) -> dict[str, Any]:
        return {"ok": True, "trace": {"hops": [path_hex]}}

    async def export_radio_backup(self, include_private_key: bool = True) -> dict[str, Any]:
        return {
            "format": "meshcore_radio_backup",
            "version": 1,
            "exported_at": "2026-12-24T20:00:00+00:00",
            "device": {
                "firmware": "v1.19.0",
                "model": "Heltec T114",
                "public_key": "11" * 32,
                "max_channels": 8,
                "transport_mode": "serial",
            },
            "identity": {
                "name": "Test-Gateway",
                "adv_type": 1,
                "adv_lat": 37.78,
                "adv_lon": -122.41,
                "private_key_hex": ("aa" * 64) if include_private_key else None,
                "private_key_status": "ok" if include_private_key else "skipped",
            },
            "radio_params": {"freq": 910.525, "bw": 62.5, "sf": 7, "cr": 5, "tx_power": 22},
            "other_params": {
                "manual_add_contacts": 0,
                "telemetry_mode_base": 2,
                "telemetry_mode_loc": 0,
                "telemetry_mode_env": 0,
                "adv_loc_policy": 0,
                "multi_acks": 1,
            },
            "ble_pin": None,
            "channels": [
                {"channel_idx": 0, "name": "Public", "secret_hex": "8b3387e9c5cdea6ac9e5edbaa115cd72"},
                {"channel_idx": 1, "name": "#ops", "secret_hex": "11" * 16},
            ],
            "contacts": list(self._contacts),
            "warnings": [],
        }

    async def restore_radio_backup(
        self,
        backup: dict[str, Any],
        *,
        restore_private_key: bool = True,
        restore_identity: bool = True,
        restore_radio_params: bool = True,
        restore_other_params: bool = True,
        restore_pin: bool = False,
        restore_channels: bool = True,
        restore_contacts: bool = True,
        reset_contact_paths: bool = False,
        sync_clock: bool = True,
    ) -> dict[str, Any]:
        self._restored_backup = backup
        restored_pin = int(backup["ble_pin"]) if (restore_pin and backup.get("ble_pin")) else None
        return {
            "ok": True,
            "applied": ["private_key", "identity", "radio_params", "channels", "contacts"],
            "skipped": [],
            "counts": {
                "channels": len(backup.get("channels") or []) if restore_channels else 0,
                "contacts": len(backup.get("contacts") or []) if restore_contacts else 0,
            },
            "errors": [],
            "reboot_recommended": bool(restore_private_key or restored_pin is not None),
            "restored_pin": restored_pin,
            "radio": self.get_status(),
        }

    def get_status(self) -> dict[str, Any]:
        return {
            "mode": "serial",
            "connected": self._connected,
            "endpoint": "/dev/ttyUSB0",
            "port": "/dev/ttyUSB0",
            "baudrate": 115200,
            "last_error": None,
            "uptime_seconds": 10,
            "self_info": {
                "name": "Test-Gateway",
                "public_key": "11" * 32,
                "pubkey_prefix": "11" * 6,
                "adv_type": 1,
                "adv_lat": 37.78,
                "adv_lon": -122.41,
            },
        }


def _dispatch_dm(
    tc: TestClient,
    sender_key: str,
    text: str,
    *,
    snr: float | None = 8.5,
    path_len: int | None = 0,
    ts: int | None = None,
) -> dict[str, Any]:
    dispatcher = tc.app.state.dispatcher  # type: ignore[attr-defined]
    msg = IncomingMessage(
        sender_key=sender_key,
        pubkey_prefix=sender_key[:12],
        sender_name=f"Node-{sender_key[:6]}",
        text=text,
        timestamp=ts if ts is not None else int(time.time() * 1000) % 2_000_000_000,
        snr=snr,
        path_len=path_len,
    )
    return asyncio.run(dispatcher.handle_incoming_message(msg))


def _dispatch_channel(
    tc: TestClient,
    channel_idx: int,
    sender_name: str,
    text: str,
    *,
    snr: float | None = 5.0,
    path_len: int | None = 1,
    ts: int | None = None,
) -> dict[str, Any]:
    dispatcher = tc.app.state.dispatcher  # type: ignore[attr-defined]
    msg = IncomingChannelMessage(
        channel_idx=channel_idx,
        channel_name="Public" if channel_idx == 0 else f"Channel {channel_idx}",
        sender_name=sender_name,
        text=text,
        raw_text=f"{sender_name}: {text}",
        timestamp=ts if ts is not None else int(time.time() * 1000) % 2_000_000_000,
        snr=snr,
        path_len=path_len,
    )
    return asyncio.run(dispatcher.handle_incoming_channel_message(msg))


@pytest.fixture()
def client(tmp_path: Path):
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    src_plugin = Path(__file__).resolve().parent.parent / "plugins" / "example_plugins.py"
    if src_plugin.exists():
        shutil.copy(src_plugin, plugins_dir / "example_plugins.py")

    cfg = AppConfig(
        host="127.0.0.1",
        port=8830,
        db_path=tmp_path / "mesh.db",
        plugins_dir=plugins_dir,
        trust_proxy_headers=True,
    )
    app = create_app(cfg)
    # Disable inter-TX sleep in unit tests and swap in the test-only transport stub
    app.state.db.update_settings({"chunk_delay_ms": 0, "traffic_min_tx_interval_ms": 0})
    app.state.dispatcher.reconfigure_traffic(app.state.db.get_settings())
    stub = _StubTransport(
        app.state.dispatcher.handle_incoming_message,
        app.state.dispatcher._on_transport_status,
        app.state.dispatcher.handle_incoming_channel_message,
    )
    with TestClient(app) as tc:
        app.state.dispatcher.transport_manager.transport = stub
        # Create two test clients (admin + viewer) via the real API
        roles = tc.get("/api/roles").json()["roles"]
        admin_role = next(r for r in roles if r["name"] == "admin")
        viewer_role = next(r for r in roles if r["name"] == "viewer")
        tc.post(
            "/api/clients",
            json={
                "name": "Admin-Handheld",
                "public_key": "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90",
                "enabled": True,
                "role_ids": [admin_role["id"]],
            },
        )
        tc.post(
            "/api/clients",
            json={
                "name": "Field-Viewer",
                "public_key": "f0e1d2c3b4a5968778695a4b3c2d1e0ff0e1d2c3b4a5968778695a4b3c2d1e0f",
                "enabled": True,
                "role_ids": [viewer_role["id"]],
            },
        )
        yield tc


def test_chunk_message_utf8_and_bounds():
    assert chunk_message("hello", max_bytes=140, max_chunks=3) == ["hello"]
    long_text = " ".join(f"word{i}" for i in range(80))
    chunks = chunk_message(long_text, max_bytes=80, max_chunks=3)
    assert len(chunks) == 3
    assert chunks[0].startswith("[1/3] ")
    assert chunks[2].endswith("...")
    for c in chunks:
        assert len(c.encode("utf-8")) <= 80

    emoji_text = "📡" * 40
    echunks = chunk_message(emoji_text, max_bytes=50, max_chunks=3)
    assert len(echunks) == 3
    for c in echunks:
        assert len(c.encode("utf-8")) <= 50


def test_simulator_removed_and_connection_modes(client: TestClient):
    # Simulator routes no longer exist
    assert client.post("/api/simulator/inject", json={}).status_code == 404
    assert client.post("/api/simulator/inject-channel", json={}).status_code == 404

    # Reverse-proxy identity parsing
    r_me = client.get(
        "/api/me",
        headers={
            "Remote-User": "alice",
            "Remote-Name": "Alice Admin",
            "Remote-Groups": "admins,users",
            "Remote-Email": "alice@example.com",
        },
    )
    assert r_me.status_code == 200
    assert r_me.json()["authenticated"] is True
    assert r_me.json()["groups"] == ["admins", "users"]

    # Mock transport mode is rejected by schema validation
    r_bad = client.put("/api/settings", json={"transport_mode": "mock"})
    assert r_bad.status_code == 422

    # Serial, TCP, and BLE settings persist cleanly and BLE PIN is masked
    r_tcp = client.put(
        "/api/settings",
        json={
            "transport_mode": "tcp",
            "tcp_host": "127.0.0.1",
            "tcp_port": 5000,
            "ble_address": "AA:BB:CC:DD:EE:FF",
            "ble_pin": "123456",
        },
    )
    assert r_tcp.status_code == 200
    s = r_tcp.json()["settings"]
    assert s["transport_mode"] == "tcp"
    assert s["tcp_host"] == "127.0.0.1"
    assert s["tcp_port"] == 5000
    assert s["ble_address"] == "AA:BB:CC:DD:EE:FF"
    assert s["ble_pin_set"] is True
    assert "ble_pin" not in s


def test_rbac_dispatch(client: TestClient):
    clients_list = client.get("/api/clients").json()["clients"]
    admin = next(c for c in clients_list if c["name"] == "Admin-Handheld")
    viewer = next(c for c in clients_list if c["name"] == "Field-Viewer")

    # 1. Unknown sender -> denied_unknown, silently ignored by default
    out = _dispatch_dm(client, "999988887777", "!ping", ts=1001)
    assert out["status"] == "denied_unknown"
    assert out["reply_chunks"] == []

    # 2. Viewer can run !ping and !help (help only lists viewer commands)
    out_ping = _dispatch_dm(client, viewer["pubkey_prefix"], "!ping", snr=7.5, ts=1002)
    assert out_ping["status"] == "ok"
    assert "pong" in out_ping["reply_text"]
    assert "7.5dB" in out_ping["reply_text"]

    out_help = _dispatch_dm(client, viewer["public_key"], "!help", ts=1003)
    assert "!ping" in out_help["reply_text"]
    assert "!uptime" not in out_help["reply_text"]

    # 3. Viewer is DENIED !uptime
    out_denied = _dispatch_dm(client, viewer["public_key"], "!uptime", ts=1004)
    assert out_denied["status"] == "denied_role"
    assert "Unauthorized" in out_denied["reply_text"]

    # 4. Admin IS allowed !uptime and !echo
    out_up = _dispatch_dm(client, admin["public_key"], "!uptime", ts=1005)
    assert out_up["status"] == "ok"
    assert "up" in out_up["reply_text"].lower()

    out_echo = _dispatch_dm(client, admin["public_key"], "!echo hello mesh", ts=1006)
    assert out_echo["status"] == "ok"
    assert out_echo["reply_text"] == "Echo: hello mesh"

    # 5. Disabling admin blocks them immediately
    client.put(f"/api/clients/{admin['id']}", json={"enabled": False})
    out_blocked = _dispatch_dm(client, admin["public_key"], "!ping", ts=1007)
    assert out_blocked["status"] == "denied_disabled"


def test_shell_quoting_and_cooldown_and_plugins(client: TestClient):
    roles = client.get("/api/roles").json()["roles"]
    admin_role = next(r for r in roles if r["name"] == "admin")
    clients_list = client.get("/api/clients").json()["clients"]
    admin = next(c for c in clients_list if c["name"] == "Admin-Handheld")

    created = client.post(
        "/api/commands",
        json={
            "name": "say",
            "description": "Safely echo quoted argument",
            "action_type": "shell",
            "config": {
                "command": "printf '%s' {args_quoted}",
                "shell": True,
                "allow_args": True,
                "timeout_seconds": 5,
            },
            "cooldown_seconds": 60,
            "role_ids": [admin_role["id"]],
        },
    )
    assert created.status_code == 201
    cmd_id = created.json()["command"]["id"]

    r1 = _dispatch_dm(client, admin["public_key"], "!say hi; echo INJECTED", ts=2001)
    assert r1["status"] == "ok"
    assert r1["reply_text"] == "hi; echo INJECTED"

    r2 = _dispatch_dm(client, admin["public_key"], "!say again", ts=2002)
    assert r2["status"] == "cooldown"

    rtest = client.post(f"/api/commands/{cmd_id}/test", json={"args": "dryrun"})
    assert rtest.status_code == 200
    assert rtest.json()["ok"] is True
    assert rtest.json()["output"] == "dryrun"

    plugin_src = (
        "from mesh_gateway.plugins import command_handler\n\n"
        "@command_handler('rev', 'Reverse input text')\n"
        "async def rev(ctx):\n"
        "    return ctx.args[::-1]\n"
    )
    put_p = client.put("/api/plugins/files/custom_test.py", json={"content": plugin_src})
    assert put_p.status_code == 200
    assert "custom_test:rev" in [h["id"] for h in put_p.json()["plugins"]["handlers"]]

    c_plug = client.post(
        "/api/commands",
        json={
            "name": "rev",
            "description": "Reverse string",
            "action_type": "plugin",
            "config": {"plugin": "custom_test:rev"},
            "role_ids": [admin_role["id"]],
        },
    )
    assert c_plug.status_code == 201

    r_rev = _dispatch_dm(client, admin["public_key"], "!rev meshcore", ts=2003)
    assert r_rev["status"] == "ok"
    assert r_rev["reply_text"] == "erochsem"


def test_prefix_uniqueness_and_radio_contacts(client: TestClient):
    r_dup = client.post(
        "/api/clients",
        json={"name": "Duplicate-Prefix", "public_key": "a1b2c3d4e5f6", "role_ids": []},
    )
    assert r_dup.status_code == 409

    r_contacts = client.get("/api/radio/contacts")
    assert r_contacts.status_code == 200
    contacts = r_contacts.json()["contacts"]
    by_prefix = {c["pubkey_prefix"]: c for c in contacts}
    assert by_prefix["deadbeefcafe"]["registered"] is False
    # 64-char Allowed Clients are automatically synced to the companion radio's contact list
    assert by_prefix["a1b2c3d4e5f6"]["registered"] is True
    assert by_prefix["f0e1d2c3b4a5"]["registered"] is True


def test_homeassistant_get_entity_and_command_ack(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    fake_states = {
        "sensor.living_room_temp": {
            "entity_id": "sensor.living_room_temp",
            "state": "71.4",
            "attributes": {
                "friendly_name": "Living Room Temp",
                "unit_of_measurement": "°F",
                "battery": 88,
            },
        },
        "lock.front_door": {
            "entity_id": "lock.front_door",
            "state": "unlocked",
            "attributes": {"friendly_name": "Front Door"},
        },
    }
    service_calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-ha-token-123"
        path = request.url.path
        if path == "/api/":
            return httpx.Response(200, json={"message": "API running."})
        if path == "/api/states":
            return httpx.Response(200, json=list(fake_states.values()))
        if path.startswith("/api/states/"):
            eid = path.removeprefix("/api/states/")
            if eid in fake_states:
                return httpx.Response(200, json=fake_states[eid])
            return httpx.Response(404, json={"message": "Not found"})
        if path.startswith("/api/services/"):
            import json as _json

            body = _json.loads(request.content.decode("utf-8"))
            service_calls.append((path, body))
            if path == "/api/services/lock/lock" and body.get("entity_id") == "lock.front_door":
                fake_states["lock.front_door"]["state"] = "locked"
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    mock_transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = mock_transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_async_client)

    r_set = client.put(
        "/api/settings",
        json={"ha_url": "http://ha.local:8123", "ha_token": "test-ha-token-123"},
    )
    assert r_set.status_code == 200
    assert r_set.json()["settings"]["ha_token_set"] is True
    assert "ha_token" not in r_set.json()["settings"]

    assert client.post("/api/ha/test", json={}).json()["entity_count"] == 2
    assert len(client.get("/api/ha/entities?search=living").json()["entities"]) == 1

    roles = client.get("/api/roles").json()["roles"]
    admin_role = next(r for r in roles if r["name"] == "admin")
    viewer_role = next(r for r in roles if r["name"] == "viewer")
    clients_list = client.get("/api/clients").json()["clients"]
    admin = next(c for c in clients_list if c["name"] == "Admin-Handheld")
    viewer = next(c for c in clients_list if c["name"] == "Field-Viewer")

    client.post(
        "/api/commands",
        json={
            "name": "house",
            "description": "Living room temp and door state",
            "action_type": "homeassistant",
            "config": {
                "operation": "get_entity",
                "entities": [
                    {"entity_id": "sensor.living_room_temp", "label": "Temp"},
                    {"entity_id": "sensor.living_room_temp", "label": "Bat", "attribute": "battery"},
                    {"entity_id": "lock.front_door"},
                ],
                "include_name": True,
                "separator": " | ",
            },
            "role_ids": [admin_role["id"], viewer_role["id"]],
        },
    )
    res_house = _dispatch_dm(client, viewer["public_key"], "!house", ts=3001)
    assert res_house["status"] == "ok"
    assert res_house["reply_text"] == "Temp: 71.4 °F | Bat: 88 | Front Door: unlocked"

    client.post(
        "/api/commands",
        json={
            "name": "lockdoor",
            "description": "Lock front door",
            "action_type": "homeassistant",
            "config": {
                "operation": "command_ack",
                "entity_id": "lock.front_door",
                "action": "lock",
                "read_back_state": True,
                "read_back_delay_ms": 0,
            },
            "role_ids": [admin_role["id"]],
        },
    )
    assert _dispatch_dm(client, viewer["public_key"], "!lockdoor", ts=3002)["status"] == "denied_role"
    assert len(service_calls) == 0

    res_ok = _dispatch_dm(client, admin["public_key"], "!lockdoor", ts=3003)
    assert res_ok["status"] == "ok"
    assert res_ok["reply_text"] == "OK: Front Door (lock -> locked)"
    assert service_calls == [("/api/services/lock/lock", {"entity_id": "lock.front_door"})]


def test_public_channel_and_dm_messages_window(client: TestClient):
    r_ch = _dispatch_channel(client, 0, "Hiker-42", "!ping anyone out there?", ts=4001)
    assert r_ch["status"] == "channel_rx"

    r_send_ch = client.post(
        "/api/messages/send",
        json={"kind": "channel", "channel_idx": 0, "text": "Loud and clear from gateway!"},
    )
    assert r_send_ch.status_code == 200

    ch_msgs = client.get("/api/messages?kind=channel&channel_idx=0").json()["messages"]
    assert len(ch_msgs) == 2
    assert ch_msgs[0]["direction"] == "inbound"
    assert ch_msgs[0]["sender_name"] == "Hiker-42"
    assert ch_msgs[0]["is_command"] is False
    assert ch_msgs[1]["direction"] == "outbound"

    assert _dispatch_dm(client, "cafe1234beef", "Hey there!", ts=4002)["status"] == "ignored"
    assert client.post(
        "/api/messages/send",
        json={"kind": "dm", "destination": "cafe1234beef", "text": "Hi! Received your DM."},
    ).status_code == 200

    dm_msgs = client.get("/api/messages?kind=dm&peer_key=cafe1234beef").json()["messages"]
    assert len(dm_msgs) == 2

    convs = client.get("/api/messages/conversations").json()
    assert next(c for c in convs["channels"] if c["channel_idx"] == 0)["message_count"] == 2
    peer = next(d for d in convs["dms"] if d["peer_prefix"] == "cafe1234beef")
    assert peer["registered"] is False
    assert peer["message_count"] == 2


def test_mesh_traffic_policy_lanes_and_dedupe(client: TestClient):
    client.put(
        "/api/settings",
        json={
            "traffic_policy_enabled": True,
            "traffic_direct_burst": 2,
            "traffic_direct_refill_seconds": 30,
            "traffic_messages_burst": 1,
            "traffic_messages_refill_seconds": 60,
            "traffic_flood_burst": 1,
            "traffic_flood_refill_seconds": 180,
        },
    )

    assert client.post("/api/radio/advert?flood=true").status_code == 200
    r_flood_block = client.post("/api/radio/advert?flood=true")
    assert r_flood_block.status_code == 429
    assert "flood lane is empty" in r_flood_block.json()["detail"]

    assert client.post("/api/messages/send", json={"kind": "channel", "channel_idx": 0, "text": "msg 1"}).status_code == 200
    r_chan_block = client.post("/api/messages/send", json={"kind": "channel", "channel_idx": 0, "text": "msg 2"})
    assert r_chan_block.status_code == 429
    assert "messages lane is empty" in r_chan_block.json()["detail"]

    clients_list = client.get("/api/clients").json()["clients"]
    admin = next(c for c in clients_list if c["name"] == "Admin-Handheld")

    assert _dispatch_dm(client, admin["public_key"], "!ping", ts=5001)["status"] == "ok"
    assert _dispatch_dm(client, admin["public_key"], "!ping", ts=5002)["status"] == "ok"
    r3 = _dispatch_dm(client, admin["public_key"], "!ping", ts=5003)
    assert r3["status"] == "traffic_policy"
    assert r3["reply_chunks"] == []

    # Duplicate packet with same timestamp is dropped cleanly
    assert client.post("/api/traffic/reset").status_code == 200
    assert _dispatch_dm(client, admin["public_key"], "!ping", ts=6001)["status"] == "ok"
    assert _dispatch_dm(client, admin["public_key"], "!ping", ts=6001)["status"] == "duplicate_dropped"

    dedup = MessageDeduplicator(window_seconds=15.0)
    assert dedup.is_duplicate(("dm", "a1b2c3d4e5f6", 1000, "!ping"), now=100.0) is False
    assert dedup.is_duplicate(("dm", "a1b2c3d4e5f6", 1000, "!ping"), now=105.0) is True
    assert dedup.is_duplicate(("dm", "a1b2c3d4e5f6", 1000, "!ping"), now=120.0) is False


def test_map_discovered_nodes_types_contacts_and_live_rf(client: TestClient):
    dispatcher = client.app.state.dispatcher  # type: ignore[attr-defined]

    # Sync radio contacts -> adds Rooftop-Repeater (type 2, is_radio_contact=True)
    r_sync = client.post("/api/map/sync")
    assert r_sync.status_code == 200
    data = r_sync.json()
    assert data["self_node"]["has_location"] is True
    rep = next(n for n in data["nodes"] if n["pubkey_prefix"] == "deadbeefcafe")
    assert rep["node_type_name"] == "repeater"
    assert rep["is_contact"] is True
    assert rep["is_radio_contact"] is True
    assert rep["has_location"] is True

    # Discover a non-contact Room Server (type 3) and Sensor (type 4, no GPS 0,0) via RF adverts
    asyncio.run(
        dispatcher.handle_node_discovered(
            IncomingNodeDiscovery(
                public_key="33" * 32,
                name="Downtown-Room",
                node_type=3,
                lat=37.79,
                lon=-122.40,
                is_radio_contact=False,
                snr=6.5,
                rssi=-98,
                source="rx_advert",
            )
        )
    )
    asyncio.run(
        dispatcher.handle_node_discovered(
            IncomingNodeDiscovery(
                public_key="44" * 32,
                name="Weather-Sensor",
                node_type=4,
                lat=0.0,
                lon=0.0,
                is_radio_contact=False,
                snr=3.0,
                rssi=-110,
                source="rx_advert",
            )
        )
    )

    # Record live RF packets (1 flood advert + 1 direct txt_msg)
    asyncio.run(
        dispatcher.handle_rf_packet(
            IncomingRfPacket(
                recv_time=int(time.time()),
                route_type="FLOOD",
                payload_type="ADVERT",
                snr=6.5,
                rssi=-98,
                path_len=1,
                path_hash_size=1,
                path="de",
                payload_length=72,
                origin_key="33" * 32,
                origin_name="Downtown-Room",
                origin_type=3,
            )
        )
    )
    asyncio.run(
        dispatcher.handle_rf_packet(
            IncomingRfPacket(
                recv_time=int(time.time()),
                route_type="DIRECT",
                payload_type="TXT_MSG",
                snr=9.0,
                rssi=-85,
                path_len=0,
                path_hash_size=1,
                path="",
                payload_length=48,
            )
        )
    )

    map_state = client.get("/api/map/nodes").json()
    nodes_by_name = {n["name"]: n for n in map_state["nodes"]}
    assert nodes_by_name["Downtown-Room"]["node_type_name"] == "room_server"
    assert nodes_by_name["Downtown-Room"]["is_contact"] is False
    assert nodes_by_name["Downtown-Room"]["has_location"] is True
    assert nodes_by_name["Weather-Sensor"]["node_type_name"] == "sensor"
    assert nodes_by_name["Weather-Sensor"]["has_location"] is False

    rf = map_state["rf_traffic"]
    assert rf["total_rx"] == 2
    assert rf["flood_rx"] == 1
    assert rf["direct_rx"] == 1
    assert rf["packets_1m"] == 2
    assert rf["activity_level"] == "quiet"
    assert map_state["recent_packets"][1]["hops"] == ["de"]


def test_two_step_confirmation_and_arg_validation(client: TestClient):
    roles = client.get("/api/roles").json()["roles"]
    admin_role = next(r for r in roles if r["name"] == "admin")
    clients_list = client.get("/api/clients").json()["clients"]
    admin = next(c for c in clients_list if c["name"] == "Admin-Handheld")

    r_cmd = client.post(
        "/api/commands",
        json={
            "name": "svc",
            "description": "Protected service restart",
            "action_type": "template",
            "config": {"text": "Restarted {arg0}!"},
            "requires_confirmation": True,
            "arg_allowed_values": "nginx,docker",
            "arg_validation_regex": "^[a-z]+$",
            "role_ids": [admin_role["id"]],
        },
    )
    assert r_cmd.status_code == 201

    # Invalid arg blocked before confirmation or execution
    r_bad = _dispatch_dm(client, admin["public_key"], "!svc sshd", ts=7001)
    assert r_bad["status"] == "invalid_args"
    assert "Allowed: nginx, docker" in r_bad["reply_text"]

    # Valid arg triggers two-step confirmation challenge
    r_pend = _dispatch_dm(client, admin["public_key"], "!svc nginx", ts=7002)
    assert r_pend["status"] == "pending_confirm"
    assert "!confirm " in r_pend["reply_text"]
    code = r_pend["reply_text"].split("!confirm ")[1].split()[0]

    # Wrong code fails
    r_wrong = _dispatch_dm(client, admin["public_key"], "!confirm 0000", ts=7003)
    assert r_wrong["status"] == "invalid_confirmation"

    # Correct code executes the original command with original args
    r_exec = _dispatch_dm(client, admin["public_key"], f"!confirm {code}", ts=7004)
    assert r_exec["status"] == "ok"
    assert r_exec["reply_text"] == "Restarted nginx!"

    # Replaying the same one-time code fails
    r_replay = _dispatch_dm(client, admin["public_key"], f"!confirm {code}", ts=7005)
    assert r_replay["status"] == "invalid_confirmation"


def test_alert_webhook_companion_controls_and_config_backup(client: TestClient):
    # Alert webhook rejects requests until token is generated and matched
    assert client.post("/api/alerts/send", json={"role": "admin", "message": "Hi"}).status_code == 401

    tok = client.post("/api/alerts/generate-token").json()["token"]
    assert len(tok) >= 32
    assert client.post(
        "/api/alerts/send",
        headers={"Authorization": "Bearer wrong-token"},
        json={"role": "admin", "message": "Hi"},
    ).status_code == 401

    r_alert = client.post(
        "/api/alerts/send",
        headers={"Authorization": f"Bearer {tok}"},
        json={"role": "admin", "title": "UPS", "message": "On battery"},
    )
    assert r_alert.status_code == 200
    assert r_alert.json()["delivered"] == 1

    # Companion controls: QR URI, clock sync, identity, channel CRUD, diagnostics
    r_qr = client.get("/api/radio/contact-uri")
    assert r_qr.status_code == 200
    assert r_qr.json()["uri"].startswith("meshcore://contact/add?")
    assert "public_key=" + ("11" * 32) in r_qr.json()["uri"]
    assert r_qr.json()["advert_uri"].startswith("meshcore://")
    assert "<svg" in r_qr.json()["qr_svg"]
    assert 'stroke="#000"' in r_qr.json()["qr_svg"]
    assert 'fill="#fff"' in r_qr.json()["qr_svg"]

    assert client.post("/api/radio/sync-clock").status_code == 200
    assert client.put("/api/radio/identity", json={"name": "GW-1", "lat": 37.7, "lon": -122.4}).status_code == 200
    # Radio BLE PIN update (valid 6-digit, dynamic 0, and validation error on out-of-range)
    assert client.put("/api/radio/pin", json={"pin": 12345}).status_code == 422
    assert client.put("/api/radio/pin", json={"pin": 1000000}).status_code == 422
    r_pin = client.put("/api/radio/pin", json={"pin": 654321, "sync_gateway_pin": True})
    assert r_pin.status_code == 200
    assert r_pin.json()["dynamic"] is False
    assert r_pin.json()["settings"]["ble_pin_set"] is True
    r_pin0 = client.put("/api/radio/pin", json={"pin": 0, "sync_gateway_pin": True})
    assert r_pin0.status_code == 200
    assert r_pin0.json()["dynamic"] is True
    assert r_pin0.json()["settings"]["ble_pin_set"] is False
    # LoRa RF params update (valid US preset + out-of-range validation)
    assert client.put("/api/radio/params", json={"freq": 910.525, "bw": 62.5, "sf": 7, "cr": 5, "tx_power": 22}).status_code == 200
    assert client.put("/api/radio/params", json={"freq": 910.525, "bw": 62.5, "sf": 99, "cr": 5}).status_code == 422
    assert client.post("/api/radio/reboot").status_code == 200
    assert client.put("/api/radio/channels/2", json={"name": "#alerts"}).status_code == 200
    assert client.delete("/api/radio/channels/2").status_code == 200
    assert client.post("/api/radio/contacts/deadbeefcafe/status").json()["status"]["bat"] == 4120
    assert client.post("/api/radio/contacts/deadbeefcafe/telemetry").json()["ok"] is True
    assert client.post("/api/radio/contacts/deadbeefcafe/discover-path").json()["ok"] is True
    assert client.post("/api/radio/contacts/deadbeefcafe/reset-path").json()["ok"] is True
    assert client.post("/api/radio/trace", json={"path": "de"}).json()["ok"] is True

    # Config export excludes secrets and round-trips cleanly via import
    exported = client.get("/api/config/export").json()
    assert "alert_webhook_token" not in exported["settings"]
    assert "ha_token" not in exported["settings"]
    assert len(exported["roles"]) >= 3

    exported["roles"].append({"name": "alerts-only", "description": "Receive alerts"})
    r_imp = client.post("/api/config/import", json=exported)
    assert r_imp.status_code == 200
    assert any(r["name"] == "alerts-only" for r in client.get("/api/roles").json()["roles"])

    # Prune endpoint works
    assert client.post("/api/map/prune?days=30").status_code == 200


def test_ble_disconnect_callback_does_not_deadlock_dispatcher_task():
    """Regression: _handle_disconnected runs inside meshcore's EventDispatcher task,
    so mc.disconnect() cancelling/awaiting that task must not self-cancel or wedge reconnect."""
    import asyncio
    from types import SimpleNamespace
    from mesh_gateway.transport import MeshCoreTransport, TransportManager

    async def _run():
        statuses = []

        async def _noop_msg(_m):
            return None

        async def _on_status(st):
            statuses.append(st)

        t = MeshCoreTransport(
            mode="ble",
            ble_address="E4:E3:B8:BE:F4:65",
            on_message=_noop_msg,
            on_status_change=_on_status,
        )
        t._connected = True

        dispatcher_done = asyncio.Event()
        disconnected_called = False

        class FakeMC:
            is_connected = True

            def __init__(self):
                self.dispatcher_task: asyncio.Task | None = None

            def unsubscribe(self, _sub):
                pass

            async def stop_auto_message_fetching(self):
                pass

            async def disconnect(self):
                nonlocal disconnected_called
                disconnected_called = True
                if self.dispatcher_task is not None and not self.dispatcher_task.done():
                    self.dispatcher_task.cancel()
                    try:
                        await self.dispatcher_task
                    except asyncio.CancelledError:
                        pass

        mc = FakeMC()
        t._mc = mc

        async def _process_events():
            await t._handle_disconnected(SimpleNamespace(payload={"reason": "ble_disconnect"}))
            # Stay alive in event loop like meshcore's EventDispatcher._process_events()
            try:
                await asyncio.sleep(60)
            finally:
                dispatcher_done.set()

        mc.dispatcher_task = asyncio.create_task(_process_events())
        await asyncio.wait_for(dispatcher_done.wait(), timeout=2.0)
        assert t._disconnect_task is not None
        await asyncio.wait_for(t._disconnect_task, timeout=2.0)

        assert disconnected_called is True
        assert t._connected is False
        assert t._mc is None
        assert t._reconnect_task is not None and not t._reconnect_task.done()
        assert statuses and statuses[-1]["connected"] is False

        # Clean up reconnect loop
        await t.disconnect()

        # Also verify TransportManager.apply_settings cleans up a disconnected transport's reconnect loop
        mgr = TransportManager(on_message=_noop_msg, on_status_change=_on_status)
        old_t = mgr.transport
        assert isinstance(old_t, MeshCoreTransport)
        old_t.start_reconnect_loop()
        old_task = old_t._reconnect_task
        assert old_task is not None and not old_task.done()
        await mgr.apply_settings({"transport_mode": "ble", "ble_address": "E4:E3:B8:BE:F4:65"}, connect_now=False)
        assert old_task.done()

    asyncio.run(_run())


def test_outbound_channel_and_dm_flood_repeat_tracking(tmp_path):
    """Verify outbound channel & flood-DM messages count heard repeater echoes and publish updates."""
    import asyncio
    from mesh_gateway.db import Database
    from mesh_gateway.dispatcher import CommandDispatcher
    from mesh_gateway.plugins import PluginManager
    from mesh_gateway.transport import IncomingRfPacket

    async def _run():
        db = Database(tmp_path / "mesh.db")
        pm = PluginManager(tmp_path / "plugins")
        disp = CommandDispatcher(db, pm)

        # Seed a known repeater node so hop names resolve
        db.upsert_node(
            public_key="b49f" + "11" * 30,
            name="OakHill-Rep",
            node_type=2,
        )

        # Stub transport to succeed without real hardware
        class StubTransport:
            is_connected = True

            async def get_channels(self):
                return [{"channel_idx": 0, "name": "Public"}]

            async def send_channel_message(self, channel_idx, text):
                return {"channel_idx": channel_idx, "text": text}

            async def send_message(self, destination_key, text, **kwargs):
                return {"destination": destination_key, "text": text, "acked": True}

            def get_status(self):
                return {
                    "connected": True,
                    "self_info": {
                        "name": "twotxpanda",
                        "public_key": "7ac1" + "22" * 30,
                    },
                }

        disp.transport_manager.transport = StubTransport()  # type: ignore[assignment]
        q = disp.events.subscribe()

        # 1. Send channel message
        res = await disp.send_channel_message(0, "hello mesh")
        msg_id = res["message"]["id"]
        assert res["message"]["repeat_count"] == 0
        assert res["message"]["repeats"] == []

        # 2. Simulate two flood repeats heard back via RX_LOG_DATA
        await disp.handle_rf_packet(
            IncomingRfPacket(
                recv_time=1700000001,
                route_type="FLOOD",
                payload_type="GRP_TXT",
                snr=4.25,
                rssi=-108,
                path_len=1,
                path_hash_size=2,
                path="b49f",
                payload_length=48,
                channel_name="Public",
                pkt_hash=0x12345678,
                message_text="twotxpanda: hello mesh",
            )
        )
        await disp.handle_rf_packet(
            IncomingRfPacket(
                recv_time=1700000002,
                route_type="FLOOD",
                payload_type="GRP_TXT",
                snr=1.5,
                rssi=-114,
                path_len=2,
                path_hash_size=2,
                path="b49f647c",
                payload_length=50,
                channel_name="Public",
                pkt_hash=0x12345678,
                message_text="twotxpanda: hello mesh",
            )
        )

        # Unrelated channel message must not increment repeat_count
        await disp.handle_rf_packet(
            IncomingRfPacket(
                recv_time=1700000003,
                route_type="FLOOD",
                payload_type="GRP_TXT",
                snr=2.0,
                rssi=-112,
                path_len=1,
                path_hash_size=2,
                path="b49f",
                payload_length=48,
                channel_name="Public",
                pkt_hash=0x99999999,
                message_text="SomeoneElse: hi",
            )
        )

        msgs = db.list_messages(kind="channel", channel_idx=0)
        assert len(msgs) == 1
        assert msgs[0]["id"] == msg_id
        assert msgs[0]["repeat_count"] == 2
        assert len(msgs[0]["repeats"]) == 2
        assert msgs[0]["repeats"][0]["hop_names"] == ["OakHill-Rep"]
        assert msgs[0]["repeats"][1]["hop_names"] == ["OakHill-Rep", "647C"]

        # Verify SSE chat_message_update events were published
        evts = []
        while not q.empty():
            evts.append(q.get_nowait())
        updates = [e for e in evts if e["type"] == "chat_message_update"]
        assert len(updates) == 2
        assert updates[-1]["data"]["repeat_count"] == 2

        # 3. Verify flood-routed outbound DM also tracks repeats and acked
        dm_res = await disp.send_manual_dm("3d1c" + "aa" * 30, "ping test")
        assert dm_res["message"]["acked"] is True
        await disp.handle_rf_packet(
            IncomingRfPacket(
                recv_time=1700000010,
                route_type="FLOOD",
                payload_type="TEXT_MSG",
                snr=3.0,
                rssi=-110,
                path_len=1,
                path_hash_size=2,
                path="b49f",
                payload_length=42,
                pkt_hash=0xABCDEF01,
                dst_hash="3d",
                src_hash="7a",
            )
        )
        dms = db.list_messages(kind="dm", peer_key="3d1c" + "aa" * 30)
        assert len(dms) == 1
        assert dms[0]["repeat_count"] == 1
        assert dms[0]["acked"] is True

        db.close()

    asyncio.run(_run())


def test_send_message_sets_flood_after_for_retry_fallback():
    """Verify send_msg_with_retry receives flood_after < max_attempts so direct DMs fall back to flood."""
    import asyncio
    from types import SimpleNamespace
    from mesh_gateway.transport import MeshCoreTransport

    async def _run():
        calls = []

        class FakeCommands:
            async def send_msg_with_retry(self, dst, text, **kwargs):
                calls.append(kwargs)
                return SimpleNamespace(type="ACK", payload={})

        class FakeMC:
            is_connected = True
            commands = FakeCommands()

            def get_contact_by_key_prefix(self, _p):
                return {"public_key": "3d1c" + "aa" * 30}

        async def _noop(_x):
            return None

        t = MeshCoreTransport(mode="ble", ble_address="E4:E3:B8:BE:F4:65", on_message=_noop)
        t._connected = True
        t._mc = FakeMC()

        await t.send_message("3d1c" + "aa" * 30, "hi", use_retry=True, max_attempts=2, max_flood_attempts=1)
        await t.send_message("3d1c" + "aa" * 30, "hi", use_retry=True, max_attempts=3, max_flood_attempts=1)
        await t.send_message("3d1c" + "aa" * 30, "hi", use_retry=True, max_attempts=2, max_flood_attempts=0)

        assert [c["flood_after"] for c in calls] == [1, 2, 2]

    asyncio.run(_run())


def test_radio_backup_and_restore_roundtrip():
    """Verify MeshCoreTransport exports and restores private key, params, channels, PIN, and contacts."""
    import asyncio
    import sys
    from types import ModuleType, SimpleNamespace
    from mesh_gateway.transport import MeshCoreTransport

    class FakeEventType:
        OK = "OK"
        ERROR = "ERROR"
        PRIVATE_KEY = "PRIVATE_KEY"
        DISABLED = "DISABLED"
        CHANNEL_INFO = "CHANNEL_INFO"

    fake_mod = ModuleType("meshcore")
    fake_mod.EventType = FakeEventType  # type: ignore[attr-defined]
    prev_mod = sys.modules.get("meshcore")
    sys.modules["meshcore"] = fake_mod

    try:
        async def _run():
            recorded: dict[str, Any] = {"channels": [], "contacts": [], "imported_pk": None, "pin": None}
            pk_bytes = bytes(range(64))
            pub_secret = bytes.fromhex("8b3387e9c5cdea6ac9e5edbaa115cd72")
            priv_secret = bytes.fromhex("0123456789abcdef0123456789abcdef")

            class FakeCommands:
                async def send_appstart(self):
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def send_device_query(self):
                    return SimpleNamespace(
                        type=FakeEventType.OK,
                        payload={"ver": "v1.19.0", "model": "Heltec T114", "max_channels": 8, "max_contacts": 100},
                    )

                async def export_private_key(self):
                    return SimpleNamespace(type=FakeEventType.PRIVATE_KEY, payload={"private_key": pk_bytes})

                async def import_private_key(self, key: bytes):
                    recorded["imported_pk"] = key
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def get_channel(self, idx: int):
                    if idx == 0:
                        return SimpleNamespace(
                            type=FakeEventType.CHANNEL_INFO,
                            payload={"channel_idx": 0, "channel_name": "Public", "channel_secret": pub_secret},
                        )
                    if idx == 1:
                        return SimpleNamespace(
                            type=FakeEventType.CHANNEL_INFO,
                            payload={"channel_idx": 1, "channel_name": "Home", "channel_secret": priv_secret},
                        )
                    return SimpleNamespace(
                        type=FakeEventType.CHANNEL_INFO,
                        payload={"channel_idx": idx, "channel_name": "", "channel_secret": b"\x00" * 16},
                    )

                async def set_channel(self, idx: int, name: str, secret: bytes | None):
                    recorded["channels"].append((idx, name, secret.hex() if secret else None))
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def get_contacts(self):
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def add_contact(self, payload: dict[str, Any]):
                    recorded["contacts"].append(payload)
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_name(self, name: str):
                    recorded["name"] = name
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_coords(self, lat: float, lon: float):
                    recorded["coords"] = (lat, lon)
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_radio(self, freq: float, bw: float, sf: int, cr: int):
                    recorded["radio"] = (freq, bw, sf, cr)
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_tx_power(self, pwr: int):
                    recorded["tx_power"] = pwr
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_other_params_from_infos(self, infos: dict[str, Any]):
                    recorded["other_params"] = infos
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_devicepin(self, pin: int):
                    recorded["pin"] = pin
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

                async def set_time(self, ts: int):
                    recorded["time"] = ts
                    return SimpleNamespace(type=FakeEventType.OK, payload={})

            class FakeMC:
                is_connected = True
                commands = FakeCommands()
                self_info = {
                    "name": "twotxpanda",
                    "public_key": "7ac1" + "22" * 30,
                    "adv_type": 1,
                    "adv_lat": 30.25,
                    "adv_lon": -97.75,
                    "radio_freq": 910.525,
                    "radio_bw": 62.5,
                    "radio_sf": 7,
                    "radio_cr": 5,
                    "tx_power": 22,
                    "manual_add_contacts": 0,
                    "telemetry_mode_base": 2,
                    "telemetry_mode_loc": 0,
                    "telemetry_mode_env": 0,
                    "adv_loc_policy": 0,
                    "multi_acks": 1,
                }
                contacts = {
                    "3d1c" + "aa" * 30: {
                        "public_key": "3d1c" + "aa" * 30,
                        "adv_name": "onetxpanda",
                        "type": 1,
                        "flags": 1,
                        "adv_lat": 30.26,
                        "adv_lon": -97.74,
                        "out_path": "b292",
                        "out_path_len": 1,
                        "out_path_hash_mode": 0,
                        "last_advert": 1700000000,
                    }
                }

            async def _noop(_x):
                return None

            t = MeshCoreTransport(mode="ble", ble_address="E4:E3:B8:BE:F4:65", on_message=_noop)
            t._connected = True
            t._mc = FakeMC()

            backup = await t.export_radio_backup(include_private_key=True)
            assert backup["format"] == "meshcore_radio_backup"
            assert backup["identity"]["private_key_status"] == "ok"
            assert backup["identity"]["private_key_hex"] == pk_bytes.hex()
            assert len(backup["channels"]) == 2
            assert backup["channels"][1]["secret_hex"] == priv_secret.hex()
            assert len(backup["contacts"]) == 1
            assert backup["contacts"][0]["adv_name"] == "onetxpanda"

            backup["ble_pin"] = "536959"
            res = await t.restore_radio_backup(backup, restore_pin=True, reset_contact_paths=True)
            assert res["ok"] is True
            assert res["reboot_recommended"] is True
            assert res["counts"] == {"channels": 2, "contacts": 1}
            assert recorded["imported_pk"] == pk_bytes
            assert recorded["name"] == "twotxpanda"
            assert recorded["coords"] == (30.25, -97.75)
            assert recorded["radio"] == (910.525, 62.5, 7, 5)
            assert recorded["tx_power"] == 22
            assert recorded["pin"] == 536959
            assert recorded["channels"] == [
                (0, "Public", pub_secret.hex()),
                (1, "Home", priv_secret.hex()),
            ]
            assert recorded["contacts"][0]["out_path_len"] == -1
            assert recorded["contacts"][0]["out_path"] == ""

        asyncio.run(_run())
    finally:
        if prev_mod is not None:
            sys.modules["meshcore"] = prev_mod
        else:
            sys.modules.pop("meshcore", None)


def test_radio_backup_and_restore_endpoints(client: TestClient):
    # Save a gateway BLE PIN via /api/radio/pin so GET /api/radio/backup attaches it
    r = client.put("/api/radio/pin", json={"pin": 536959, "sync_gateway_pin": True})
    assert r.status_code == 200

    res = client.get("/api/radio/backup?include_private_key=true")
    assert res.status_code == 200
    backup = res.json()
    assert backup["format"] == "meshcore_radio_backup"
    assert backup["identity"]["private_key_status"] == "ok"
    assert len(backup["identity"]["private_key_hex"]) == 128
    assert backup["ble_pin"] == "536959"
    assert len(backup["channels"]) == 2
    assert len(backup["contacts"]) >= 1

    # Restore via POST /api/radio/restore (with PIN sync)
    backup["ble_pin"] = "654321"
    res2 = client.post(
        "/api/radio/restore",
        json={
            "backup": backup,
            "restore_private_key": True,
            "restore_pin": True,
            "sync_gateway_pin": True,
            "restore_channels": True,
            "restore_contacts": True,
        },
    )
    assert res2.status_code == 200
    body = res2.json()
    assert body["ok"] is True
    assert body["reboot_recommended"] is True
    assert body["counts"] == {"channels": 2, "contacts": len(backup["contacts"])}
    assert body["restored_pin"] == 654321
