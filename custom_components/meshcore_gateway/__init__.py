"""Home Assistant integration for the MeshCore Gateway add-on."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MeshCoreGatewayApi, MeshCoreGatewayApiError
from .const import (
    CONF_ALERT_TOKEN,
    CONF_URL,
    DOMAIN,
    PLATFORMS,
    SERVICE_REQUEST_STATUS,
    SERVICE_REQUEST_TELEMETRY,
    SERVICE_SEND_ADVERT,
    SERVICE_SEND_ALERT,
    SERVICE_SEND_CHANNEL_MESSAGE,
    SERVICE_SEND_MESSAGE,
    SERVICE_TRACE_PATH,
)
from .coordinator import MeshCoreGatewayCoordinator

SCHEMA_SEND_MESSAGE = vol.Schema(
    {
        vol.Required("destination"): cv.string,
        vol.Required("message"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

SCHEMA_SEND_CHANNEL = vol.Schema(
    {
        vol.Optional("channel_idx", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=31)),
        vol.Required("message"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

SCHEMA_SEND_ALERT = vol.Schema(
    {
        vol.Required("message"): cv.string,
        vol.Optional("title"): cv.string,
        vol.Optional("role"): cv.string,
        vol.Optional("destination"): cv.string,
        vol.Optional("channel_idx"): vol.All(vol.Coerce(int), vol.Range(min=0, max=31)),
        vol.Optional("entry_id"): cv.string,
    }
)

SCHEMA_SEND_ADVERT = vol.Schema(
    {
        vol.Optional("flood", default=False): cv.boolean,
        vol.Optional("entry_id"): cv.string,
    }
)

SCHEMA_TRACE_PATH = vol.Schema(
    {
        vol.Optional("path", default=""): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

SCHEMA_NODE_KEY = vol.Schema(
    {
        vol.Required("key"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)


def _get_coordinator(hass: HomeAssistant, entry_id: str | None = None) -> MeshCoreGatewayCoordinator:
    entries: dict[str, MeshCoreGatewayCoordinator] = hass.data.get(DOMAIN) or {}
    if not entries:
        raise HomeAssistantError("No MeshCore Gateway instance is configured")
    if entry_id:
        coord = entries.get(entry_id)
        if coord is None:
            raise HomeAssistantError(f"MeshCore Gateway entry '{entry_id}' not found")
        return coord
    return next(iter(entries.values()))


def _resolve_destination(coord: MeshCoreGatewayCoordinator, raw: str) -> str:
    """Allow passing a contact/client name OR hex pubkey/prefix."""
    needle = raw.strip()
    low = needle.lower()
    if len(low) >= 12 and all(c in "0123456789abcdef" for c in low):
        return low
    for client in (coord.data or {}).get("clients") or []:
        if str(client.get("name") or "").strip().lower() == low:
            return str(client["public_key"])
    for node in ((coord.data or {}).get("nodes_by_prefix") or {}).values():
        if str(node.get("name") or "").strip().lower() == low:
            return str(node["public_key"])
    return needle


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    api = MeshCoreGatewayApi(
        async_get_clientsession(hass),
        str(entry.data[CONF_URL]),
        str(entry.data.get(CONF_ALERT_TOKEN) or ""),
    )
    coordinator = MeshCoreGatewayCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    coordinator.start_sse()

    hass.data[DOMAIN][entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    _async_register_services(hass)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: MeshCoreGatewayCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.stop_sse()
        if not hass.data[DOMAIN]:
            for svc in (
                SERVICE_SEND_MESSAGE,
                SERVICE_SEND_CHANNEL_MESSAGE,
                SERVICE_SEND_ALERT,
                SERVICE_SEND_ADVERT,
                SERVICE_TRACE_PATH,
                SERVICE_REQUEST_STATUS,
                SERVICE_REQUEST_TELEMETRY,
            ):
                hass.services.async_remove(DOMAIN, svc)
    return unload_ok


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SEND_MESSAGE):
        return

    async def handle_send_message(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        dest = _resolve_destination(coord, call.data["destination"])
        try:
            return await coord.api.send_message(dest, call.data["message"])
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_send_channel(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        try:
            return await coord.api.send_channel_message(call.data["channel_idx"], call.data["message"])
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_send_alert(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        dest = call.data.get("destination")
        if dest:
            dest = _resolve_destination(coord, dest)
        try:
            return await coord.api.send_alert(
                call.data["message"],
                title=call.data.get("title"),
                role=call.data.get("role"),
                destination=dest,
                channel_idx=call.data.get("channel_idx"),
            )
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_send_advert(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        try:
            return await coord.api.send_advert(flood=bool(call.data.get("flood", False)))
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_trace_path(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        try:
            return await coord.api.trace_path(str(call.data.get("path") or ""))
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_request_status(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        key = _resolve_destination(coord, call.data["key"])
        try:
            res: dict[str, Any] = await coord.api.request_status(key)
            coord.record_polled_status(key[:12], res)
            return res
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def handle_request_telemetry(call: ServiceCall) -> ServiceResponse:
        coord = _get_coordinator(hass, call.data.get("entry_id"))
        key = _resolve_destination(coord, call.data["key"])
        try:
            res: dict[str, Any] = await coord.api.request_telemetry(key)
            coord.record_polled_telemetry(key[:12], res)
            return res
        except MeshCoreGatewayApiError as exc:
            raise HomeAssistantError(str(exc)) from exc

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_MESSAGE,
        handle_send_message,
        schema=SCHEMA_SEND_MESSAGE,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_CHANNEL_MESSAGE,
        handle_send_channel,
        schema=SCHEMA_SEND_CHANNEL,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_ALERT,
        handle_send_alert,
        schema=SCHEMA_SEND_ALERT,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_ADVERT,
        handle_send_advert,
        schema=SCHEMA_SEND_ADVERT,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_TRACE_PATH,
        handle_trace_path,
        schema=SCHEMA_TRACE_PATH,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REQUEST_STATUS,
        handle_request_status,
        schema=SCHEMA_NODE_KEY,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REQUEST_TELEMETRY,
        handle_request_telemetry,
        schema=SCHEMA_NODE_KEY,
        supports_response=SupportsResponse.OPTIONAL,
    )
