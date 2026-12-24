"""MeshCore companion transport supporting USB Serial, TCP/Wi-Fi, and Bluetooth LE (BLE)."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from serial.tools import list_ports

logger = logging.getLogger(__name__)


@dataclass
class IncomingMessage:
    sender_key: str
    pubkey_prefix: str
    sender_name: str
    text: str
    timestamp: int
    snr: float | None = None
    path_len: int | None = None
    txt_type: int = 0


@dataclass
class IncomingChannelMessage:
    channel_idx: int
    channel_name: str
    sender_name: str
    text: str
    raw_text: str
    timestamp: int
    snr: float | None = None
    path_len: int | None = None


@dataclass
class IncomingNodeDiscovery:
    public_key: str
    name: str = ""
    node_type: int = 0
    lat: float | None = None
    lon: float | None = None
    is_radio_contact: bool | None = None
    out_path: str | None = None
    out_path_len: int | None = None
    out_path_hash_mode: int | None = None
    snr: float | None = None
    rssi: int | None = None
    last_advert_ts: int | None = None
    source: str = "advert"


@dataclass
class IncomingRfPacket:
    recv_time: int
    route_type: str
    payload_type: str
    snr: float | None = None
    rssi: int | None = None
    path_len: int = 0
    path_hash_size: int = 1
    path: str = ""
    payload_length: int = 0
    origin_key: str | None = None
    origin_name: str | None = None
    origin_type: int | None = None
    channel_name: str | None = None
    pkt_hash: int | None = None
    message_text: str | None = None
    sender_timestamp: int | None = None
    dst_hash: str | None = None
    src_hash: str | None = None


MessageCallback = Callable[[IncomingMessage], Awaitable[dict[str, Any] | None]]
ChannelMessageCallback = Callable[[IncomingChannelMessage], Awaitable[dict[str, Any] | None]]
NodeDiscoveryCallback = Callable[[IncomingNodeDiscovery], Awaitable[dict[str, Any] | None]]
RfPacketCallback = Callable[[IncomingRfPacket], Awaitable[dict[str, Any] | None]]
StatusCallback = Callable[[dict[str, Any]], Awaitable[None]]


def split_channel_sender(raw_text: str) -> tuple[str, str]:
    """MeshCore channel messages typically carry 'SenderName: message body'."""
    if ": " in raw_text:
        head, body = raw_text.split(": ", 1)
        if 1 <= len(head) <= 36 and "\n" not in head:
            return head.strip(), body
    return "MeshNode", raw_text


def list_serial_ports() -> list[dict[str, Any]]:
    """Enumerate available USB/serial ports plus stable /dev/serial/by-id symlinks."""
    ports: list[dict[str, Any]] = []
    seen_devices: set[str] = set()

    by_id_map: dict[str, str] = {}
    by_id_dir = Path("/dev/serial/by-id")
    if by_id_dir.exists():
        for link in sorted(by_id_dir.iterdir()):
            try:
                target = str(link.resolve())
                by_id_map[target] = str(link)
            except OSError:
                continue

    for p in list_ports.comports():
        dev = p.device
        seen_devices.add(dev)
        ports.append(
            {
                "device": dev,
                "by_id": by_id_map.get(dev),
                "recommended_path": by_id_map.get(dev) or dev,
                "description": p.description or "",
                "manufacturer": p.manufacturer or "",
                "product": p.product or "",
                "vid": f"{p.vid:04x}" if p.vid is not None else None,
                "pid": f"{p.pid:04x}" if p.pid is not None else None,
                "serial_number": p.serial_number or "",
            }
        )

    for target, link in by_id_map.items():
        if target not in seen_devices:
            ports.append(
                {
                    "device": target,
                    "by_id": link,
                    "recommended_path": link,
                    "description": Path(link).name,
                    "manufacturer": "",
                    "product": "",
                    "vid": None,
                    "pid": None,
                    "serial_number": "",
                }
            )

    return ports


async def scan_ble_devices(timeout: float = 5.0, include_all: bool = False) -> list[dict[str, Any]]:
    """Scan nearby Bluetooth LE devices using bleak.

    By default filters strictly to MeshCore companion radios (advertising local name
    starting with ``MeshCore`` — matching ``meshcore_py``'s own BLE filter — or
    advertising the Nordic UART service ``6e400001-b5a3-f393-e0a9-e50e24dcca9e`` with
    a MeshCore name). Set ``include_all=True`` to return all nearby BLE devices.
    """
    from bleak import BleakScanner

    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    devices: list[dict[str, Any]] = []
    for _addr, (dev, adv) in discovered.items():
        name = (adv.local_name or dev.name or "").strip()
        uuids = [str(u).lower() for u in (adv.service_uuids or [])]
        has_nus = "6e400001-b5a3-f393-e0a9-e50e24dcca9e" in uuids
        is_meshcore = name.lower().startswith("meshcore")
        if not include_all and not is_meshcore:
            continue
        devices.append(
            {
                "address": dev.address,
                "name": name or "(unnamed)",
                "rssi": adv.rssi,
                "is_meshcore": is_meshcore,
                "has_uart_service": has_nus,
            }
        )
    devices.sort(
        key=lambda d: (
            not d["is_meshcore"],
            not d["has_uart_service"],
            -(d["rssi"] if d["rssi"] is not None else -999),
        )
    )
    return devices


async def forget_ble_bond(address: str) -> dict[str, Any]:
    """Remove a cached BlueZ BLE bond/device entry so a reflashed radio can pair fresh."""
    import re
    import shutil

    cleaned = address.strip().upper().replace("-", ":")
    if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", cleaned):
        raise ValueError("Invalid BLE MAC address (expected AA:BB:CC:DD:EE:FF)")

    btctl = shutil.which("bluetoothctl")
    if not btctl:
        raise RuntimeError("bluetoothctl is not available on this host")

    proc = await asyncio.create_subprocess_exec(
        btctl,
        "remove",
        cleaned,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=10.0)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise RuntimeError(f"bluetoothctl remove {cleaned} timed out")

    output = (
        (stdout_b or b"").decode("utf-8", "ignore") + "\n" + (stderr_b or b"").decode("utf-8", "ignore")
    ).strip()
    not_found = "not available" in output.lower()
    if proc.returncode != 0 and not not_found:
        raise RuntimeError(f"Failed removing BLE bond {cleaned}: {output or f'exit {proc.returncode}'}")
    return {
        "ok": True,
        "address": cleaned,
        "removed": not not_found,
        "output": output or ("Already removed" if not_found else "Removed"),
    }


class BaseMeshTransport:
    mode: str = "base"

    def __init__(
        self,
        on_message: MessageCallback,
        on_status_change: StatusCallback | None = None,
        on_channel_message: ChannelMessageCallback | None = None,
        on_node_discovered: NodeDiscoveryCallback | None = None,
        on_rf_packet: RfPacketCallback | None = None,
    ) -> None:
        self._on_message = on_message
        self._on_status_change = on_status_change
        self._on_channel_message = on_channel_message
        self._on_node_discovered = on_node_discovered
        self._on_rf_packet = on_rf_packet
        self._connected = False
        self._last_error: str | None = None
        self._connected_at: float | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def _emit_status(self) -> None:
        if self._on_status_change:
            try:
                await self._on_status_change(self.get_status())
            except Exception:
                logger.exception("Error emitting transport status change")

    async def connect(self) -> None:
        raise NotImplementedError

    async def disconnect(self) -> None:
        raise NotImplementedError

    async def send_message(
        self,
        destination_key: str,
        text: str,
        use_retry: bool = True,
        max_attempts: int = 2,
        max_flood_attempts: int = 1,
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def send_channel_message(self, channel_idx: int, text: str) -> dict[str, Any]:
        raise NotImplementedError

    async def get_contacts(self, refresh: bool = False) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def get_channels(self, refresh: bool = False) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def send_advert(self, flood: bool = True) -> dict[str, Any]:
        raise NotImplementedError

    async def sync_clock(self) -> dict[str, Any]:
        raise NotImplementedError

    async def set_identity(
        self, name: str | None = None, lat: float | None = None, lon: float | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def set_device_pin(self, pin: int) -> dict[str, Any]:
        raise NotImplementedError

    async def reboot_device(self) -> dict[str, Any]:
        raise NotImplementedError

    async def set_radio_params(
        self,
        *,
        freq: float,
        bw: float,
        sf: int,
        cr: int,
        tx_power: int | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def export_contact_uri(self, key: str | None = None) -> str:
        raise NotImplementedError

    async def import_contact_uri(self, uri: str) -> dict[str, Any]:
        raise NotImplementedError

    async def ensure_contact(self, *, public_key: str, name: str, node_type: int = 1) -> dict[str, Any]:
        return {"ok": True, "added": False}

    async def set_channel(self, channel_idx: int, name: str, secret_hex: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def delete_channel(self, channel_idx: int) -> dict[str, Any]:
        raise NotImplementedError

    async def remove_contact(self, key: str) -> dict[str, Any]:
        raise NotImplementedError

    async def reset_contact_path(self, key: str) -> dict[str, Any]:
        raise NotImplementedError

    async def discover_contact_path(self, key: str) -> dict[str, Any]:
        raise NotImplementedError

    async def request_contact_status(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        raise NotImplementedError

    async def request_contact_telemetry(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        raise NotImplementedError

    async def trace_path(self, path_hex: str = "", timeout: float = 12.0) -> dict[str, Any]:
        raise NotImplementedError

    async def export_radio_backup(self, include_private_key: bool = True) -> dict[str, Any]:
        raise NotImplementedError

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
        raise NotImplementedError

    def get_status(self) -> dict[str, Any]:
        raise NotImplementedError


class MeshCoreTransport(BaseMeshTransport):
    """Real MeshCore companion transport supporting USB Serial, TCP/Wi-Fi, and BLE."""

    def __init__(
        self,
        *,
        mode: str,
        on_message: MessageCallback,
        on_status_change: StatusCallback | None = None,
        on_channel_message: ChannelMessageCallback | None = None,
        on_node_discovered: NodeDiscoveryCallback | None = None,
        on_rf_packet: RfPacketCallback | None = None,
        serial_port: str = "",
        serial_baudrate: int = 115200,
        tcp_host: str = "",
        tcp_port: int = 5000,
        ble_address: str = "",
        ble_pin: str = "",
        auto_sync_clock: bool = True,
        stats_poll_seconds: int = 120,
    ) -> None:
        super().__init__(
            on_message,
            on_status_change,
            on_channel_message,
            on_node_discovered,
            on_rf_packet,
        )
        self.mode = mode if mode in ("serial", "tcp", "ble") else "serial"
        self.serial_port = serial_port.strip()
        self.serial_baudrate = int(serial_baudrate or 115200)
        self.tcp_host = tcp_host.strip()
        self.tcp_port = int(tcp_port or 5000)
        self.ble_address = ble_address.strip()
        self.ble_pin = ble_pin.strip()
        self.auto_sync_clock = bool(auto_sync_clock)
        self.stats_poll_seconds = max(0, int(stats_poll_seconds or 0))

        self._mc: Any = None
        self._subs: list[Any] = []
        self._device_info: dict[str, Any] = {}
        self._radio_stats: dict[str, Any] = {}
        self._channels: dict[int, str] = {0: "Public"}
        self._battery_mv: int | None = None
        self._reconnect_task: asyncio.Task | None = None
        self._disconnect_task: asyncio.Task | None = None
        self._stats_task: asyncio.Task | None = None
        self._watchdog_task: asyncio.Task | None = None
        self._consecutive_health_failures: int = 0
        self._closing = False

    def _is_transport_alive(self) -> bool:
        if not self._connected or self._mc is None:
            return False
        if not getattr(self._mc, "is_connected", False):
            return False
        cm = getattr(self._mc, "connection_manager", None)
        cx = getattr(cm, "connection", None) if cm is not None else None
        if cx is not None and not getattr(cx, "is_usable", True):
            return False
        return True

    @property
    def is_connected(self) -> bool:
        return self._is_transport_alive()

    def _endpoint_label(self) -> str:
        if self.mode == "serial":
            return self.serial_port or "(no serial port set)"
        if self.mode == "tcp":
            return f"{self.tcp_host}:{self.tcp_port}" if self.tcp_host else "(no TCP host set)"
        if self.mode == "ble":
            return self.ble_address or "BLE auto-discover"
        return ""

    async def _create_meshcore_client(self) -> Any:
        from meshcore import MeshCore

        # Use auto_reconnect=False so meshcore immediately emits EventType.DISCONNECTED
        # to our supervisor & UI instead of silently masking link loss behind hidden retries.
        if self.mode == "serial":
            if not self.serial_port:
                raise ValueError("Serial port path is required (e.g. /dev/ttyUSB0 or /dev/serial/by-id/...)")
            return await MeshCore.create_serial(
                self.serial_port,
                baudrate=self.serial_baudrate,
                auto_reconnect=False,
            )

        if self.mode == "tcp":
            if not self.tcp_host:
                raise ValueError("TCP host/IP is required (e.g. 192.168.1.50 or 127.0.0.1)")
            return await MeshCore.create_tcp(
                self.tcp_host,
                self.tcp_port,
                auto_reconnect=False,
            )

        if self.mode == "ble":
            return await MeshCore.create_ble(
                address=self.ble_address or None,
                pin=self.ble_pin or None,
                auto_reconnect=False,
            )

        raise ValueError(f"Unsupported transport mode: {self.mode}")

    async def connect(self) -> None:
        from meshcore import EventType

        self._closing = False
        try:
            mc = await self._create_meshcore_client()
            mc.auto_update_contacts = True
            if hasattr(mc, "set_decrypt_channel_logs"):
                try:
                    mc.set_decrypt_channel_logs(True)
                except Exception:
                    logger.debug("Could not enable channel log decryption", exc_info=True)
            self._mc = mc

            try:
                dev_res = await mc.commands.send_device_query()
                if dev_res.type != EventType.ERROR and isinstance(dev_res.payload, dict):
                    self._device_info = dev_res.payload
            except Exception as exc:
                logger.warning("Device query failed on %s: %s", self._endpoint_label(), exc)

            if self.auto_sync_clock:
                try:
                    await mc.commands.set_time(int(time.time()))
                except Exception as exc:
                    logger.debug("Clock sync skipped on %s: %s", self._endpoint_label(), exc)

            try:
                await self._poll_radio_stats_once()
            except Exception:
                pass

            try:
                await mc.ensure_contacts(follow=True)
            except Exception as exc:
                logger.warning("Initial contact sync failed on %s: %s", self._endpoint_label(), exc)

            try:
                await self._sync_channels_unlocked()
            except Exception as exc:
                logger.warning("Initial channel sync failed on %s: %s", self._endpoint_label(), exc)

            # CONTACT_MSG_RECV -> command dispatcher; CHANNEL_MSG_RECV -> display-only chat stream
            # NEW_CONTACT / ADVERTISEMENT / PATH_UPDATE / RX_LOG_DATA -> map discovery & live RF traffic
            self._subs = [
                mc.subscribe(EventType.CONTACT_MSG_RECV, self._handle_contact_msg),
                mc.subscribe(EventType.CHANNEL_MSG_RECV, self._handle_channel_msg),
                mc.subscribe(EventType.NEW_CONTACT, self._handle_new_contact),
                mc.subscribe(EventType.ADVERTISEMENT, self._handle_advert_event),
                mc.subscribe(EventType.PATH_UPDATE, self._handle_path_update),
                mc.subscribe(EventType.RX_LOG_DATA, self._handle_rx_log_data),
                mc.subscribe(EventType.DISCONNECTED, self._handle_disconnected),
                mc.subscribe(EventType.CONNECTED, self._handle_connected),
            ]
            await mc.start_auto_message_fetching()

            self._connected = True
            self._last_error = None
            self._connected_at = time.time()
            self._consecutive_health_failures = 0
            if self._watchdog_task is None or self._watchdog_task.done():
                self._watchdog_task = asyncio.create_task(self._health_watchdog_loop())
            if self.stats_poll_seconds > 0 and (self._stats_task is None or self._stats_task.done()):
                self._stats_task = asyncio.create_task(self._stats_poll_loop())
            logger.info("Connected to MeshCore companion via %s (%s)", self.mode, self._endpoint_label())
            await self._emit_status()
            await self._push_existing_contacts()
        except Exception as exc:
            self._connected = False
            self._connected_at = None
            self._last_error = f"{type(exc).__name__}: {exc}"
            await self._cleanup_mc()
            await self._emit_status()
            raise

    async def disconnect(self) -> None:
        self._closing = True
        current = asyncio.current_task()
        tasks = []
        for task_attr in ("_reconnect_task", "_disconnect_task", "_stats_task", "_watchdog_task"):
            t = getattr(self, task_attr, None)
            if t and not t.done() and t is not current:
                t.cancel()
                tasks.append(t)
            setattr(self, task_attr, None)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._cleanup_mc()
        self._connected = False
        self._connected_at = None
        await self._emit_status()

    def start_reconnect_loop(self) -> None:
        if not self._closing and (self._reconnect_task is None or self._reconnect_task.done()):
            self._reconnect_task = asyncio.create_task(self._supervisor_reconnect())

    async def _health_watchdog_loop(self) -> None:
        """Active link watchdog: detects silent BLE/TCP/Serial drops within ~15-30s."""
        from meshcore import EventType

        while not self._closing:
            await asyncio.sleep(15)
            if self._closing or not self._connected:
                continue
            # 1. Immediate local transport liveness check (Bleak is_connected / is_usable)
            if not self._is_transport_alive():
                await self._mark_disconnected(f"Companion ({self.mode}) link dropped")
                continue
            # 2. Lightweight local heartbeat (get_bat uses zero LoRa RF airtime)
            try:
                res = await asyncio.wait_for(self._mc.commands.get_bat(), timeout=8.0)
                if res is not None and res.type != EventType.ERROR and isinstance(res.payload, dict):
                    self._consecutive_health_failures = 0
                    self._battery_mv = res.payload.get("level")
                else:
                    self._consecutive_health_failures += 1
                    logger.warning(
                        "Companion (%s) heartbeat error (%d/2): %s",
                        self.mode,
                        self._consecutive_health_failures,
                        getattr(res, "payload", res),
                    )
            except Exception as exc:
                self._consecutive_health_failures += 1
                logger.warning(
                    "Companion (%s) heartbeat failed (%d/2): %s",
                    self.mode,
                    self._consecutive_health_failures,
                    exc,
                )

            if not self._is_transport_alive() or self._consecutive_health_failures >= 2:
                await self._mark_disconnected(
                    f"Companion ({self.mode}) unresponsive (missed heartbeat)"
                )

    async def _stats_poll_loop(self) -> None:
        while not self._closing:
            await asyncio.sleep(max(15, self.stats_poll_seconds))
            if self._closing or not self.is_connected:
                continue
            try:
                await self._poll_radio_stats_once()
                await self._emit_status()
            except Exception:
                logger.debug("Periodic radio stats poll failed", exc_info=True)

    async def _poll_radio_stats_once(self) -> None:
        from meshcore import EventType

        if not self._mc:
            return
        stats = dict(self._radio_stats)
        any_ok = False
        try:
            bat_res = await asyncio.wait_for(self._mc.commands.get_bat(), timeout=8.0)
            if bat_res.type != EventType.ERROR and isinstance(bat_res.payload, dict):
                self._battery_mv = bat_res.payload.get("level")
                stats["battery_mv"] = self._battery_mv
                any_ok = True
        except Exception:
            pass
        for key, fn in (
            ("core", self._mc.commands.get_stats_core),
            ("radio", self._mc.commands.get_stats_radio),
            ("packets", self._mc.commands.get_stats_packets),
        ):
            try:
                res = await asyncio.wait_for(fn(), timeout=8.0)
                if res.type != EventType.ERROR and isinstance(res.payload, dict):
                    stats[key] = res.payload
                    any_ok = True
            except Exception:
                pass
        if any_ok:
            stats["updated_at"] = int(time.time())
            self._radio_stats = stats

    async def _cleanup_mc(self) -> None:
        if self._mc is None:
            return
        mc = self._mc
        self._mc = None
        for sub in self._subs:
            try:
                mc.unsubscribe(sub)
            except Exception:
                pass
        self._subs = []
        try:
            await asyncio.wait_for(mc.stop_auto_message_fetching(), timeout=2.0)
        except Exception:
            pass
        try:
            await asyncio.wait_for(mc.disconnect(), timeout=3.0)
        except Exception:
            pass

    async def _handle_connected(self, _event: Any) -> None:
        self._connected = True
        self._last_error = None
        if not self._connected_at:
            self._connected_at = time.time()
        await self._emit_status()

    async def _mark_disconnected(self, reason: str) -> None:
        if self._closing:
            return
        was_connected = self._connected or self._mc is not None
        if not was_connected:
            return
        logger.warning("MeshCore companion (%s) lost connection: %s", self.mode, reason)
        self._connected = False
        self._connected_at = None
        self._consecutive_health_failures = 0
        self._last_error = reason
        await self._cleanup_mc()
        await self._emit_status()
        if not self._closing:
            self.start_reconnect_loop()

    async def _handle_disconnected(self, event: Any) -> None:
        if self._closing:
            return
        payload = getattr(event, "payload", None)
        detail = payload.get("reason") if isinstance(payload, dict) else payload
        reason = f"Companion ({self.mode}) disconnected" + (f": {detail}" if detail else "")
        # Run disconnect cleanup outside meshcore's EventDispatcher._process_events() task;
        # calling mc.disconnect() from inside that callback deadlocks/recurses when
        # meshcore cancels and awaits its own dispatcher task.
        if self._disconnect_task is None or self._disconnect_task.done():
            self._disconnect_task = asyncio.create_task(self._mark_disconnected(reason))

    async def _supervisor_reconnect(self) -> None:
        delay = 5
        while not self._closing and not self._connected:
            await asyncio.sleep(delay)
            if self._closing or self._connected:
                return
            if self.mode == "serial" and (not self.serial_port or not os.path.exists(self.serial_port)):
                delay = min(30, delay + 5)
                continue
            try:
                logger.info("Attempting reconnect to MeshCore companion (%s: %s)", self.mode, self._endpoint_label())
                await self._cleanup_mc()
                await self.connect()
                return
            except Exception as exc:
                logger.warning("Reconnect to %s failed: %s", self._endpoint_label(), exc)
                delay = min(30, delay + 5)

    async def _handle_contact_msg(self, event: Any) -> None:
        payload = event.payload if isinstance(event.payload, dict) else {}
        prefix = str(payload.get("pubkey_prefix", "")).lower()
        text = str(payload.get("text", ""))
        snr = payload.get("SNR")
        path_len = payload.get("path_len")
        txt_type = int(payload.get("txt_type", 0))
        ts = int(payload.get("sender_timestamp") or time.time())

        full_key = prefix
        sender_name = f"Node-{prefix[:6]}" if prefix else "unknown"

        if self._mc is not None and prefix:
            contact = self._mc.get_contact_by_key_prefix(prefix)
            if contact is None:
                try:
                    await self._mc.ensure_contacts(follow=True)
                    contact = self._mc.get_contact_by_key_prefix(prefix)
                except Exception:
                    contact = None
            if isinstance(contact, dict):
                full_key = str(contact.get("public_key", prefix)).lower()
                sender_name = str(contact.get("adv_name") or sender_name)

        msg = IncomingMessage(
            sender_key=full_key,
            pubkey_prefix=prefix or full_key[:12],
            sender_name=sender_name,
            text=text,
            timestamp=ts,
            snr=float(snr) if snr is not None else None,
            path_len=int(path_len) if path_len is not None else None,
            txt_type=txt_type,
        )
        try:
            await self._on_message(msg)
        except Exception:
            logger.exception("Unhandled error dispatching incoming MeshCore DM from %s", prefix)

    async def _handle_channel_msg(self, event: Any) -> None:
        if not self._on_channel_message:
            return
        payload = event.payload if isinstance(event.payload, dict) else {}
        chan_idx = int(payload.get("channel_idx", 0))
        raw_text = str(payload.get("text", ""))
        sender_name, body = split_channel_sender(raw_text)
        snr = payload.get("SNR")
        path_len = payload.get("path_len")
        ts = int(payload.get("sender_timestamp") or time.time())
        ch_name = self._channels.get(chan_idx) or ("Public" if chan_idx == 0 else f"Channel {chan_idx}")

        msg = IncomingChannelMessage(
            channel_idx=chan_idx,
            channel_name=ch_name,
            sender_name=sender_name,
            text=body,
            raw_text=raw_text,
            timestamp=ts,
            snr=float(snr) if snr is not None else None,
            path_len=int(path_len) if path_len is not None else None,
        )
        try:
            await self._on_channel_message(msg)
        except Exception:
            logger.exception("Unhandled error recording incoming channel message on ch %d", chan_idx)

    async def _push_existing_contacts(self) -> None:
        if not self._on_node_discovered:
            return
        try:
            contacts = await self.get_contacts(refresh=False)
            for c in contacts:
                pkey = str(c.get("public_key") or "").lower()
                if len(pkey) < 12:
                    continue
                await self._on_node_discovered(
                    IncomingNodeDiscovery(
                        public_key=pkey,
                        name=str(c.get("adv_name") or ""),
                        node_type=int(c.get("type") or 0),
                        lat=c.get("adv_lat"),
                        lon=c.get("adv_lon"),
                        is_radio_contact=True,
                        out_path=str(c.get("out_path") or ""),
                        out_path_len=c.get("out_path_len"),
                        out_path_hash_mode=c.get("out_path_hash_mode"),
                        last_advert_ts=c.get("last_advert"),
                        source=f"{self.mode}_contact",
                    )
                )
        except Exception:
            logger.exception("Failed pushing initial radio contacts to map")

    async def _handle_new_contact(self, event: Any) -> None:
        if not self._on_node_discovered:
            return
        c = event.payload if isinstance(event.payload, dict) else {}
        pkey = str(c.get("public_key") or "").lower()
        if len(pkey) < 12:
            return
        try:
            await self._on_node_discovered(
                IncomingNodeDiscovery(
                    public_key=pkey,
                    name=str(c.get("adv_name") or ""),
                    node_type=int(c.get("type") or 0),
                    lat=c.get("adv_lat"),
                    lon=c.get("adv_lon"),
                    is_radio_contact=False,
                    out_path=str(c.get("out_path") or ""),
                    out_path_len=c.get("out_path_len"),
                    out_path_hash_mode=c.get("out_path_hash_mode"),
                    last_advert_ts=c.get("last_advert"),
                    source="new_advert",
                )
            )
        except Exception:
            logger.exception("Error handling NEW_CONTACT event")

    async def _handle_advert_event(self, event: Any) -> None:
        if not self._on_node_discovered:
            return
        payload = event.payload if isinstance(event.payload, dict) else {}
        pkey = str(payload.get("public_key") or "").lower()
        if len(pkey) < 12:
            return
        contact = self._mc.get_contact_by_key_prefix(pkey[:12]) if self._mc else None
        try:
            await self._on_node_discovered(
                IncomingNodeDiscovery(
                    public_key=pkey,
                    name=str((contact or {}).get("adv_name") or ""),
                    node_type=int((contact or {}).get("type") or 0),
                    lat=(contact or {}).get("adv_lat"),
                    lon=(contact or {}).get("adv_lon"),
                    is_radio_contact=True if contact else None,
                    out_path=(contact or {}).get("out_path"),
                    out_path_len=(contact or {}).get("out_path_len"),
                    out_path_hash_mode=(contact or {}).get("out_path_hash_mode"),
                    last_advert_ts=int(time.time()),
                    source="advert",
                )
            )
        except Exception:
            logger.exception("Error handling ADVERTISEMENT event")

    async def _handle_path_update(self, event: Any) -> None:
        if not self._on_node_discovered or not self._mc:
            return
        payload = event.payload if isinstance(event.payload, dict) else {}
        pkey = str(payload.get("public_key") or "").lower()
        if len(pkey) < 12:
            return
        try:
            await self._mc.ensure_contacts(follow=True)
            contact = self._mc.get_contact_by_key_prefix(pkey[:12])
            if isinstance(contact, dict):
                await self._on_node_discovered(
                    IncomingNodeDiscovery(
                        public_key=str(contact.get("public_key") or pkey).lower(),
                        name=str(contact.get("adv_name") or ""),
                        node_type=int(contact.get("type") or 0),
                        lat=contact.get("adv_lat"),
                        lon=contact.get("adv_lon"),
                        is_radio_contact=True,
                        out_path=str(contact.get("out_path") or ""),
                        out_path_len=contact.get("out_path_len"),
                        out_path_hash_mode=contact.get("out_path_hash_mode"),
                        last_advert_ts=contact.get("last_advert"),
                        source="path_update",
                    )
                )
        except Exception:
            logger.exception("Error handling PATH_UPDATE event")

    async def _handle_rx_log_data(self, event: Any) -> None:
        data = event.payload if isinstance(event.payload, dict) else {}
        route_type = str(data.get("route_typename") or "UNK")
        payload_type = str(data.get("payload_typename") or "UNK")
        snr = data.get("snr")
        rssi = data.get("rssi")
        path_len = int(data.get("path_len") or 0)
        path_hash_size = int(data.get("path_hash_size") or 1)
        path = str(data.get("path") or "")
        payload_length = int(data.get("payload_length") or 0)
        recv_time = int(data.get("recv_time") or time.time())

        adv_key = str(data.get("adv_key") or "").lower() or None
        adv_name = str(data.get("adv_name") or "") or None
        adv_type = int(data["adv_type"]) if data.get("adv_type") is not None else None
        adv_lat = data.get("adv_lat")
        adv_lon = data.get("adv_lon")

        # If this RF packet is a decoded Advert, upsert the discovered node on the map
        if adv_key and len(adv_key) >= 12 and self._on_node_discovered:
            try:
                await self._on_node_discovered(
                    IncomingNodeDiscovery(
                        public_key=adv_key,
                        name=adv_name or "",
                        node_type=adv_type or 0,
                        lat=float(adv_lat) if adv_lat is not None else None,
                        lon=float(adv_lon) if adv_lon is not None else None,
                        out_path=path if path else None,
                        out_path_len=path_len,
                        out_path_hash_mode=max(0, path_hash_size - 1),
                        snr=float(snr) if snr is not None else None,
                        rssi=int(rssi) if rssi is not None else None,
                        last_advert_ts=int(data.get("adv_timestamp") or recv_time),
                        source="rx_advert",
                    )
                )
            except Exception:
                logger.exception("Error recording RF advert discovery")

        if self._on_rf_packet:
            pkt_payload = data.get("pkt_payload")
            dst_hash: str | None = None
            src_hash: str | None = None
            if payload_type.upper() == "TEXT_MSG" and isinstance(pkt_payload, (bytes, bytearray)) and len(pkt_payload) >= 2:
                dst_hash = f"{pkt_payload[0]:02x}"
                src_hash = f"{pkt_payload[1]:02x}"
            pkt_hash_val = data.get("pkt_hash")
            sender_ts_val = data.get("sender_timestamp")
            pkt = IncomingRfPacket(
                recv_time=recv_time,
                route_type=route_type,
                payload_type=payload_type,
                snr=float(snr) if snr is not None else None,
                rssi=int(rssi) if rssi is not None else None,
                path_len=path_len,
                path_hash_size=path_hash_size,
                path=path,
                payload_length=payload_length,
                origin_key=adv_key,
                origin_name=adv_name,
                origin_type=adv_type,
                channel_name=str(data.get("chan_name") or "") or None,
                pkt_hash=int(pkt_hash_val) if pkt_hash_val is not None else None,
                message_text=str(data.get("message") or "") or None,
                sender_timestamp=int(sender_ts_val) if sender_ts_val is not None else None,
                dst_hash=dst_hash,
                src_hash=src_hash,
            )
            try:
                await self._on_rf_packet(pkt)
            except Exception:
                logger.exception("Error publishing RF packet")

    async def _sync_channels_unlocked(self) -> None:
        from meshcore import EventType

        if not self._mc:
            return
        found: dict[int, str] = {0: "Public"}
        for idx in range(8):
            try:
                res = await self._mc.commands.get_channel(idx)
                if res.type == EventType.CHANNEL_INFO and isinstance(res.payload, dict):
                    name = str(res.payload.get("channel_name") or "").strip()
                    if idx == 0:
                        found[0] = name or "Public"
                    elif name:
                        found[idx] = name
            except Exception:
                break
        self._channels = found

    async def get_channels(self, refresh: bool = False) -> list[dict[str, Any]]:
        if refresh and self._mc and self._connected:
            await self._sync_channels_unlocked()
        return [{"channel_idx": idx, "name": name} for idx, name in sorted(self._channels.items())]

    async def send_channel_message(self, channel_idx: int, text: str) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        res = await self._mc.commands.send_chan_msg(channel_idx, text)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"MeshCore channel send error: {res.payload}")
        return {
            "channel_idx": channel_idx,
            "text": text,
            "bytes": len(text.encode("utf-8")),
            "timestamp": int(time.time()),
        }

    async def send_message(
        self,
        destination_key: str,
        text: str,
        use_retry: bool = True,
        max_attempts: int = 2,
        max_flood_attempts: int = 1,
    ) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")

        key = destination_key.strip().lower()
        if len(key) == 64 and self._mc.get_contact_by_key_prefix(key[:12]) is None:
            try:
                await self.ensure_contact(public_key=key, name=key[:12])
            except Exception as exc:
                logger.warning("Auto-add contact %s before send failed: %s", key[:12], exc)
        dst: Any = self._mc.get_contact_by_key_prefix(key[:12]) or key

        if use_retry:
            flood_after = (
                max(1, max_attempts - max_flood_attempts)
                if max_flood_attempts > 0 and max_attempts > 1
                else max_attempts
            )
            res = await self._mc.commands.send_msg_with_retry(
                dst,
                text,
                max_attempts=max_attempts,
                max_flood_attempts=max_flood_attempts,
                flood_after=flood_after,
            )
            acked = res is not None and res.type != EventType.ERROR
            if res is None:
                return {
                    "destination": key,
                    "text": text,
                    "bytes": len(text.encode("utf-8")),
                    "timestamp": int(time.time()),
                    "acked": False,
                }
            if res.type == EventType.ERROR:
                raise RuntimeError(f"MeshCore send error: {res.payload}")
            return {
                "destination": key,
                "text": text,
                "bytes": len(text.encode("utf-8")),
                "timestamp": int(time.time()),
                "acked": acked,
            }

        res = await self._mc.commands.send_msg(dst, text)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"MeshCore send error: {res.payload}")
        return {
            "destination": key,
            "text": text,
            "bytes": len(text.encode("utf-8")),
            "timestamp": int(time.time()),
            "acked": True,
        }

    async def get_contacts(self, refresh: bool = False) -> list[dict[str, Any]]:
        if not self._mc or not self._connected:
            return []
        if refresh:
            await self._mc.commands.get_contacts()
        else:
            await self._mc.ensure_contacts(follow=True)
        raw = self._mc.contacts or {}
        out: list[dict[str, Any]] = []
        items = raw.values() if isinstance(raw, dict) else raw
        for c in items:
            if not isinstance(c, dict):
                continue
            pkey = str(c.get("public_key", "")).lower()
            out.append(
                {
                    "public_key": pkey,
                    "pubkey_prefix": pkey[:12],
                    "adv_name": c.get("adv_name", ""),
                    "type": c.get("type", 0),
                    "adv_lat": c.get("adv_lat"),
                    "adv_lon": c.get("adv_lon"),
                    "out_path": c.get("out_path", ""),
                    "out_path_len": c.get("out_path_len", -1),
                    "out_path_hash_mode": c.get("out_path_hash_mode", 0),
                    "last_advert": c.get("last_advert"),
                    "source": f"{self.mode}_radio",
                }
            )
        return out

    async def send_advert(self, flood: bool = True) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        res = await self._mc.commands.send_advert(flood=flood)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Advert failed: {res.payload}")
        return {"ok": True, "flood": flood}

    async def sync_clock(self) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        now_ts = int(time.time())
        res = await self._mc.commands.set_time(now_ts)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Clock sync failed: {res.payload}")
        return {"ok": True, "timestamp": now_ts}

    async def set_identity(
        self, name: str | None = None, lat: float | None = None, lon: float | None = None
    ) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        if name is not None:
            res = await self._mc.commands.set_name(name.strip())
            if res.type == EventType.ERROR:
                raise RuntimeError(f"Failed setting node name: {res.payload}")
        if lat is not None and lon is not None:
            res = await self._mc.commands.set_coords(float(lat), float(lon))
            if res.type == EventType.ERROR:
                raise RuntimeError(f"Failed setting coordinates: {res.payload}")
        try:
            await self._mc.commands.send_appstart()
        except Exception:
            pass
        await self._emit_status()
        return self.get_status()

    async def set_device_pin(self, pin: int) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        if pin != 0 and not (100000 <= pin <= 999999):
            raise ValueError("PIN must be a 6-digit number (100000–999999) or 0 for dynamic/random PIN")
        res = await self._mc.commands.set_devicepin(int(pin))
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Failed setting device PIN: {res.payload}")
        return {"ok": True, "dynamic": pin == 0}

    async def reboot_device(self) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        try:
            res = await asyncio.wait_for(self._mc.commands.reboot(), timeout=4.0)
            if res is not None and res.type == EventType.ERROR:
                raise RuntimeError(f"Reboot failed: {res.payload}")
        except asyncio.TimeoutError:
            # Companion often drops BLE/USB immediately on reboot before sending OK
            pass
        except RuntimeError:
            raise
        except Exception as exc:
            logger.info("Companion link dropped during reboot (expected): %s", exc)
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
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        res = await self._mc.commands.set_radio(float(freq), float(bw), int(sf), int(cr))
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Failed setting LoRa radio params: {res.payload}")
        if tx_power is not None:
            res_tx = await self._mc.commands.set_tx_power(int(tx_power))
            if res_tx.type == EventType.ERROR:
                raise RuntimeError(f"Failed setting TX power: {res_tx.payload}")
        try:
            await self._mc.commands.send_appstart()
        except Exception:
            pass
        await self._emit_status()
        return self.get_status()

    async def export_contact_uri(self, key: str | None = None) -> str:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        res = await self._mc.commands.export_contact(key=key)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Export contact failed: {res.payload}")
        payload = res.payload
        if isinstance(payload, dict):
            uri = str(payload.get("uri") or "")
        else:
            uri = str(payload or "")
        if not uri:
            raise RuntimeError("Radio returned empty contact URI")
        return uri

    async def import_contact_uri(self, uri: str) -> dict[str, Any]:
        import re
        from urllib.parse import parse_qs, urlparse
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        cleaned = uri.strip().replace("\r", "").replace("\n", "")

        # Support MeshCore QR URI format: meshcore://contact/add?name=...&public_key=...&type=1
        if cleaned.lower().startswith("meshcore://contact/add"):
            parsed = urlparse(cleaned)
            qs = parse_qs(parsed.query)
            pub = re.sub(r"\s+", "", (qs.get("public_key") or [""])[0]).lower()
            name = (qs.get("name") or ["MeshNode"])[0].strip()[:32]
            try:
                node_type = int((qs.get("type") or ["1"])[0].strip())
            except ValueError:
                node_type = 1
            if len(pub) != 64:
                raise ValueError("Invalid contact QR URI: public_key must be 64 hex characters")
            try:
                bytes.fromhex(pub)
            except ValueError as exc:
                raise ValueError("Invalid contact QR URI: public_key is not valid hex") from exc
            contact = {
                "public_key": pub,
                "type": max(1, min(4, node_type)),
                "flags": 0,
                "out_path_len": -1,
                "out_path": "",
                "out_path_hash_mode": 0,
                "adv_name": name,
                "last_advert": int(time.time()),
                "adv_lat": 0.0,
                "adv_lon": 0.0,
            }
            res = await self._mc.commands.add_contact(contact)
            if res.type == EventType.ERROR:
                raise RuntimeError(f"Add contact failed: {res.payload}")
            await self._mc.commands.get_contacts()
            await self._push_existing_contacts()
            return {"ok": True}

        cleaned_hex = re.sub(r"\s+", "", cleaned)
        if cleaned_hex.lower().startswith("meshcore://"):
            cleaned_hex = cleaned_hex[len("meshcore://") :]
        try:
            card_bytes = bytes.fromhex(cleaned_hex)
        except ValueError as exc:
            raise ValueError(
                "Invalid meshcore:// contact URI (expected meshcore://contact/add?... or hex advert payload)"
            ) from exc
        res = await self._mc.commands.import_contact(card_bytes)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Import contact failed: {res.payload}")
        await self._mc.commands.get_contacts()
        await self._push_existing_contacts()
        return {"ok": True}

    async def ensure_contact(self, *, public_key: str, name: str, node_type: int = 1) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            return {"ok": False, "added": False, "reason": "not_connected"}
        pub = public_key.strip().lower()
        if len(pub) != 64:
            return {"ok": False, "added": False, "reason": "prefix_only"}
        try:
            bytes.fromhex(pub)
        except ValueError:
            return {"ok": False, "added": False, "reason": "invalid_hex"}
        if self._mc.get_contact_by_key_prefix(pub[:12]) is not None:
            return {"ok": True, "added": False, "already_present": True}
        contact = {
            "public_key": pub,
            "type": max(1, min(4, int(node_type))),
            "flags": 0,
            "out_path_len": -1,
            "out_path": "",
            "out_path_hash_mode": 0,
            "adv_name": (name.strip() or pub[:12])[:32],
            "last_advert": int(time.time()),
            "adv_lat": 0.0,
            "adv_lon": 0.0,
        }
        res = await self._mc.commands.add_contact(contact)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Add contact failed: {res.payload}")
        logger.info("Synced allowed client %s (%s) to companion radio contacts", contact["adv_name"], pub[:12])
        await self._mc.commands.get_contacts()
        await self._push_existing_contacts()
        return {"ok": True, "added": True}

    async def set_channel(
        self, channel_idx: int, name: str, secret_hex: str | None = None
    ) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        secret_bytes = bytes.fromhex(secret_hex) if secret_hex else None
        res = await self._mc.commands.set_channel(channel_idx, name.strip(), secret_bytes)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Set channel failed: {res.payload}")
        await self._sync_channels_unlocked()
        return {"ok": True, "channels": await self.get_channels()}

    async def delete_channel(self, channel_idx: int) -> dict[str, Any]:
        from meshcore import EventType

        if channel_idx == 0:
            raise ValueError("Cannot delete default Public channel (0)")
        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        res = await self._mc.commands.set_channel(channel_idx, "", b"\x00" * 16)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Delete channel failed: {res.payload}")
        await self._sync_channels_unlocked()
        return {"ok": True, "channels": await self.get_channels()}

    async def remove_contact(self, key: str) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        dst: Any = self._mc.get_contact_by_key_prefix(key[:12].lower()) or key.lower()
        res = await self._mc.commands.remove_contact(dst)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Remove contact failed: {res.payload}")
        return {"ok": True}

    async def reset_contact_path(self, key: str) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        dst: Any = self._mc.get_contact_by_key_prefix(key[:12].lower()) or key.lower()
        res = await self._mc.commands.reset_path(dst)
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Reset path failed: {res.payload}")
        return {"ok": True}

    async def discover_contact_path(self, key: str) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        dst: Any = self._mc.get_contact_by_key_prefix(key[:12].lower()) or key.lower()
        res = await self._mc.commands.send_path_discovery_sync(dst, timeout=12)
        if res is None:
            raise TimeoutError("Path discovery timed out with no response")
        if res.type == EventType.ERROR:
            raise RuntimeError(f"Path discovery failed: {res.payload}")
        return {"ok": True, "result": res.payload}

    async def request_contact_status(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        prefix = key[:12].lower()
        dst: Any = self._mc.get_contact_by_key_prefix(prefix) or key.lower()
        waiter = asyncio.create_task(
            self._mc.wait_for_event(EventType.STATUS_RESPONSE, {"pubkey_prefix": prefix}, timeout=timeout)
        )
        try:
            res = await self._mc.commands.send_statusreq(dst)
            if res.type == EventType.ERROR:
                waiter.cancel()
                raise RuntimeError(f"Status request failed: {res.payload}")
            evt = await waiter
            if evt is None:
                raise TimeoutError("No status response received within timeout")
            return {"ok": True, "status": evt.payload}
        finally:
            if not waiter.done():
                waiter.cancel()

    async def request_contact_telemetry(self, key: str, timeout: float = 12.0) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        prefix = key[:12].lower()
        dst: Any = self._mc.get_contact_by_key_prefix(prefix) or key.lower()
        waiter = asyncio.create_task(
            self._mc.wait_for_event(EventType.TELEMETRY_RESPONSE, {"pubkey_prefix": prefix}, timeout=timeout)
        )
        try:
            res = await self._mc.commands.send_telemetry_req(dst)
            if res.type == EventType.ERROR:
                waiter.cancel()
                raise RuntimeError(f"Telemetry request failed: {res.payload}")
            evt = await waiter
            if evt is None:
                raise TimeoutError("No telemetry response received within timeout")
            return {"ok": True, "telemetry": evt.payload}
        finally:
            if not waiter.done():
                waiter.cancel()

    async def trace_path(self, path_hex: str = "", timeout: float = 12.0) -> dict[str, Any]:
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        tag = int(time.time() * 1000) & 0xFFFFFFFF
        waiter = asyncio.create_task(
            self._mc.wait_for_event(EventType.TRACE_DATA, {"tag": tag}, timeout=timeout)
        )
        await asyncio.sleep(0)
        started = time.monotonic()
        try:
            res = await self._mc.commands.send_trace(tag=tag, path=path_hex.strip() or None)
            if res.type == EventType.ERROR:
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)
                raise RuntimeError(f"Trace failed: {res.payload}")
            evt = await waiter
            if evt is None:
                raise TimeoutError("Trace timed out with no response")
            rtt_ms = int((time.monotonic() - started) * 1000)
            return {"ok": True, "rtt_ms": rtt_ms, "trace": evt.payload}
        finally:
            if not waiter.done():
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)

    async def export_radio_backup(self, include_private_key: bool = True) -> dict[str, Any]:
        from datetime import datetime, timezone
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")

        warnings: list[str] = []

        # Refresh self_info and device_info before capturing state
        try:
            await self._mc.commands.send_appstart()
        except Exception as exc:
            warnings.append(f"Could not refresh self_info: {exc}")
        try:
            dev_res = await self._mc.commands.send_device_query()
            if dev_res.type != EventType.ERROR and isinstance(dev_res.payload, dict):
                self._device_info = dev_res.payload
        except Exception as exc:
            warnings.append(f"Could not refresh device_info: {exc}")

        si = dict(self._mc.self_info or {})
        public_key = str(si.get("public_key") or "").strip().lower()

        # 1. Export Ed25519 private key (64 bytes -> 128 hex chars)
        private_key_hex: str | None = None
        private_key_status = "skipped"
        if include_private_key:
            try:
                pk_res = await self._mc.commands.export_private_key()
                disabled_type = getattr(EventType, "DISABLED", None)
                pk_type = getattr(EventType, "PRIVATE_KEY", None)
                if pk_res is None:
                    private_key_status = "error"
                    warnings.append("Radio did not respond to private key export.")
                elif disabled_type is not None and pk_res.type == disabled_type:
                    private_key_status = "disabled"
                    warnings.append(
                        "Private key export is disabled in this firmware build — restoring this backup will NOT preserve the node's public key."
                    )
                elif pk_res.type == EventType.ERROR:
                    private_key_status = "error"
                    warnings.append(f"Private key export returned error: {pk_res.payload}")
                elif pk_type is None or pk_res.type == pk_type:
                    payload = pk_res.payload
                    raw_key = payload.get("private_key") if isinstance(payload, dict) else payload
                    if isinstance(raw_key, (bytes, bytearray)):
                        hex_val = bytes(raw_key).hex().lower()
                    elif isinstance(raw_key, str):
                        hex_val = raw_key.strip().lower()
                    else:
                        hex_val = ""
                    if len(hex_val) == 128:
                        private_key_hex = hex_val
                        private_key_status = "ok"
                    else:
                        private_key_status = "error"
                        warnings.append(f"Unexpected private key length ({len(hex_val)} hex chars; expected 128).")
                else:
                    private_key_status = "error"
                    warnings.append(f"Unexpected private key response type: {pk_res.type}")
            except Exception as exc:
                private_key_status = "error"
                warnings.append(f"Private key export failed: {exc}")

        # 2. Export channels (including 16-byte secrets)
        raw_max_ch = self._device_info.get("max_channels")
        try:
            max_channels = max(8, min(int(raw_max_ch), 40)) if raw_max_ch else 8
        except (TypeError, ValueError):
            max_channels = 8

        channels: list[dict[str, Any]] = []
        channel_names: dict[int, str] = {0: "Public"}
        for idx in range(max_channels):
            try:
                res = await self._mc.commands.get_channel(idx)
                if res.type == EventType.ERROR:
                    if idx >= 8:
                        break
                    continue
                if res.type == EventType.CHANNEL_INFO and isinstance(res.payload, dict):
                    name = str(res.payload.get("channel_name") or "").strip()
                    raw_secret = res.payload.get("channel_secret")
                    if isinstance(raw_secret, (bytes, bytearray)):
                        secret_hex = bytes(raw_secret).hex().lower()
                    elif isinstance(raw_secret, str):
                        secret_hex = raw_secret.strip().lower()
                    else:
                        secret_hex = ""
                    all_zero = (not secret_hex) or set(secret_hex) == {"0"}
                    if idx == 0:
                        eff_name = name or "Public"
                        channel_names[0] = eff_name
                        channels.append(
                            {
                                "channel_idx": 0,
                                "name": eff_name,
                                "secret_hex": secret_hex,
                            }
                        )
                    elif name or not all_zero:
                        if name:
                            channel_names[idx] = name
                        channels.append(
                            {
                                "channel_idx": idx,
                                "name": name,
                                "secret_hex": secret_hex,
                            }
                        )
            except Exception:
                break
        self._channels = channel_names

        # 3. Export contacts directly from radio flash
        contacts: list[dict[str, Any]] = []
        try:
            await self._mc.commands.get_contacts()
            raw_contacts = self._mc.contacts or {}
            items = raw_contacts.values() if isinstance(raw_contacts, dict) else raw_contacts
            for c in items:
                if not isinstance(c, dict):
                    continue
                pkey = str(c.get("public_key") or "").strip().lower()
                if len(pkey) != 64:
                    continue
                contacts.append(
                    {
                        "public_key": pkey,
                        "adv_name": str(c.get("adv_name") or "").strip(),
                        "type": int(c.get("type") or 1),
                        "flags": int(c.get("flags") or 0),
                        "adv_lat": float(c.get("adv_lat") or 0.0),
                        "adv_lon": float(c.get("adv_lon") or 0.0),
                        "out_path": str(c.get("out_path") or ""),
                        "out_path_len": int(c.get("out_path_len") if c.get("out_path_len") is not None else -1),
                        "out_path_hash_mode": int(c.get("out_path_hash_mode") or 0),
                        "last_advert": int(c.get("last_advert") or 0),
                    }
                )
        except Exception as exc:
            warnings.append(f"Contact export failed: {exc}")

        radio_params: dict[str, Any] = {}
        for dst_key, src_key in (
            ("freq", "radio_freq"),
            ("bw", "radio_bw"),
            ("sf", "radio_sf"),
            ("cr", "radio_cr"),
            ("tx_power", "tx_power"),
        ):
            if si.get(src_key) is not None:
                radio_params[dst_key] = si[src_key]

        other_params: dict[str, Any] = {}
        for k in (
            "manual_add_contacts",
            "telemetry_mode_base",
            "telemetry_mode_loc",
            "telemetry_mode_env",
            "adv_loc_policy",
            "multi_acks",
        ):
            if si.get(k) is not None:
                other_params[k] = si[k]

        return {
            "format": "meshcore_radio_backup",
            "version": 1,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "device": {
                "firmware": self._device_info.get("ver") or self._device_info.get("model") or "",
                "model": self._device_info.get("model") or "",
                "public_key": public_key,
                "max_channels": max_channels,
                "max_contacts": self._device_info.get("max_contacts"),
                "transport_mode": self.mode,
            },
            "identity": {
                "name": str(si.get("name") or ""),
                "adv_type": int(si.get("adv_type") or 1),
                "adv_lat": si.get("adv_lat"),
                "adv_lon": si.get("adv_lon"),
                "private_key_hex": private_key_hex,
                "private_key_status": private_key_status,
            },
            "radio_params": radio_params,
            "other_params": other_params,
            "ble_pin": None,
            "channels": channels,
            "contacts": contacts,
            "warnings": warnings,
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
        from meshcore import EventType

        if not self._mc or not self._connected:
            raise RuntimeError("MeshCore companion radio is not connected")
        if not isinstance(backup, dict):
            raise ValueError("Backup payload must be a JSON object")

        applied: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        counts = {"channels": 0, "contacts": 0}
        reboot_recommended = False
        restored_pin: int | None = None

        identity = backup.get("identity") if isinstance(backup.get("identity"), dict) else {}

        # 1. Private key
        if restore_private_key:
            pk_hex = str(identity.get("private_key_hex") or "").strip().lower()
            if pk_hex:
                try:
                    pk_bytes = bytes.fromhex(pk_hex)
                    if len(pk_bytes) != 64:
                        raise ValueError(f"Expected 64-byte (128-hex) private key, got {len(pk_bytes)} bytes")
                    res = await self._mc.commands.import_private_key(pk_bytes)
                    if res.type == EventType.ERROR:
                        errors.append(f"Private key import failed: {res.payload}")
                    else:
                        applied.append("private_key")
                        reboot_recommended = True
                except Exception as exc:
                    errors.append(f"Private key import failed: {exc}")
            else:
                skipped.append("private_key")

        # 2. Identity (name + GPS coords)
        if restore_identity:
            name = str(identity.get("name") or "").strip()
            lat = identity.get("adv_lat")
            lon = identity.get("adv_lon")
            id_done = False
            if name:
                try:
                    res = await self._mc.commands.set_name(name[:32])
                    if res.type == EventType.ERROR:
                        errors.append(f"Set name failed: {res.payload}")
                    else:
                        id_done = True
                except Exception as exc:
                    errors.append(f"Set name failed: {exc}")
            if lat is not None and lon is not None:
                try:
                    res = await self._mc.commands.set_coords(float(lat), float(lon))
                    if res.type == EventType.ERROR:
                        errors.append(f"Set coordinates failed: {res.payload}")
                    else:
                        id_done = True
                except Exception as exc:
                    errors.append(f"Set coordinates failed: {exc}")
            if id_done:
                applied.append("identity")
            elif not name and (lat is None or lon is None):
                skipped.append("identity")

        # 3. Radio RF parameters
        if restore_radio_params:
            rp = backup.get("radio_params") if isinstance(backup.get("radio_params"), dict) else {}
            if all(rp.get(k) is not None for k in ("freq", "bw", "sf", "cr")):
                try:
                    res = await self._mc.commands.set_radio(
                        float(rp["freq"]), float(rp["bw"]), int(rp["sf"]), int(rp["cr"])
                    )
                    if res.type == EventType.ERROR:
                        errors.append(f"Set LoRa RF params failed: {res.payload}")
                    else:
                        applied.append("radio_params")
                except Exception as exc:
                    errors.append(f"Set LoRa RF params failed: {exc}")
            else:
                skipped.append("radio_params")
            if rp.get("tx_power") is not None:
                try:
                    res_tx = await self._mc.commands.set_tx_power(int(rp["tx_power"]))
                    if res_tx.type == EventType.ERROR:
                        errors.append(f"Set TX power failed: {res_tx.payload}")
                    else:
                        applied.append("tx_power")
                except Exception as exc:
                    errors.append(f"Set TX power failed: {exc}")

        # 4. Other radio parameters (manual_add_contacts, telemetry modes, adv_loc_policy, multi_acks)
        if restore_other_params:
            op = backup.get("other_params") if isinstance(backup.get("other_params"), dict) else {}
            req_base = (
                "manual_add_contacts",
                "telemetry_mode_base",
                "telemetry_mode_loc",
                "telemetry_mode_env",
                "adv_loc_policy",
            )
            if all(op.get(k) is not None for k in req_base):
                try:
                    if op.get("multi_acks") is not None and hasattr(self._mc.commands, "set_other_params_from_infos"):
                        infos = {
                            "manual_add_contacts": int(bool(op["manual_add_contacts"])),
                            "telemetry_mode_base": int(op["telemetry_mode_base"]),
                            "telemetry_mode_loc": int(op["telemetry_mode_loc"]),
                            "telemetry_mode_env": int(op["telemetry_mode_env"]),
                            "adv_loc_policy": int(op["adv_loc_policy"]),
                            "multi_acks": int(op["multi_acks"]),
                        }
                        res = await self._mc.commands.set_other_params_from_infos(infos)
                    else:
                        res = await self._mc.commands.set_other_params(
                            bool(op["manual_add_contacts"]),
                            int(op["telemetry_mode_base"]),
                            int(op["telemetry_mode_loc"]),
                            int(op["telemetry_mode_env"]),
                            int(op["adv_loc_policy"]),
                        )
                    if res.type == EventType.ERROR:
                        errors.append(f"Set other params failed: {res.payload}")
                    else:
                        applied.append("other_params")
                except Exception as exc:
                    errors.append(f"Set other params failed: {exc}")
            else:
                skipped.append("other_params")

        # 5. BLE PIN (optional — off by default so USB/new-PIN users aren't locked out unexpectedly)
        if restore_pin:
            raw_pin = backup.get("ble_pin")
            if raw_pin is not None and str(raw_pin).strip() != "":
                try:
                    pin_val = int(str(raw_pin).strip())
                    if pin_val != 0 and not (100000 <= pin_val <= 999999):
                        raise ValueError("PIN must be 100000–999999 or 0")
                    res = await self._mc.commands.set_devicepin(pin_val)
                    if res.type == EventType.ERROR:
                        errors.append(f"Set BLE PIN failed: {res.payload}")
                    else:
                        restored_pin = pin_val
                        applied.append("ble_pin")
                        reboot_recommended = True
                except Exception as exc:
                    errors.append(f"Set BLE PIN failed: {exc}")
            else:
                skipped.append("ble_pin")

        # 6. Channels
        if restore_channels:
            ch_list = backup.get("channels") if isinstance(backup.get("channels"), list) else []
            for ch in ch_list:
                if not isinstance(ch, dict) or ch.get("channel_idx") is None:
                    continue
                try:
                    idx = int(ch["channel_idx"])
                    ch_name = str(ch.get("name") or "").strip()
                    if idx == 0 and not ch_name:
                        ch_name = "Public"
                    sec_hex = str(ch.get("secret_hex") or "").strip().lower()
                    sec_bytes = bytes.fromhex(sec_hex) if len(sec_hex) == 32 else None
                    if not ch_name and sec_bytes is None:
                        continue
                    res = await self._mc.commands.set_channel(idx, ch_name[:32], sec_bytes)
                    if res.type == EventType.ERROR:
                        errors.append(f"Channel {idx} ({ch_name}) failed: {res.payload}")
                    else:
                        counts["channels"] += 1
                except Exception as exc:
                    errors.append(f"Channel {ch.get('channel_idx')} failed: {exc}")
            if counts["channels"] > 0:
                applied.append("channels")
            await self._sync_channels_unlocked()

        # 7. Contacts
        if restore_contacts:
            c_list = backup.get("contacts") if isinstance(backup.get("contacts"), list) else []
            for c in c_list:
                if not isinstance(c, dict):
                    continue
                pub = str(c.get("public_key") or "").strip().lower()
                if len(pub) != 64:
                    continue
                try:
                    bytes.fromhex(pub)
                    out_path_len = -1 if reset_contact_paths else int(
                        c.get("out_path_len") if c.get("out_path_len") is not None else -1
                    )
                    out_path = "" if reset_contact_paths else str(c.get("out_path") or "")
                    payload = {
                        "public_key": pub,
                        "type": max(1, min(4, int(c.get("type") or 1))),
                        "flags": int(c.get("flags") or 0),
                        "out_path_len": out_path_len,
                        "out_path": out_path,
                        "out_path_hash_mode": int(c.get("out_path_hash_mode") or 0),
                        "adv_name": (str(c.get("adv_name") or "").strip() or pub[:12])[:32],
                        "last_advert": int(c.get("last_advert") or int(time.time())),
                        "adv_lat": float(c.get("adv_lat") or 0.0),
                        "adv_lon": float(c.get("adv_lon") or 0.0),
                    }
                    res = await self._mc.commands.add_contact(payload)
                    if res.type == EventType.ERROR:
                        errors.append(f"Contact {payload['adv_name']} ({pub[:12]}) failed: {res.payload}")
                    else:
                        counts["contacts"] += 1
                except Exception as exc:
                    errors.append(f"Contact {pub[:12]} failed: {exc}")
            if counts["contacts"] > 0:
                applied.append("contacts")
            try:
                await self._mc.commands.get_contacts()
                await self._push_existing_contacts()
            except Exception:
                pass

        # 8. Sync UTC clock
        if sync_clock:
            try:
                res = await self._mc.commands.set_time(int(time.time()))
                if res.type != EventType.ERROR:
                    applied.append("clock")
            except Exception:
                pass

        # Refresh self_info & notify UI
        try:
            await self._mc.commands.send_appstart()
        except Exception:
            pass
        await self._emit_status()

        return {
            "ok": len(errors) == 0,
            "applied": applied,
            "skipped": skipped,
            "counts": counts,
            "errors": errors,
            "reboot_recommended": reboot_recommended,
            "restored_pin": restored_pin,
            "radio": self.get_status(),
        }

    def get_status(self) -> dict[str, Any]:
        alive = self.is_connected
        info = None
        if self._mc is not None and alive:
            si = dict(self._mc.self_info or {})
            pkey = str(si.get("public_key", "")).lower()
            info = {
                "name": si.get("name", ""),
                "public_key": pkey,
                "pubkey_prefix": pkey[:12] if pkey else "",
                "adv_type": si.get("adv_type", 1),
                "adv_lat": si.get("adv_lat"),
                "adv_lon": si.get("adv_lon"),
                "radio_freq": si.get("radio_freq"),
                "radio_bw": si.get("radio_bw"),
                "radio_sf": si.get("radio_sf"),
                "radio_cr": si.get("radio_cr"),
                "tx_power": si.get("tx_power"),
                "max_tx_power": si.get("max_tx_power"),
                "battery_mv": self._battery_mv,
                "firmware": self._device_info.get("ver")
                or self._device_info.get("model")
                or f"MeshCore ({self.mode.upper()})",
            }
        return {
            "mode": self.mode,
            "connected": alive,
            "endpoint": self._endpoint_label(),
            "port": self.serial_port if self.mode == "serial" else None,
            "baudrate": self.serial_baudrate if self.mode == "serial" else None,
            "tcp_host": self.tcp_host if self.mode == "tcp" else None,
            "tcp_port": self.tcp_port if self.mode == "tcp" else None,
            "ble_address": self.ble_address if self.mode == "ble" else None,
            "last_error": self._last_error,
            "uptime_seconds": int(time.time() - self._connected_at) if (alive and self._connected_at) else 0,
            "self_info": info,
            "radio_stats": self._radio_stats if alive else {},
        }


class TransportManager:
    """Owns the active MeshCore companion transport (USB Serial, TCP/Wi-Fi, or BLE)."""

    def __init__(
        self,
        on_message: MessageCallback,
        on_status_change: StatusCallback,
        on_channel_message: ChannelMessageCallback | None = None,
        on_node_discovered: NodeDiscoveryCallback | None = None,
        on_rf_packet: RfPacketCallback | None = None,
    ) -> None:
        self._on_message = on_message
        self._on_status_change = on_status_change
        self._on_channel_message = on_channel_message
        self._on_node_discovered = on_node_discovered
        self._on_rf_packet = on_rf_packet
        self._lock = asyncio.Lock()
        self._startup_task: asyncio.Task | None = None
        self.transport: BaseMeshTransport = MeshCoreTransport(
            mode="serial",
            on_message=on_message,
            on_status_change=on_status_change,
            on_channel_message=on_channel_message,
            on_node_discovered=on_node_discovered,
            on_rf_packet=on_rf_packet,
        )

    async def start_from_settings(self, settings: dict[str, Any]) -> None:
        mode = settings.get("transport_mode", "serial")
        auto_connect = bool(settings.get("auto_connect", True))
        async with self._lock:
            self._build_transport_unlocked(settings)
            if not auto_connect:
                return
            # Avoid logging a noisy error on first boot before a serial port or TCP host is configured
            if mode == "serial" and not str(settings.get("serial_port") or "").strip():
                logger.info("No serial port configured yet; waiting for configuration in Radio & Settings.")
                return
            if mode == "tcp" and not str(settings.get("tcp_host") or "").strip():
                logger.info("No TCP host configured yet; waiting for configuration in Radio & Settings.")
                return
            # Run initial radio connection in the background so the Web UI starts immediately
            # even if a BLE/TCP/Serial radio is currently powered off or out of range.
            target = self.transport
            self._startup_task = asyncio.create_task(self._background_initial_connect(target, mode))

    async def _background_initial_connect(self, target: BaseMeshTransport, mode: str) -> None:
        try:
            await target.connect()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Auto-connect failed in %s mode (%s). Gateway web UI remains online and will retry in background.",
                mode,
                exc,
            )
            if self.transport is target and isinstance(target, MeshCoreTransport):
                target.start_reconnect_loop()

    async def _cancel_startup_task(self) -> None:
        t = self._startup_task
        self._startup_task = None
        if t and not t.done():
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)

    async def reconnect(self, settings: dict[str, Any]) -> dict[str, Any]:
        await self._cancel_startup_task()
        async with self._lock:
            await self.transport.disconnect()
            self._build_transport_unlocked(settings)
            await self.transport.connect()
            return self.transport.get_status()

    async def apply_settings(self, settings: dict[str, Any], connect_now: bool = False) -> tuple[dict[str, Any], str | None]:
        """Update transport configuration immediately so UI status always matches saved mode."""
        await self._cancel_startup_task()
        async with self._lock:
            was_connected = self.transport.is_connected
            await self.transport.disconnect()
            self._build_transport_unlocked(settings)
            await self._on_status_change(self.transport.get_status())

            err: str | None = None
            mode = settings.get("transport_mode", "serial")
            has_target = (
                (mode == "serial" and bool(str(settings.get("serial_port") or "").strip()))
                or (mode == "tcp" and bool(str(settings.get("tcp_host") or "").strip()))
                or (mode == "ble")
            )
            if connect_now or (was_connected and has_target):
                try:
                    await self.transport.connect()
                except Exception as exc:
                    err = str(exc)
            return self.transport.get_status(), err

    async def disconnect(self) -> dict[str, Any]:
        await self._cancel_startup_task()
        async with self._lock:
            await self.transport.disconnect()
            return self.transport.get_status()

    def _build_transport_unlocked(self, settings: dict[str, Any]) -> None:
        mode = str(settings.get("transport_mode") or "serial")
        if mode not in ("serial", "tcp", "ble"):
            mode = "serial"
        self.transport = MeshCoreTransport(
            mode=mode,
            on_message=self._on_message,
            on_status_change=self._on_status_change,
            on_channel_message=self._on_channel_message,
            on_node_discovered=self._on_node_discovered,
            on_rf_packet=self._on_rf_packet,
            serial_port=str(settings.get("serial_port") or ""),
            serial_baudrate=int(settings.get("serial_baudrate") or 115200),
            tcp_host=str(settings.get("tcp_host") or ""),
            tcp_port=int(settings.get("tcp_port") or 5000),
            ble_address=str(settings.get("ble_address") or ""),
            ble_pin=str(settings.get("ble_pin") or ""),
            auto_sync_clock=bool(settings.get("auto_sync_clock", True)),
            stats_poll_seconds=int(settings.get("stats_poll_seconds", 120)),
        )

    def get_status(self) -> dict[str, Any]:
        return self.transport.get_status()
