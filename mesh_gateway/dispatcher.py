"""Command parser, role-based authorization, execution, reply chunking, and SSE bus."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import shlex
import time
from collections import Counter, deque
from typing import Any

from mesh_gateway.actions import ActionExecutor
from mesh_gateway.chunker import chunk_message
from mesh_gateway.db import Database, utc_now_iso
from mesh_gateway.ha_client import HomeAssistantClient
from mesh_gateway.plugins import PluginContext, PluginManager
from mesh_gateway.traffic import MeshTrafficGovernor, TrafficPolicyError
from mesh_gateway.transport import (
    IncomingChannelMessage,
    IncomingMessage,
    IncomingNodeDiscovery,
    IncomingRfPacket,
    TransportManager,
)

logger = logging.getLogger(__name__)


class EventBroker:
    """In-memory async pub/sub fan-out for Server-Sent Events (SSE) to web clients."""

    def __init__(self) -> None:
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._queues.discard(q)

    async def publish(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, "data": data}
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._queues):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    dead.append(q)
        for q in dead:
            self._queues.discard(q)


class CommandDispatcher:
    def __init__(self, db: Database, plugin_manager: PluginManager) -> None:
        self.db = db
        self.plugin_manager = plugin_manager
        self.ha_client = HomeAssistantClient(self.db.get_settings)
        self.executor = ActionExecutor(plugin_manager, ha_client=self.ha_client)
        self.traffic = MeshTrafficGovernor(self.db.get_settings())
        self.events = EventBroker()
        self.transport_manager = TransportManager(
            on_message=self.handle_incoming_message,
            on_status_change=self._on_transport_status,
            on_channel_message=self.handle_incoming_channel_message,
            on_node_discovered=self.handle_node_discovered,
            on_rf_packet=self.handle_rf_packet,
        )
        # (client_id, command_id) -> monotonic timestamp of last successful execution
        self._cooldowns: dict[tuple[int, int], float] = {}
        # (client_id, code) -> pending two-step confirmation payload
        self._pending_confirmations: dict[tuple[int, str], dict[str, Any]] = {}
        self._prune_task: asyncio.Task | None = None
        self._was_connected: bool = False
        # Live RF packet feed and rolling stats for Map & Live Traffic Status
        self._rf_packets: deque[dict[str, Any]] = deque(maxlen=150)
        self._rf_timestamps: deque[float] = deque(maxlen=2000)
        self._rf_total: int = 0
        self._rf_flood: int = 0
        self._rf_direct: int = 0
        self._rf_by_type: Counter[str] = Counter()
        self._rf_last_snr: float | None = None
        self._rf_last_rssi: int | None = None
        self._rf_seq: int = 0
        # Recent outbound messages awaiting flood-routed repeater echoes from RX_LOG_DATA
        self._outbound_echo_trackers: deque[dict[str, Any]] = deque(maxlen=60)

    async def startup(self) -> None:
        settings = self.db.get_settings()
        self._prune_stale_once(settings)
        self._prune_task = asyncio.create_task(self._prune_loop())
        await self.transport_manager.start_from_settings(settings)

    async def shutdown(self) -> None:
        if self._prune_task and not self._prune_task.done():
            self._prune_task.cancel()
        self._prune_task = None
        await self.transport_manager.disconnect()

    def _prune_stale_once(self, settings: dict[str, Any]) -> int:
        days = int(settings.get("node_retention_days", 30))
        if days > 0:
            deleted = self.db.prune_stale_nodes(days)
            if deleted:
                logger.info("Pruned %d stale discovered map node(s) older than %dd", deleted, days)
            return deleted
        return 0

    async def _prune_loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                self._prune_stale_once(self.db.get_settings())
            except Exception:
                logger.debug("Periodic stale node prune error", exc_info=True)

    def reconfigure_traffic(self, settings: dict[str, Any]) -> dict[str, Any]:
        self.traffic.configure(settings)
        return self.traffic.get_status()

    async def _publish_traffic_status(self) -> None:
        await self.events.publish("traffic_status", self.traffic.get_status())

    async def _on_transport_status(self, status: dict[str, Any]) -> None:
        await self.events.publish("radio_status", status)
        now_connected = bool(status.get("connected"))
        if now_connected and not self._was_connected:
            asyncio.create_task(self.sync_clients_to_radio())
        self._was_connected = now_connected

    async def sync_clients_to_radio(self) -> int:
        """Push any enabled 64-char Allowed Clients missing from the companion radio's contact list."""
        transport = self.transport_manager.transport
        if not transport.is_connected:
            return 0
        added = 0
        for c in self.db.list_clients():
            if not c.get("enabled"):
                continue
            pub = str(c.get("public_key") or "").strip().lower()
            if len(pub) != 64:
                continue
            try:
                res = await transport.ensure_contact(public_key=pub, name=str(c.get("name") or pub[:12]))
                if res.get("added"):
                    added += 1
            except Exception as exc:
                logger.warning("Failed syncing client %s to radio contacts: %s", c.get("name"), exc)
        return added

    async def handle_node_discovered(self, node: IncomingNodeDiscovery) -> dict[str, Any]:
        saved = self.db.upsert_node(
            public_key=node.public_key,
            name=node.name,
            node_type=node.node_type,
            lat=node.lat,
            lon=node.lon,
            is_radio_contact=node.is_radio_contact,
            out_path=node.out_path,
            out_path_len=node.out_path_len,
            out_path_hash_mode=node.out_path_hash_mode,
            last_snr=node.snr,
            last_rssi=node.rssi,
            last_advert_ts=node.last_advert_ts,
            source=node.source,
            increment_advert=node.source in ("advert", "rx_advert", "new_advert"),
        )
        await self.events.publish("node_update", saved)
        return saved

    async def handle_rf_packet(self, pkt: IncomingRfPacket) -> dict[str, Any]:
        now_mono = time.monotonic()
        self._rf_seq += 1
        self._rf_total += 1
        self._rf_timestamps.append(now_mono)
        route_upper = (pkt.route_type or "UNK").upper()
        if "FLOOD" in route_upper:
            self._rf_flood += 1
        elif "DIRECT" in route_upper:
            self._rf_direct += 1
        ptype = (pkt.payload_type or "UNK").upper()
        self._rf_by_type[ptype] += 1
        if pkt.snr is not None:
            self._rf_last_snr = pkt.snr
        if pkt.rssi is not None:
            self._rf_last_rssi = pkt.rssi

        # Split hop path hex into individual hop hashes (1, 2, or 3 bytes per hop)
        hop_chars = max(2, int(pkt.path_hash_size or 1) * 2)
        path_hex = (pkt.path or "").lower()
        hops = [
            path_hex[i : i + hop_chars]
            for i in range(0, len(path_hex) - (len(path_hex) % hop_chars), hop_chars)
        ] if path_hex else []

        entry = {
            "id": self._rf_seq,
            "timestamp": utc_now_iso(),
            "recv_time": pkt.recv_time,
            "route_type": route_upper,
            "payload_type": ptype,
            "snr": pkt.snr,
            "rssi": pkt.rssi,
            "path_len": pkt.path_len,
            "path_hash_size": pkt.path_hash_size,
            "path": path_hex,
            "hops": hops,
            "payload_length": pkt.payload_length,
            "origin_key": pkt.origin_key,
            "origin_prefix": pkt.origin_key[:12] if pkt.origin_key else None,
            "origin_name": pkt.origin_name,
            "origin_type": pkt.origin_type,
            "channel_name": pkt.channel_name,
        }
        self._rf_packets.appendleft(entry)
        await self.events.publish(
            "rf_packet",
            {"packet": entry, "stats": self.get_rf_traffic_stats()},
        )
        await self._match_outbound_echoes(pkt, entry)
        return entry

    def _resolve_hop_names(self, hops: list[str]) -> list[str]:
        if not hops:
            return []
        nodes = self.db.list_nodes()
        resolved: list[str] = []
        for h in hops:
            hl = h.lower()
            matches = [n for n in nodes if n["public_key"].startswith(hl)]
            best = next((m for m in matches if m["node_type"] in (2, 3)), matches[0] if matches else None)
            if best and best.get("name"):
                resolved.append(str(best["name"]))
            else:
                resolved.append(hl.upper())
        return resolved

    async def _match_outbound_echoes(self, pkt: IncomingRfPacket, entry: dict[str, Any]) -> None:
        route_upper = entry["route_type"]
        if "FLOOD" not in route_upper:
            return
        ptype = entry["payload_type"]
        if ptype not in ("GRP_TXT", "TEXT_MSG"):
            return

        now_mono = time.monotonic()
        # Prune expired trackers
        while self._outbound_echo_trackers and self._outbound_echo_trackers[0]["expires_mono"] < now_mono:
            self._outbound_echo_trackers.popleft()
        if not self._outbound_echo_trackers:
            return

        pkt_hash = pkt.pkt_hash
        msg_text = (pkt.message_text or "").strip()
        chan_lower = (pkt.channel_name or "").strip().lower()

        matched: dict[str, Any] | None = None
        for tr in reversed(self._outbound_echo_trackers):
            if now_mono > tr["expires_mono"]:
                continue
            if ptype == "GRP_TXT" and tr["kind"] == "channel":
                if pkt_hash is not None and pkt_hash in tr["pkt_hashes"]:
                    matched = tr
                    break
                if msg_text and msg_text in tr["expected_texts"]:
                    if not tr["channel_name"] or not chan_lower or chan_lower == tr["channel_name"]:
                        matched = tr
                        break
            elif ptype == "TEXT_MSG" and tr["kind"] == "dm":
                if pkt_hash is not None and pkt_hash in tr["pkt_hashes"]:
                    matched = tr
                    break
                if (
                    tr.get("dst_hash")
                    and tr.get("src_hash")
                    and pkt.dst_hash == tr["dst_hash"]
                    and pkt.src_hash == tr["src_hash"]
                    and (now_mono - tr["created_mono"]) <= 30.0
                ):
                    matched = tr
                    break

        if matched is None:
            return

        if pkt_hash is not None:
            matched["pkt_hashes"].add(pkt_hash)

        dedupe_key = (pkt_hash, entry["path"], pkt.recv_time)
        if dedupe_key in matched["seen_keys"]:
            return
        matched["seen_keys"].add(dedupe_key)

        hops = list(entry.get("hops") or [])
        repeat_entry = {
            "timestamp": entry["timestamp"],
            "hops": hops,
            "hop_names": self._resolve_hop_names(hops),
            "path_len": int(entry.get("path_len") or len(hops)),
            "snr": pkt.snr,
            "rssi": pkt.rssi,
            "route_type": route_upper,
            "pkt_hash": pkt_hash,
        }

        msg_id = matched.get("msg_id")
        if msg_id is None:
            matched["pending_repeats"].append(repeat_entry)
            return

        updated = self.db.record_message_repeat(int(msg_id), repeat_entry)
        if updated is not None:
            await self.events.publish("chat_message_update", updated)

    def get_rf_traffic_stats(self) -> dict[str, Any]:
        now_mono = time.monotonic()
        # Trim entries older than 15 minutes
        while self._rf_timestamps and (now_mono - self._rf_timestamps[0]) > 900.0:
            self._rf_timestamps.popleft()
        p1m = sum(1 for ts in self._rf_timestamps if (now_mono - ts) <= 60.0)
        p5m = sum(1 for ts in self._rf_timestamps if (now_mono - ts) <= 300.0)
        p15m = len(self._rf_timestamps)
        if p1m >= 12:
            activity_level = "high"
        elif p1m >= 3:
            activity_level = "moderate"
        elif p5m > 0:
            activity_level = "quiet"
        else:
            activity_level = "idle"
        return {
            "total_rx": self._rf_total,
            "packets_1m": p1m,
            "packets_5m": p5m,
            "packets_15m": p15m,
            "flood_rx": self._rf_flood,
            "direct_rx": self._rf_direct,
            "by_type": dict(self._rf_by_type),
            "last_snr": self._rf_last_snr,
            "last_rssi": self._rf_last_rssi,
            "activity_level": activity_level,
        }

    def get_map_state(self) -> dict[str, Any]:
        radio_status = self.transport_manager.get_status()
        si = radio_status.get("self_info") or {}
        self_lat = si.get("adv_lat")
        self_lon = si.get("adv_lon")
        has_self_loc = (
            self_lat is not None
            and self_lon is not None
            and not (abs(float(self_lat)) < 1e-6 and abs(float(self_lon)) < 1e-6)
        )
        self_node = (
            {
                "public_key": si.get("public_key", ""),
                "pubkey_prefix": si.get("pubkey_prefix", ""),
                "name": si.get("name") or "Local Companion",
                "node_type": int(si.get("adv_type") or 1),
                "node_type_name": "gateway",
                "lat": float(self_lat) if has_self_loc else None,
                "lon": float(self_lon) if has_self_loc else None,
                "has_location": has_self_loc,
                "connected": bool(radio_status.get("connected")),
                "radio_freq": si.get("radio_freq"),
                "radio_sf": si.get("radio_sf"),
                "tx_power": si.get("tx_power"),
            }
            if si
            else None
        )
        return {
            "self_node": self_node,
            "nodes": self.db.list_nodes(),
            "rf_traffic": self.get_rf_traffic_stats(),
            "recent_packets": list(self._rf_packets)[:60],
            "traffic_policy": self.traffic.get_status(),
        }

    async def sync_nodes_from_radio(self) -> dict[str, Any]:
        contacts = await self.transport_manager.transport.get_contacts(refresh=True)
        self.db.sync_radio_contacts(contacts)
        state = self.get_map_state()
        await self.events.publish("nodes_synced", {"count": len(state["nodes"])})
        return state

    async def handle_incoming_message(self, msg: IncomingMessage) -> dict[str, Any]:
        started = time.monotonic()
        settings = self.db.get_settings()
        prefix = str(settings.get("command_prefix", "!"))
        text = msg.text.strip()

        # Deduplicate duplicate LoRa flood/retry receptions
        if self.traffic.deduper.is_duplicate(("dm", msg.pubkey_prefix, msg.timestamp, text)):
            logger.debug("Dropped duplicate LoRa DM from %s (ts=%s)", msg.pubkey_prefix, msg.timestamp)
            return {"status": "duplicate_dropped", "reply_chunks": [], "duration_ms": 0}

        # Look up client by full key or 12-char prefix
        client = self.db.find_client_by_key(msg.sender_key) or self.db.find_client_by_key(msg.pubkey_prefix)
        sender_display = client["name"] if client else msg.sender_name
        client_id = client["id"] if client else None

        if client is not None:
            full_key = msg.sender_key if len(msg.sender_key) == 64 else None
            self.db.touch_client_seen(client["id"], snr=msg.snr, full_public_key=full_key)

        # Keep discovered_nodes fresh with latest SNR/last-seen for DM senders
        if msg.sender_key and len(msg.sender_key) >= 12:
            node = self.db.upsert_node(
                public_key=msg.sender_key,
                name=sender_display,
                node_type=1,
                last_snr=msg.snr,
                source="dm_rx",
            )
            await self.events.publish("node_update", node)

        # 1. Check command prefix
        if not text:
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client_id,
                command_name=None,
                args="",
                status="ignored",
                reply_chunks=[],
                duration_ms=0,
            )

        if prefix:
            if not text.startswith(prefix):
                return await self._record_and_return(
                    msg=msg,
                    sender_display=sender_display,
                    client_id=client_id,
                    command_name=None,
                    args="",
                    status="ignored",
                    reply_chunks=[],
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            body = text[len(prefix) :].strip()
        else:
            body = text

        if not body:
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client_id,
                command_name=None,
                args="",
                status="ignored",
                reply_chunks=[],
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        parts = body.split(None, 1)
        cmd_name = parts[0].lower()
        args_str = parts[1].strip() if len(parts) > 1 else ""

        # 2. Authenticate sender client (must exist and be enabled)
        if client is None:
            reply_chunks: list[str] = []
            if settings.get("unknown_sender_policy") == "reply":
                reply_text = str(settings.get("unknown_sender_reply") or "Access denied.")
                reply_chunks = await self._try_send_auto_reply(msg.sender_key, reply_text, settings)
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=None,
                command_name=cmd_name,
                args=args_str,
                status="denied_unknown",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        if not client["enabled"]:
            reply_chunks = []
            if settings.get("unknown_sender_policy") == "reply":
                reply_text = str(settings.get("unknown_sender_reply") or "Access denied.")
                reply_chunks = await self._try_send_auto_reply(client["public_key"], reply_text, settings)
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client["id"],
                command_name=cmd_name,
                args=args_str,
                status="denied_disabled",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 3. Handle built-in two-step confirmation (`!confirm <code>`)
        confirmed_command: dict[str, Any] | None = None
        if cmd_name == "confirm":
            code = args_str.strip().split()[0] if args_str.strip() else ""
            pending = self._pop_confirmation(client["id"], code)
            if pending is None:
                reply_chunks = await self._try_send_auto_reply(
                    client["public_key"],
                    "Invalid or expired confirmation code.",
                    settings,
                )
                return await self._record_and_return(
                    msg=msg,
                    sender_display=sender_display,
                    client_id=client["id"],
                    command_name="confirm",
                    args=args_str,
                    status="invalid_confirmation",
                    reply_chunks=reply_chunks,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            confirmed_command = self.db.get_command(pending["command_id"])
            args_str = pending["args"]
            if confirmed_command is None or not confirmed_command["enabled"]:
                reply_chunks = await self._try_send_auto_reply(
                    client["public_key"],
                    "Confirmed command is no longer available.",
                    settings,
                )
                return await self._record_and_return(
                    msg=msg,
                    sender_display=sender_display,
                    client_id=client["id"],
                    command_name="confirm",
                    args=args_str,
                    status="unknown_command",
                    reply_chunks=reply_chunks,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )

        # 3b. Resolve command
        command = confirmed_command or self.db.get_command_by_name(cmd_name)
        if command is None or not command["enabled"]:
            reply_chunks = []
            if settings.get("reply_on_unknown_command", True):
                reply_chunks = await self._try_send_auto_reply(
                    client["public_key"],
                    f"Unknown command '{cmd_name}'. Send {prefix}help for allowed commands.",
                    settings,
                )
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client["id"],
                command_name=cmd_name,
                args=args_str,
                status="unknown_command",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 4. Strictly role-based authorization check
        if not self.db.is_client_authorized(client["id"], command["id"]):
            reply_chunks = []
            if settings.get("reply_on_unauthorized", True):
                reply_text = str(settings.get("unauthorized_reply") or "Unauthorized for this command.")
                reply_chunks = await self._try_send_auto_reply(client["public_key"], reply_text, settings)
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client["id"],
                command_name=command["name"],
                args=args_str,
                status="denied_role",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 4b. Argument validation guardrails (allowed values / regex)
        arg_err = self._validate_command_args(command, args_str)
        if arg_err:
            reply_chunks = await self._try_send_auto_reply(client["public_key"], arg_err, settings)
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client["id"],
                command_name=command["name"],
                args=args_str,
                status="invalid_args",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 4c. Two-step confirmation challenge for sensitive commands
        if command.get("requires_confirmation") and confirmed_command is None:
            ttl = max(15, int(settings.get("confirmation_timeout_seconds", 60)))
            code = self._create_confirmation(client["id"], command["id"], args_str, ttl)
            prompt = f"Confirm {prefix}{command['name']}? Reply {prefix}confirm {code} within {ttl}s."
            reply_chunks = await self._try_send_auto_reply(client["public_key"], prompt, settings)
            return await self._record_and_return(
                msg=msg,
                sender_display=sender_display,
                client_id=client["id"],
                command_name=command["name"],
                args=args_str,
                status="pending_confirm",
                reply_chunks=reply_chunks,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 5. Per-client command cooldown
        cooldown = int(command.get("cooldown_seconds") or 0)
        if cooldown > 0:
            ckey = (client["id"], command["id"])
            now_mono = time.monotonic()
            last_run = self._cooldowns.get(ckey)
            if last_run is not None and (now_mono - last_run) < cooldown:
                wait_left = int(cooldown - (now_mono - last_run)) + 1
                reply_chunks = await self._try_send_auto_reply(
                    client["public_key"],
                    f"Cooldown active for '{command['name']}': wait {wait_left}s.",
                    settings,
                )
                return await self._record_and_return(
                    msg=msg,
                    sender_display=sender_display,
                    client_id=client["id"],
                    command_name=command["name"],
                    args=args_str,
                    status="cooldown",
                    reply_chunks=reply_chunks,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            self._cooldowns[ckey] = now_mono

        # 6. Execute command action
        try:
            argv = shlex.split(args_str) if args_str else []
        except ValueError:
            argv = args_str.split()

        ctx = PluginContext(
            command_name=command["name"],
            args=args_str,
            argv=argv,
            raw_text=text,
            client=client,
            sender_key=client["public_key"],
            sender_name=client["name"],
            snr=msg.snr,
            path_len=msg.path_len,
            authorized_commands=self.db.get_authorized_commands_for_client(client["id"]),
            gateway_status=self.transport_manager.get_status(),
            ha=self.ha_client,
        )

        status = "ok"
        try:
            output = await self.executor.execute(command, ctx, command_prefix=prefix)
        except Exception as exc:
            logger.exception("Command '%s' failed for client '%s'", command["name"], client["name"])
            status = "error"
            output = f"Command error: {exc}"

        reply_chunks = []
        if command.get("reply_enabled", True) and output:
            try:
                reply_chunks = await self._send_reply(client["public_key"], output, settings)
            except TrafficPolicyError as exc:
                logger.warning("Reply blocked by traffic policy for '%s': %s", command["name"], exc)
                status = "traffic_policy"
                output = f"[Blocked by traffic policy] {exc}"
                await self._publish_traffic_status()
            except Exception as exc:
                logger.exception("Failed sending reply for command '%s'", command["name"])
                status = "error"
                output = f"{output} [TX failed: {exc}]"

        return await self._record_and_return(
            msg=msg,
            sender_display=sender_display,
            client_id=client["id"],
            command_name=command["name"],
            args=args_str,
            status=status,
            reply_chunks=reply_chunks,
            reply_override=output if not reply_chunks else None,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    async def test_command(
        self,
        command_id: int,
        args: str = "",
        client_id: int | None = None,
    ) -> dict[str, Any]:
        """Dry-run a command directly from the Web UI without transmitting over LoRa."""
        command = self.db.get_command(command_id)
        if command is None:
            raise KeyError("Command not found")

        settings = self.db.get_settings()
        prefix = str(settings.get("command_prefix", "!"))

        client = self.db.get_client(client_id) if client_id is not None else None
        if client is None:
            client = {
                "id": 0,
                "name": "WebUI-Test",
                "public_key": "0" * 64,
                "pubkey_prefix": "0" * 12,
                "roles": command.get("roles", []),
            }
            authorized_cmds = self.db.list_commands()
        else:
            authorized_cmds = self.db.get_authorized_commands_for_client(client["id"])

        try:
            argv = shlex.split(args) if args else []
        except ValueError:
            argv = args.split()

        ctx = PluginContext(
            command_name=command["name"],
            args=args,
            argv=argv,
            raw_text=f"{prefix}{command['name']} {args}".strip(),
            client=client,
            sender_key=client["public_key"],
            sender_name=client["name"],
            snr=9.5,
            path_len=0,
            authorized_commands=authorized_cmds,
            gateway_status=self.transport_manager.get_status(),
            ha=self.ha_client,
        )

        started = time.monotonic()
        try:
            output = await self.executor.execute(command, ctx, command_prefix=prefix)
            ok = True
            error = None
        except Exception as exc:
            output = ""
            ok = False
            error = f"{type(exc).__name__}: {exc}"

        duration_ms = int((time.monotonic() - started) * 1000)
        chunks = chunk_message(
            output,
            max_bytes=int(settings.get("max_reply_bytes", 140)),
            max_chunks=int(settings.get("max_reply_chunks", 5)),
        )
        return {
            "ok": ok,
            "error": error,
            "output": output,
            "chunks": chunks,
            "duration_ms": duration_ms,
        }

    def _gateway_display_name(self) -> str:
        st = self.transport_manager.get_status()
        info = st.get("self_info") or {}
        return str(info.get("name") or "Gateway")

    async def handle_incoming_channel_message(self, msg: IncomingChannelMessage) -> dict[str, Any]:
        """Record incoming public/channel message for the chat UI. NEVER executes commands."""
        if self.traffic.deduper.is_duplicate(("chan", msg.channel_idx, msg.timestamp, msg.raw_text)):
            logger.debug("Dropped duplicate channel message on ch %d", msg.channel_idx)
            return {"status": "duplicate_dropped"}

        chat_msg = self.db.add_message(
            kind="channel",
            direction="inbound",
            channel_idx=msg.channel_idx,
            channel_name=msg.channel_name,
            sender_name=msg.sender_name,
            text=msg.text,
            snr=msg.snr,
            path_len=msg.path_len,
            is_command=False,
        )
        await self.events.publish("chat_message", chat_msg)

        log = self.db.add_audit_log(
            direction="inbound",
            status="channel_rx",
            sender_key=f"ch:{msg.channel_idx}",
            sender_name=f"{msg.sender_name} ({msg.channel_name})",
            raw_text=msg.text,
            snr=msg.snr,
            path_len=msg.path_len,
            meta={"channel_idx": msg.channel_idx, "channel_name": msg.channel_name},
        )
        await self.events.publish("audit_log", log)
        return {"status": "channel_rx", "message": chat_msg, "log": log}

    async def send_channel_message(
        self,
        channel_idx: int,
        text: str,
        reply_to_msg_id: int | None = None,
    ) -> dict[str, Any]:
        settings = self.db.get_settings()
        chunks = chunk_message(
            text,
            max_bytes=int(settings.get("max_reply_bytes", 140)),
            max_chunks=int(settings.get("max_reply_chunks", 3)),
        )
        if not chunks:
            raise ValueError("Message text cannot be empty")

        try:
            self.traffic.consume("messages", cost=len(chunks))
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection("messages", f"ch:{channel_idx}", f"Channel {channel_idx}", text, exc)
            raise
        finally:
            await self._publish_traffic_status()

        channels = await self.transport_manager.transport.get_channels()
        ch_name = next((c["name"] for c in channels if c["channel_idx"] == channel_idx), "Public" if channel_idx == 0 else f"Channel {channel_idx}")
        self_name = self._gateway_display_name()

        now_mono = time.monotonic()
        expected_texts = {f"{self_name}: {c}".strip() for c in chunks} | {c.strip() for c in chunks}
        tracker: dict[str, Any] = {
            "kind": "channel",
            "msg_id": None,
            "created_mono": now_mono,
            "expires_mono": now_mono + 180.0,
            "channel_name": ch_name.strip().lower(),
            "expected_texts": expected_texts,
            "pkt_hashes": set(),
            "seen_keys": set(),
            "pending_repeats": [],
        }
        self._outbound_echo_trackers.append(tracker)

        delay_ms = int(settings.get("chunk_delay_ms", 1500))
        try:
            for idx, chunk in enumerate(chunks):
                await self.traffic.pace_tx()
                await self.transport_manager.transport.send_channel_message(channel_idx, chunk)
                if idx < len(chunks) - 1 and delay_ms > 0:
                    await asyncio.sleep(delay_ms / 1000.0)
        except Exception:
            try:
                self._outbound_echo_trackers.remove(tracker)
            except ValueError:
                pass
            raise

        chat_msg = self.db.add_message(
            kind="channel",
            direction="outbound",
            channel_idx=channel_idx,
            channel_name=ch_name,
            sender_name=self_name,
            text="\n".join(chunks),
            reply_to_msg_id=reply_to_msg_id,
            repeats=tracker["pending_repeats"],
        )
        tracker["msg_id"] = chat_msg["id"]
        tracker["pending_repeats"] = []
        await self.events.publish("chat_message", chat_msg)

        log = self.db.add_audit_log(
            direction="outbound",
            status="sent",
            sender_key=f"ch:{channel_idx}",
            sender_name=ch_name,
            raw_text=text,
            reply_text="\n".join(chunks),
            meta={"channel_idx": channel_idx, "chunks": chunks, "manual": True, "lane": "messages"},
        )
        await self.events.publish("audit_log", log)
        return {"ok": True, "chunks": chunks, "message": chat_msg, "log": log}

    async def send_advert(self, flood: bool = True) -> dict[str, Any]:
        lane = "flood" if flood else "direct"
        try:
            self.traffic.consume(lane, cost=1)
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection(lane, "advert", "Gateway Advert", f"advert(flood={flood})", exc)
            raise
        finally:
            await self._publish_traffic_status()

        await self.traffic.pace_tx()
        res = await self.transport_manager.transport.send_advert(flood=flood)
        log = self.db.add_audit_log(
            direction="outbound",
            status="sent",
            sender_key="advert",
            sender_name=self._gateway_display_name(),
            raw_text=f"Send advert (flood={flood})",
            meta={"lane": lane, "flood": flood},
        )
        await self.events.publish("audit_log", log)
        return res

    async def send_manual_dm(
        self,
        destination: str,
        text: str,
        reply_to_msg_id: int | None = None,
    ) -> dict[str, Any]:
        settings = self.db.get_settings()
        client = self.db.find_client_by_key(destination)
        dest_name = client["name"] if client else f"Node-{destination[:6]}"
        self_info = (self.transport_manager.get_status().get("self_info") or {})
        self_pub = str(self_info.get("public_key") or "").strip().lower()
        dest_key = (client["public_key"] if client else destination).strip().lower()
        now_mono = time.monotonic()
        tracker: dict[str, Any] = {
            "kind": "dm",
            "msg_id": None,
            "created_mono": now_mono,
            "expires_mono": now_mono + 90.0,
            "dst_hash": dest_key[:2] if len(dest_key) >= 2 else "",
            "src_hash": self_pub[:2] if len(self_pub) >= 2 else "",
            "pkt_hashes": set(),
            "seen_keys": set(),
            "pending_repeats": [],
        }
        self._outbound_echo_trackers.append(tracker)
        try:
            chunks, acked = await self._send_reply_detailed(destination, text, settings)
        except TrafficPolicyError as exc:
            try:
                self._outbound_echo_trackers.remove(tracker)
            except ValueError:
                pass
            await self._log_traffic_rejection("direct", destination, dest_name, text, exc)
            raise
        except Exception:
            try:
                self._outbound_echo_trackers.remove(tracker)
            except ValueError:
                pass
            raise

        chat_msg = self.db.add_message(
            kind="dm",
            direction="outbound",
            peer_key=client["public_key"] if client else destination,
            sender_name=self._gateway_display_name(),
            text="\n".join(chunks),
            reply_to_msg_id=reply_to_msg_id,
            repeats=tracker["pending_repeats"],
            acked=acked,
        )
        tracker["msg_id"] = chat_msg["id"]
        tracker["pending_repeats"] = []
        await self.events.publish("chat_message", chat_msg)

        log = self.db.add_audit_log(
            direction="outbound",
            status="sent",
            sender_key=destination,
            sender_name=dest_name,
            client_id=client["id"] if client else None,
            raw_text=text,
            reply_text="\n".join(chunks),
            meta={"chunks": chunks, "manual": True, "lane": "direct"},
        )
        await self.events.publish("audit_log", log)
        return {"ok": True, "chunks": chunks, "message": chat_msg, "log": log}

    # ------------------------------------------------------------------
    # Two-Step Confirmation & Argument Validation Helpers
    # ------------------------------------------------------------------
    def _create_confirmation(self, client_id: int, command_id: int, args: str, ttl_seconds: int) -> str:
        now = time.monotonic()
        # Purge expired entries
        expired = [k for k, v in self._pending_confirmations.items() if v["expires_at"] <= now]
        for k in expired:
            self._pending_confirmations.pop(k, None)
        code = f"{secrets.randbelow(9000) + 1000}"
        self._pending_confirmations[(client_id, code)] = {
            "command_id": command_id,
            "args": args,
            "expires_at": now + ttl_seconds,
        }
        return code

    def _pop_confirmation(self, client_id: int, code: str) -> dict[str, Any] | None:
        if not code:
            return None
        now = time.monotonic()
        entry = self._pending_confirmations.pop((client_id, code), None)
        if entry is None or entry["expires_at"] <= now:
            return None
        return entry

    @staticmethod
    def _validate_command_args(command: dict[str, Any], args_str: str) -> str | None:
        allowed_raw = str(command.get("arg_allowed_values") or "").strip()
        regex_raw = str(command.get("arg_validation_regex") or "").strip()

        if allowed_raw:
            allowed = [a.strip() for a in allowed_raw.split(",") if a.strip()]
            if allowed:
                first_arg = args_str.split()[0] if args_str.strip() else ""
                if first_arg not in allowed:
                    return f"Invalid arg for '{command['name']}'. Allowed: {', '.join(allowed)}"

        if regex_raw:
            try:
                if not re.fullmatch(regex_raw, args_str.strip()):
                    return f"Invalid arg format for '{command['name']}'."
            except re.error:
                return f"Command '{command['name']}' has invalid validation regex."

        return None

    # ------------------------------------------------------------------
    # Outbound Role / Client / Channel Alert Webhook Dispatcher
    # ------------------------------------------------------------------
    async def send_alert(
        self,
        *,
        message: str,
        role: str | None = None,
        role_id: int | None = None,
        client_id: int | None = None,
        destination: str | None = None,
        channel_idx: int | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        body = f"[{title.strip()}] {message.strip()}" if title and title.strip() else message.strip()

        if channel_idx is not None:
            res = await self.send_channel_message(channel_idx, body)
            return {
                "ok": True,
                "target_type": "channel",
                "channel_idx": channel_idx,
                "delivered": 1,
                "failed": 0,
                "results": [{"target": f"ch:{channel_idx}", "ok": True, "chunks": res["chunks"]}],
            }

        targets: list[tuple[str, str]] = []
        if role_id is not None or role:
            clients = self.db.get_enabled_clients_for_role(role_id if role_id is not None else role)  # type: ignore[arg-type]
            if not clients:
                raise ValueError("No enabled clients found in the specified role")
            targets = [(c["public_key"], c["name"]) for c in clients]
        elif client_id is not None:
            cl = self.db.get_client(client_id)
            if not cl or not cl["enabled"]:
                raise ValueError("Client not found or disabled")
            targets = [(cl["public_key"], cl["name"])]
        elif destination:
            targets = [(destination, destination[:12])]
        else:
            raise ValueError("Specify one target: role, role_id, client_id, destination, or channel_idx")

        results: list[dict[str, Any]] = []
        delivered = 0
        failed = 0
        first_tp_err: TrafficPolicyError | None = None
        for dest_key, dest_name in targets:
            try:
                r = await self.send_manual_dm(dest_key, body)
                delivered += 1
                results.append({"target": dest_name, "key": dest_key[:12], "ok": True, "chunks": r["chunks"]})
            except TrafficPolicyError as exc:
                failed += 1
                if first_tp_err is None:
                    first_tp_err = exc
                results.append(
                    {
                        "target": dest_name,
                        "key": dest_key[:12],
                        "ok": False,
                        "error": str(exc),
                        "retry_after_seconds": exc.retry_after_seconds,
                    }
                )
            except Exception as exc:
                failed += 1
                results.append({"target": dest_name, "key": dest_key[:12], "ok": False, "error": str(exc)})

        if delivered == 0 and first_tp_err is not None:
            raise first_tp_err

        return {
            "ok": failed == 0,
            "target_type": "dm",
            "delivered": delivered,
            "failed": failed,
            "results": results,
        }

    # ------------------------------------------------------------------
    # Governed Radio Diagnostics (Path Discovery, Status, Telemetry, Trace)
    # ------------------------------------------------------------------
    async def discover_contact_path(self, key: str) -> dict[str, Any]:
        try:
            self.traffic.consume("flood", cost=1)
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection("flood", key, key[:12], "discover_path", exc)
            raise
        finally:
            await self._publish_traffic_status()
        await self.traffic.pace_tx()
        return await self.transport_manager.transport.discover_contact_path(key)

    async def request_contact_status(self, key: str) -> dict[str, Any]:
        try:
            self.traffic.consume("direct", cost=1)
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection("direct", key, key[:12], "status_req", exc)
            raise
        finally:
            await self._publish_traffic_status()
        await self.traffic.pace_tx()
        return await self.transport_manager.transport.request_contact_status(key)

    async def request_contact_telemetry(self, key: str) -> dict[str, Any]:
        try:
            self.traffic.consume("direct", cost=1)
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection("direct", key, key[:12], "telemetry_req", exc)
            raise
        finally:
            await self._publish_traffic_status()
        await self.traffic.pace_tx()
        return await self.transport_manager.transport.request_contact_telemetry(key)

    async def trace_path(self, path_hex: str = "") -> dict[str, Any]:
        clean_path = ",".join(seg.strip().lower() for seg in path_hex.split(",") if seg.strip())
        try:
            self.traffic.consume("direct", cost=1)
        except TrafficPolicyError as exc:
            await self._log_traffic_rejection("direct", clean_path or "trace", "Path Trace", f"trace({clean_path})", exc)
            raise
        finally:
            await self._publish_traffic_status()
        await self.traffic.pace_tx()
        res = await self.transport_manager.transport.trace_path(clean_path)

        # Resolve returned hop hashes to discovered node names & coordinates
        nodes = self.db.list_nodes()
        self_info = (self.transport_manager.get_status().get("self_info") or {})
        self_name = str(self_info.get("name") or "Local Gateway")
        self_lat = self_info.get("adv_lat")
        self_lon = self_info.get("adv_lon")
        raw_path = (res.get("trace") or {}).get("path") or []
        hops: list[dict[str, Any]] = []
        for entry in raw_path:
            h = str(entry.get("hash") or "").lower()
            snr = entry.get("snr")
            if not h:
                hops.append(
                    {
                        "hash": None,
                        "name": self_name,
                        "snr": snr,
                        "is_self": True,
                        "lat": self_lat,
                        "lon": self_lon,
                    }
                )
            else:
                matches = [n for n in nodes if n["public_key"].startswith(h)]
                # Prefer repeaters / room servers when 1-byte hashes collide
                best = next((m for m in matches if m["node_type"] in (2, 3)), matches[0] if matches else None)
                hops.append(
                    {
                        "hash": h,
                        "name": best["name"] if best else f"Repeater {h.upper()}",
                        "snr": snr,
                        "is_self": False,
                        "lat": best["lat"] if best and best.get("has_location") else None,
                        "lon": best["lon"] if best and best.get("has_location") else None,
                    }
                )

        res["path_sent"] = clean_path
        res["hops"] = hops
        return res

    async def _try_send_auto_reply(
        self,
        destination_key: str,
        text: str,
        settings: dict[str, Any],
    ) -> list[str]:
        try:
            return await self._send_reply(destination_key, text, settings)
        except TrafficPolicyError as exc:
            logger.warning("Suppressed automated reply due to traffic policy: %s", exc)
            await self._publish_traffic_status()
            return []

    async def _log_traffic_rejection(
        self,
        lane: str,
        target_key: str,
        target_name: str,
        text: str,
        exc: TrafficPolicyError,
    ) -> None:
        log = self.db.add_audit_log(
            direction="outbound",
            status="traffic_policy",
            sender_key=target_key,
            sender_name=target_name,
            raw_text=text,
            reply_text=str(exc),
            meta={"lane": lane, "retry_after_seconds": exc.retry_after_seconds, "reason": "traffic_policy"},
        )
        await self.events.publish("audit_log", log)

    async def _send_reply_detailed(
        self,
        destination_key: str,
        text: str,
        settings: dict[str, Any],
    ) -> tuple[list[str], bool | None]:
        chunks = chunk_message(
            text,
            max_bytes=int(settings.get("max_reply_bytes", 140)),
            max_chunks=int(settings.get("max_reply_chunks", 3)),
        )
        if not chunks:
            return [], None

        # Governed direct lane: fail fast without queuing if budget is insufficient
        self.traffic.consume("direct", cost=len(chunks))
        await self._publish_traffic_status()

        use_retry = bool(settings.get("use_retry_delivery", True))
        max_attempts = int(settings.get("traffic_max_retry_attempts", 2))
        max_flood_attempts = int(settings.get("traffic_max_flood_retries", 1))
        delay_ms = int(settings.get("chunk_delay_ms", 1500))

        all_acked: bool | None = True
        for idx, chunk in enumerate(chunks):
            await self.traffic.pace_tx()
            res = await self.transport_manager.transport.send_message(
                destination_key,
                chunk,
                use_retry=use_retry,
                max_attempts=max_attempts,
                max_flood_attempts=max_flood_attempts,
            )
            if isinstance(res, dict) and "acked" in res:
                if not res["acked"]:
                    all_acked = False
            else:
                all_acked = None
            if idx < len(chunks) - 1 and delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
        return chunks, all_acked

    async def _send_reply(
        self,
        destination_key: str,
        text: str,
        settings: dict[str, Any],
    ) -> list[str]:
        chunks, _ = await self._send_reply_detailed(destination_key, text, settings)
        return chunks

    async def _record_and_return(
        self,
        *,
        msg: IncomingMessage,
        sender_display: str,
        client_id: int | None,
        command_name: str | None,
        args: str,
        status: str,
        reply_chunks: list[str],
        duration_ms: int,
        reply_override: str | None = None,
    ) -> dict[str, Any]:
        reply_text = "\n".join(reply_chunks) if reply_chunks else reply_override
        # Record inbound DM and any outbound reply in chat history so the Messages window shows all traffic
        inbound_chat = self.db.add_message(
            kind="dm",
            direction="inbound",
            peer_key=msg.sender_key,
            sender_name=sender_display,
            text=msg.text,
            snr=msg.snr,
            path_len=msg.path_len,
            is_command=command_name is not None,
            command_status=status if command_name is not None else None,
        )
        await self.events.publish("chat_message", inbound_chat)

        if reply_chunks:
            outbound_chat = self.db.add_message(
                kind="dm",
                direction="outbound",
                peer_key=msg.sender_key,
                sender_name=self._gateway_display_name(),
                text="\n".join(reply_chunks),
                is_command=command_name is not None,
                command_status=status,
                reply_to_msg_id=inbound_chat["id"],
            )
            await self.events.publish("chat_message", outbound_chat)

        log = self.db.add_audit_log(
            direction="inbound",
            status=status,
            sender_key=msg.sender_key,
            sender_name=sender_display,
            client_id=client_id,
            raw_text=msg.text,
            command_name=command_name,
            args=args,
            reply_text=reply_text,
            duration_ms=duration_ms,
            snr=msg.snr,
            path_len=msg.path_len,
            meta={
                "chunks": reply_chunks,
                "pubkey_prefix": msg.pubkey_prefix,
            },
        )
        await self.events.publish("audit_log", log)
        return {
            "status": status,
            "command": command_name,
            "args": args,
            "reply_chunks": reply_chunks,
            "reply_text": reply_text,
            "duration_ms": duration_ms,
            "log": log,
        }
