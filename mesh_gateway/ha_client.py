"""Lightweight async Home Assistant REST client for get-entity and simple command+ack."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

# Clean, zero-JSON preset actions mapped to (service_domain_override_or_None, service_name)
HA_ACTIONS: dict[str, dict[str, str]] = {
    "turn_on": {"label": "Turn On", "domain": "homeassistant", "service": "turn_on"},
    "turn_off": {"label": "Turn Off", "domain": "homeassistant", "service": "turn_off"},
    "toggle": {"label": "Toggle", "domain": "homeassistant", "service": "toggle"},
    "press": {"label": "Press (Button)", "domain": "", "service": "press"},
    "lock": {"label": "Lock", "domain": "lock", "service": "lock"},
    "unlock": {"label": "Unlock", "domain": "lock", "service": "unlock"},
    "open_cover": {"label": "Open Cover / Garage", "domain": "cover", "service": "open_cover"},
    "close_cover": {"label": "Close Cover / Garage", "domain": "cover", "service": "close_cover"},
    "stop_cover": {"label": "Stop Cover", "domain": "cover", "service": "stop_cover"},
    "trigger": {"label": "Trigger Automation", "domain": "automation", "service": "trigger"},
    "activate": {"label": "Activate Scene / Script", "domain": "homeassistant", "service": "turn_on"},
}


class HomeAssistantClient:
    """Async Home Assistant REST API wrapper backed by current gateway settings."""

    def __init__(self, settings_provider: Any) -> None:
        self._get_settings = settings_provider
        self._entities_cache: tuple[float, str, list[dict[str, Any]]] | None = None

    def _resolve_conn(
        self,
        url_override: str | None = None,
        token_override: str | None = None,
        verify_ssl_override: bool | None = None,
    ) -> tuple[str, str, bool, float]:
        s = self._get_settings()
        url = (url_override if url_override is not None else str(s.get("ha_url") or "")).strip().rstrip("/")
        token = (token_override if token_override is not None else str(s.get("ha_token") or "")).strip()
        verify_ssl = bool(verify_ssl_override if verify_ssl_override is not None else s.get("ha_verify_ssl", True))
        timeout = max(2.0, min(60.0, float(s.get("ha_timeout_seconds", 10))))

        sup_token = (os.environ.get("SUPERVISOR_TOKEN") or "").strip()
        if sup_token and not url and not token:
            url = (os.environ.get("HA_SUPERVISOR_URL") or "http://supervisor/core").strip().rstrip("/")
            token = sup_token
            verify_ssl = False

        if not url:
            raise ValueError("Home Assistant URL is not configured (set it in Settings -> Home Assistant)")
        if not token:
            raise ValueError("Home Assistant Long-Lived Access Token is not configured (set it in Settings -> Home Assistant)")
        return url, token, verify_ssl, timeout

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    async def test_connection(
        self,
        url: str | None = None,
        token: str | None = None,
        verify_ssl: bool | None = None,
    ) -> dict[str, Any]:
        base_url, tok, verify, timeout = self._resolve_conn(url, token, verify_ssl)
        async with httpx.AsyncClient(verify=verify, timeout=timeout) as client:
            r_api = await client.get(f"{base_url}/api/", headers=self._headers(tok))
            r_api.raise_for_status()
            api_msg = r_api.json().get("message", "API running.")

            r_states = await client.get(f"{base_url}/api/states", headers=self._headers(tok))
            r_states.raise_for_status()
            states = r_states.json()
            entity_count = len(states) if isinstance(states, list) else 0
            return {
                "ok": True,
                "message": api_msg,
                "entity_count": entity_count,
                "url": base_url,
            }

    async def list_entities(
        self,
        search: str = "",
        domain: str = "",
        refresh: bool = False,
    ) -> list[dict[str, Any]]:
        base_url, tok, verify, timeout = self._resolve_conn()
        now = time.monotonic()

        items: list[dict[str, Any]]
        if (
            not refresh
            and self._entities_cache is not None
            and self._entities_cache[1] == base_url
            and (now - self._entities_cache[0]) < 30.0
        ):
            items = self._entities_cache[2]
        else:
            async with httpx.AsyncClient(verify=verify, timeout=timeout) as client:
                r = await client.get(f"{base_url}/api/states", headers=self._headers(tok))
                r.raise_for_status()
                raw = r.json()
            parsed: list[dict[str, Any]] = []
            for st in raw if isinstance(raw, list) else []:
                eid = str(st.get("entity_id") or "")
                if not eid:
                    continue
                attrs = st.get("attributes") if isinstance(st.get("attributes"), dict) else {}
                parsed.append(
                    {
                        "entity_id": eid,
                        "domain": eid.split(".", 1)[0] if "." in eid else "",
                        "state": str(st.get("state", "")),
                        "friendly_name": str(attrs.get("friendly_name") or eid),
                        "unit": str(attrs.get("unit_of_measurement") or ""),
                        "attribute_keys": sorted(str(k) for k in attrs.keys()),
                    }
                )
            parsed.sort(key=lambda x: x["entity_id"])
            self._entities_cache = (now, base_url, parsed)
            items = parsed

        dom = domain.strip().lower()
        q = search.strip().lower()
        result = items
        if dom:
            result = [e for e in result if e["domain"] == dom]
        if q:
            result = [
                e for e in result if q in e["entity_id"].lower() or q in e["friendly_name"].lower()
            ]
        return result

    async def get_state(self, entity_id: str) -> dict[str, Any]:
        eid = entity_id.strip()
        if not eid:
            raise ValueError("entity_id is required")
        base_url, tok, verify, timeout = self._resolve_conn()
        async with httpx.AsyncClient(verify=verify, timeout=timeout) as client:
            r = await client.get(f"{base_url}/api/states/{eid}", headers=self._headers(tok))
            if r.status_code == 404:
                raise ValueError(f"Home Assistant entity '{eid}' not found")
            r.raise_for_status()
            return r.json()

    async def get_entities_formatted(
        self,
        entities: list[dict[str, Any] | str],
        include_name: bool = True,
        separator: str = " | ",
    ) -> str:
        if not entities:
            raise ValueError("At least one Home Assistant entity is required")

        normalized: list[dict[str, str]] = []
        for item in entities:
            if isinstance(item, str):
                eid = item.strip()
                if eid:
                    normalized.append({"entity_id": eid, "label": "", "attribute": ""})
            elif isinstance(item, dict):
                eid = str(item.get("entity_id") or "").strip()
                if eid:
                    normalized.append(
                        {
                            "entity_id": eid,
                            "label": str(item.get("label") or "").strip(),
                            "attribute": str(item.get("attribute") or "").strip(),
                        }
                    )

        if not normalized:
            raise ValueError("At least one valid Home Assistant entity_id is required")

        base_url, tok, verify, timeout = self._resolve_conn()
        async with httpx.AsyncClient(verify=verify, timeout=timeout) as client:
            async def fetch_one(spec: dict[str, str]) -> str:
                eid = spec["entity_id"]
                r = await client.get(f"{base_url}/api/states/{eid}", headers=self._headers(tok))
                if r.status_code == 404:
                    label = spec["label"] or eid
                    return f"{label}: not found" if include_name else "not found"
                r.raise_for_status()
                data = r.json()
                attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
                label = spec["label"] or str(attrs.get("friendly_name") or eid)
                attr_key = spec["attribute"]
                if attr_key:
                    val = attrs.get(attr_key)
                    val_str = "n/a" if val is None else str(val)
                else:
                    state_val = str(data.get("state", "unknown"))
                    unit = str(attrs.get("unit_of_measurement") or "").strip()
                    val_str = f"{state_val} {unit}".strip() if unit else state_val
                return f"{label}: {val_str}" if include_name else val_str

            parts = await asyncio.gather(*(fetch_one(spec) for spec in normalized))
        return separator.join(parts)

    async def run_action(
        self,
        entity_id: str,
        action: str,
        ack_text: str = "",
        read_back_state: bool = True,
        read_back_delay_ms: int = 300,
    ) -> str:
        eid = entity_id.strip()
        if not eid or "." not in eid:
            raise ValueError("A valid Home Assistant entity_id (e.g. switch.garage) is required")

        act = action.strip().lower()
        entity_domain = eid.split(".", 1)[0]

        if act in HA_ACTIONS:
            spec = HA_ACTIONS[act]
            svc_domain = spec["domain"] or entity_domain
            svc_name = spec["service"]
        elif "." in act:
            svc_domain, svc_name = act.split(".", 1)
        else:
            svc_domain, svc_name = entity_domain, act

        base_url, tok, verify, timeout = self._resolve_conn()
        async with httpx.AsyncClient(verify=verify, timeout=timeout) as client:
            r = await client.post(
                f"{base_url}/api/services/{svc_domain}/{svc_name}",
                headers=self._headers(tok),
                json={"entity_id": eid},
            )
            r.raise_for_status()

            state_str = ""
            unit_str = ""
            friendly = eid
            if read_back_state or "{state}" in ack_text or "{entity_name}" in ack_text:
                if read_back_delay_ms > 0:
                    await asyncio.sleep(min(3.0, read_back_delay_ms / 1000.0))
                r_st = await client.get(f"{base_url}/api/states/{eid}", headers=self._headers(tok))
                if r_st.status_code == 200:
                    st_data = r_st.json()
                    attrs = st_data.get("attributes") if isinstance(st_data.get("attributes"), dict) else {}
                    friendly = str(attrs.get("friendly_name") or eid)
                    state_str = str(st_data.get("state", ""))
                    unit_str = str(attrs.get("unit_of_measurement") or "").strip()

        full_state = f"{state_str} {unit_str}".strip() if unit_str else state_str
        if ack_text.strip():
            mapping = _SafeDict(
                entity_id=eid,
                entity_name=friendly,
                action=act,
                state=full_state or "ok",
                unit=unit_str,
            )
            return ack_text.strip().format_map(mapping)

        if read_back_state and full_state:
            return f"OK: {friendly} ({act} -> {full_state})"
        return f"OK: {friendly} ({act})"


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"
