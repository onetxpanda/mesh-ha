"""Async HTTP and SSE client for the MeshCore Gateway add-on API."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import aiohttp


class MeshCoreGatewayApiError(Exception):
    """Raised when the MeshCore Gateway API returns an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class MeshCoreGatewayApi:
    """Client for the MeshCore Gateway REST + SSE endpoints."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        alert_token: str = "",
    ) -> None:
        self._session = session
        self.base_url = base_url.strip().rstrip("/")
        self.alert_token = alert_token.strip()

    def _headers(self, include_auth: bool = False) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if include_auth and self.alert_token:
            headers["Authorization"] = f"Bearer {self.alert_token}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        include_auth: bool = False,
        timeout: float = 20.0,
    ) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            async with self._session.request(
                method,
                url,
                json=json_body,
                params=params,
                headers=self._headers(include_auth=include_auth),
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                data: Any = None
                if text:
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError:
                        data = {"detail": text}
                if resp.status >= 400:
                    detail = data.get("detail") if isinstance(data, dict) else text
                    raise MeshCoreGatewayApiError(
                        str(detail or resp.reason or f"HTTP {resp.status}"),
                        status=resp.status,
                    )
                return data
        except MeshCoreGatewayApiError:
            raise
        except aiohttp.ClientError as exc:
            raise MeshCoreGatewayApiError(f"Connection error: {exc}") from exc

    async def get_health(self) -> dict[str, Any]:
        return await self._request("GET", "/api/health", timeout=10.0)

    async def get_status(self) -> dict[str, Any]:
        return await self._request("GET", "/api/status", timeout=15.0)

    async def get_map_nodes(self) -> dict[str, Any]:
        return await self._request("GET", "/api/map/nodes", timeout=15.0)

    async def get_roles(self) -> list[dict[str, Any]]:
        res = await self._request("GET", "/api/roles", timeout=15.0)
        return list(res.get("roles") or []) if isinstance(res, dict) else []

    async def get_clients(self) -> list[dict[str, Any]]:
        res = await self._request("GET", "/api/clients", timeout=15.0)
        return list(res.get("clients") or []) if isinstance(res, dict) else []

    async def send_message(self, destination: str, text: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/radio/send",
            json_body={"destination": destination, "text": text},
            timeout=30.0,
        )

    async def send_channel_message(self, channel_idx: int, text: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/messages/send",
            json_body={"kind": "channel", "channel_idx": int(channel_idx), "text": text},
            timeout=20.0,
        )

    async def send_alert(
        self,
        message: str,
        *,
        title: str | None = None,
        role: str | None = None,
        destination: str | None = None,
        channel_idx: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"message": message}
        if title:
            payload["title"] = title
        if role:
            payload["role"] = role
        if destination:
            payload["destination"] = destination
        if channel_idx is not None:
            payload["channel_idx"] = int(channel_idx)
        return await self._request(
            "POST",
            "/api/alerts/test" if not self.alert_token else "/api/alerts/send",
            json_body=payload,
            include_auth=True,
            timeout=30.0,
        )

    async def send_advert(self, flood: bool = False) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/radio/advert",
            params={"flood": "true" if flood else "false"},
            timeout=20.0,
        )

    async def sync_clock(self) -> dict[str, Any]:
        return await self._request("POST", "/api/radio/sync-clock", timeout=15.0)

    async def reboot_radio(self) -> dict[str, Any]:
        return await self._request("POST", "/api/radio/reboot", timeout=15.0)

    async def trace_path(self, path: str = "") -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/radio/trace",
            json_body={"path": path},
            timeout=25.0,
        )

    async def request_status(self, key: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/radio/contacts/{key}/status",
            timeout=25.0,
        )

    async def request_telemetry(self, key: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/radio/contacts/{key}/telemetry",
            timeout=25.0,
        )

    async def iter_events(self) -> AsyncIterator[tuple[str, Any]]:
        """Yield `(event_name, parsed_payload)` tuples from `/api/events` SSE stream."""
        url = f"{self.base_url}/api/events"
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=35)
        async with self._session.get(
            url,
            headers={"Accept": "text/event-stream"},
            timeout=timeout,
        ) as resp:
            if resp.status >= 400:
                raise MeshCoreGatewayApiError(f"SSE HTTP {resp.status}", status=resp.status)

            event_name = "message"
            data_lines: list[str] = []
            async for raw_line in resp.content:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        raw_data = "\n".join(data_lines)
                        try:
                            payload: Any = json.loads(raw_data)
                        except json.JSONDecodeError:
                            payload = raw_data
                        yield event_name, payload
                    event_name = "message"
                    data_lines = []
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line[6:].strip() or "message"
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
