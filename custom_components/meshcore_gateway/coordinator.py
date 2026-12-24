"""DataUpdateCoordinator with real-time SSE updates for MeshCore Gateway."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MeshCoreGatewayApi, MeshCoreGatewayApiError
from .const import (
    CONF_FIRE_RF_EVENTS,
    CONF_TRACKED_NODES,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    EVENT_COMMAND,
    EVENT_MESSAGE,
    EVENT_RF_PACKET,
    REPAIR_RADIO_DISCONNECTED,
)

_LOGGER = logging.getLogger(__name__)


class MeshCoreGatewayCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates REST snapshots and live SSE events from the MeshCore Gateway add-on."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: MeshCoreGatewayApi,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL_SECONDS),
        )
        self.entry = entry
        self.api = api
        self._sse_task: asyncio.Task[None] | None = None
        self._closing = False
        self._node_polled_status: dict[str, dict[str, Any]] = {}
        self._node_polled_telemetry: dict[str, dict[str, Any]] = {}

    @property
    def companion_identifier(self) -> str:
        self_info = (self.data or {}).get("status", {}).get("radio", {}).get("self_info") or {}
        prefix = str(self_info.get("pubkey_prefix") or "").strip().lower()
        return prefix or self.entry.entry_id

    @property
    def companion_device_info(self) -> DeviceInfo:
        radio = (self.data or {}).get("status", {}).get("radio") or {}
        self_info = radio.get("self_info") or {}
        name = str(self_info.get("name") or "MeshCore Companion")
        sw = str(self_info.get("firmware") or "") or None
        mode = str(radio.get("mode") or "radio").upper()
        return DeviceInfo(
            identifiers={(DOMAIN, f"companion_{self.companion_identifier}")},
            name=name,
            manufacturer="MeshCore",
            model=f"Companion Radio ({mode})",
            sw_version=sw,
            configuration_url=self.api.base_url,
        )

    def node_device_info(self, node: dict[str, Any]) -> DeviceInfo:
        prefix = str(node.get("pubkey_prefix") or str(node.get("public_key") or "")[:12]).lower()
        name = str(node.get("name") or prefix)
        ntype = str(node.get("node_type_name") or "node").replace("_", " ").title()
        return DeviceInfo(
            identifiers={(DOMAIN, f"node_{prefix}")},
            name=name,
            manufacturer="MeshCore",
            model=f"MeshCore {ntype}",
            via_device=(DOMAIN, f"companion_{self.companion_identifier}"),
        )

    def tracked_node_prefixes(self) -> list[str]:
        """Return deduplicated list of node prefixes to materialize as HA entities."""
        chosen = [
            str(p).strip().lower()[:12]
            for p in (self.entry.options.get(CONF_TRACKED_NODES) or [])
            if str(p).strip()
        ]
        # Always include enabled Allowed Clients so their status/SNR are available automatically
        for client in (self.data or {}).get("clients") or []:
            if client.get("enabled"):
                pref = str(client.get("pubkey_prefix") or str(client.get("public_key") or "")[:12]).lower()
                if pref and pref not in chosen:
                    chosen.append(pref)
        return chosen

    def get_node_by_prefix(self, prefix: str) -> dict[str, Any] | None:
        nodes = (self.data or {}).get("nodes_by_prefix") or {}
        return nodes.get(prefix.lower()[:12])

    def record_polled_status(self, prefix: str, status_data: dict[str, Any]) -> None:
        self._node_polled_status[prefix.lower()[:12]] = status_data
        if self.data is not None:
            updated = dict(self.data)
            updated["polled_status"] = dict(self._node_polled_status)
            self.async_set_updated_data(updated)

    def record_polled_telemetry(self, prefix: str, telemetry_data: dict[str, Any]) -> None:
        self._node_polled_telemetry[prefix.lower()[:12]] = telemetry_data
        if self.data is not None:
            updated = dict(self.data)
            updated["polled_telemetry"] = dict(self._node_polled_telemetry)
            self.async_set_updated_data(updated)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            status, map_state, roles, clients = await asyncio.gather(
                self.api.get_status(),
                self.api.get_map_nodes(),
                self.api.get_roles(),
                self.api.get_clients(),
            )
        except MeshCoreGatewayApiError as exc:
            raise UpdateFailed(f"Error communicating with MeshCore Gateway: {exc}") from exc

        nodes_list = list(map_state.get("nodes") or [])
        nodes_by_prefix = {
            str(n.get("pubkey_prefix") or str(n.get("public_key") or "")[:12]).lower(): n
            for n in nodes_list
            if n.get("pubkey_prefix") or n.get("public_key")
        }

        self._sync_radio_repair(bool((status.get("radio") or {}).get("connected")))

        return {
            "status": status,
            "map_state": map_state,
            "nodes_by_prefix": nodes_by_prefix,
            "roles": roles,
            "clients": clients,
            "polled_status": dict(self._node_polled_status),
            "polled_telemetry": dict(self._node_polled_telemetry),
        }

    def _sync_radio_repair(self, connected: bool) -> None:
        issue_id = f"{REPAIR_RADIO_DISCONNECTED}_{self.entry.entry_id}"
        if connected:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        else:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=REPAIR_RADIO_DISCONNECTED,
                translation_placeholders={"url": self.api.base_url},
            )

    def start_sse(self) -> None:
        if self._sse_task is None or self._sse_task.done():
            self._closing = False
            self._sse_task = self.hass.async_create_background_task(
                self._sse_loop(),
                name=f"{DOMAIN}_sse_{self.entry.entry_id}",
            )

    async def stop_sse(self) -> None:
        self._closing = True
        if self._sse_task and not self._sse_task.done():
            self._sse_task.cancel()
            try:
                await self._sse_task
            except asyncio.CancelledError:
                pass
        self._sse_task = None

    async def _sse_loop(self) -> None:
        backoff = 2.0
        while not self._closing:
            try:
                async for event_name, payload in self.api.iter_events():
                    if self._closing:
                        break
                    backoff = 2.0
                    self._handle_sse_event(event_name, payload)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                _LOGGER.debug("MeshCore Gateway SSE disconnected (%s); retrying in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 1.6)
                if not self._closing:
                    try:
                        await self.async_request_refresh()
                    except Exception:
                        pass

    def _handle_sse_event(self, event_name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return

        if event_name == "ping":
            if "radio_connected" in payload:
                self._sync_radio_repair(bool(payload["radio_connected"]))
            return

        if event_name == "message":
            self.hass.bus.async_fire(EVENT_MESSAGE, payload)
            return

        if event_name == "log":
            if payload.get("command_name") or str(payload.get("status") or "").startswith("denied"):
                self.hass.bus.async_fire(EVENT_COMMAND, payload)
            return

        if event_name == "rf_packet":
            if self.entry.options.get(CONF_FIRE_RF_EVENTS, False):
                self.hass.bus.async_fire(EVENT_RF_PACKET, payload)
            if self.data is not None:
                updated = dict(self.data)
                map_state = dict(updated.get("map_state") or {})
                if isinstance(payload.get("rf_traffic"), dict):
                    map_state["rf_traffic"] = payload["rf_traffic"]
                updated["map_state"] = map_state
                self.async_set_updated_data(updated)
            return

        if self.data is None:
            return

        updated = dict(self.data)
        if event_name == "init":
            status = dict(updated.get("status") or {})
            if "radio" in payload:
                status["radio"] = payload["radio"]
                self._sync_radio_repair(bool((payload["radio"] or {}).get("connected")))
            if "traffic" in payload:
                status["traffic"] = payload["traffic"]
            if "counts" in payload:
                status["counts"] = payload["counts"]
            updated["status"] = status
            self.async_set_updated_data(updated)
        elif event_name == "radio_status":
            status = dict(updated.get("status") or {})
            status["radio"] = payload
            updated["status"] = status
            self._sync_radio_repair(bool(payload.get("connected")))
            self.async_set_updated_data(updated)
        elif event_name == "traffic_status":
            status = dict(updated.get("status") or {})
            status["traffic"] = payload
            updated["status"] = status
            self.async_set_updated_data(updated)
        elif event_name == "node_update":
            pref = str(payload.get("pubkey_prefix") or str(payload.get("public_key") or "")[:12]).lower()
            if pref:
                nodes = dict(updated.get("nodes_by_prefix") or {})
                nodes[pref] = payload
                updated["nodes_by_prefix"] = nodes
                self.async_set_updated_data(updated)
