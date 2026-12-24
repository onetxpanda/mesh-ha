"""FastAPI backend and web UI server for MeshCore Command Gateway."""

from __future__ import annotations

import argparse
import asyncio
import hmac
import io
import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import segno
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from mesh_gateway.actions import BUILTIN_HANDLERS
from mesh_gateway.config import AppConfig
from mesh_gateway.db import Database
from mesh_gateway.dispatcher import CommandDispatcher
from mesh_gateway.ha_client import HA_ACTIONS
from mesh_gateway.models import (
    AlertSendRequest,
    ChatSendRequest,
    ClientCreate,
    ClientUpdate,
    CommandCreate,
    CommandTestRequest,
    CommandUpdate,
    ConfigImportRequest,
    HATestRequest,
    ImportContactUriRequest,
    PluginFileUpdate,
    RadioChannelSetRequest,
    RadioConnectRequest,
    RadioIdentityUpdate,
    RadioParamsUpdate,
    RadioPinUpdate,
    RadioRestoreRequest,
    RoleCreate,
    RoleUpdate,
    SendMessageRequest,
    SettingsUpdate,
    TraceRequest,
)
from mesh_gateway.plugins import PluginManager
from mesh_gateway.traffic import TrafficPolicyError
from mesh_gateway.transport import forget_ble_bond, list_serial_ports, scan_ble_devices

logger = logging.getLogger(__name__)
FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def create_app(config: AppConfig | None = None) -> FastAPI:
    cfg = config or AppConfig.from_env()
    db = Database(cfg.db_path)
    plugins = PluginManager(cfg.plugins_dir)
    dispatcher = CommandDispatcher(db, plugins)

    shutdown_event = asyncio.Event()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await dispatcher.startup()
        try:
            yield
        finally:
            shutdown_event.set()
            await dispatcher.shutdown()
            db.close()

    app = FastAPI(title="MeshCore Command Gateway", version="0.1.0", lifespan=lifespan)
    app.state.config = cfg
    app.state.db = db
    app.state.plugins = plugins
    app.state.dispatcher = dispatcher

    # ------------------------------------------------------------------
    # Health, Identity (Proxy / Ingress), Status, SSE
    # ------------------------------------------------------------------
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "radio_connected": dispatcher.transport_manager.transport.is_connected}

    @app.get("/api/me")
    async def me(request: Request) -> dict[str, Any]:
        if cfg.trust_proxy_headers:
            user = request.headers.get("Remote-User") or request.headers.get("X-Remote-User-Name") or ""
            name = (
                request.headers.get("Remote-Name")
                or request.headers.get("X-Remote-User-Display-Name")
                or user
            )
            groups_raw = request.headers.get("Remote-Groups") or ""
            groups = [g.strip() for g in groups_raw.split(",") if g.strip()]
            email = request.headers.get("Remote-Email") or ""
            if user:
                source = "ingress" if request.headers.get("X-Ingress-Path") else "proxy"
                return {
                    "authenticated": True,
                    "user": user,
                    "name": name,
                    "groups": groups,
                    "email": email,
                    "source": source,
                }
            if request.headers.get("X-Ingress-Path"):
                return {
                    "authenticated": True,
                    "user": "homeassistant",
                    "name": "Home Assistant",
                    "groups": [],
                    "email": "",
                    "source": "ingress",
                }
        return {
            "authenticated": False,
            "user": "local",
            "name": "Local Admin",
            "groups": [],
            "email": "",
            "source": "local",
        }

    def public_settings(raw: dict[str, Any]) -> dict[str, Any]:
        out = dict(raw)
        sup_active = bool((os.environ.get("SUPERVISOR_TOKEN") or "").strip())
        tok = str(out.pop("ha_token", "") or "")
        if sup_active and not str(out.get("ha_url") or "").strip() and not tok.strip():
            out["ha_url"] = (os.environ.get("HA_SUPERVISOR_URL") or "http://supervisor/core").strip()
            out["ha_token_set"] = True
            out["ha_supervisor"] = True
        else:
            out["ha_token_set"] = bool(tok.strip())
            out["ha_supervisor"] = False
        pin = str(out.pop("ble_pin", "") or "")
        out["ble_pin_set"] = bool(pin.strip())
        alert_tok = str(out.pop("alert_webhook_token", "") or "")
        out["alert_token_set"] = bool(alert_tok.strip())
        return out

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        return {
            "radio": dispatcher.transport_manager.get_status(),
            "traffic": dispatcher.traffic.get_status(),
            "counts": db.get_summary_counts(),
            "settings": public_settings(db.get_settings()),
            "builtins": BUILTIN_HANDLERS,
            "ha_actions": HA_ACTIONS,
            "plugins_summary": {
                "handler_count": len(plugins.list_info()["handlers"]),
                "error_count": len(plugins.list_info()["errors"]),
            },
        }

    @app.get("/api/traffic")
    async def traffic_status() -> dict[str, Any]:
        return {"traffic": dispatcher.traffic.get_status()}

    @app.post("/api/traffic/reset")
    async def traffic_reset() -> dict[str, Any]:
        st = dispatcher.traffic.reset_lanes()
        await dispatcher.events.publish("traffic_status", st)
        return {"ok": True, "traffic": st}

    @app.get("/api/events")
    async def event_stream(request: Request) -> StreamingResponse:
        q = dispatcher.events.subscribe()

        async def generator():
            try:
                init_payload = json.dumps(
                    {
                        "radio": dispatcher.transport_manager.get_status(),
                        "traffic": dispatcher.traffic.get_status(),
                        "counts": db.get_summary_counts(),
                    }
                )
                yield f"event: hello\ndata: {init_payload}\n\n"
                while not shutdown_event.is_set():
                    if await request.is_disconnected():
                        break
                    get_task = asyncio.create_task(q.get())
                    stop_task = asyncio.create_task(shutdown_event.wait())
                    try:
                        done, pending = await asyncio.wait(
                            {get_task, stop_task},
                            timeout=10.0,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                    finally:
                        for t in (get_task, stop_task):
                            if not t.done():
                                t.cancel()
                        await asyncio.gather(get_task, stop_task, return_exceptions=True)
                    if stop_task in done:
                        break
                    if get_task in done:
                        item = get_task.result()
                        yield f"event: {item['type']}\ndata: {json.dumps(item['data'])}\n\n"
                    else:
                        ping_payload = json.dumps(
                            {
                                "ts": int(time.time()),
                                "radio_connected": dispatcher.transport_manager.transport.is_connected,
                            }
                        )
                        yield f"event: ping\ndata: {ping_payload}\n\n"
            finally:
                dispatcher.events.unsubscribe(q)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------------
    # Radio, Serial Ports, BLE Scan, Contacts, Channels
    # ------------------------------------------------------------------
    @app.get("/api/radio/ports")
    async def radio_ports() -> dict[str, Any]:
        return {"ports": list_serial_ports()}

    @app.get("/api/radio/ble-scan")
    async def radio_ble_scan(
        timeout: float = Query(default=5.0, ge=1.0, le=15.0),
        include_all: bool = Query(default=False),
    ) -> dict[str, Any]:
        try:
            devices = await scan_ble_devices(timeout=timeout, include_all=include_all)
            return {"devices": devices, "filtered_meshcore_only": not include_all}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"BLE scan failed: {exc}") from exc

    @app.post("/api/radio/ble-forget")
    async def radio_ble_forget(body: dict[str, Any] | None = None) -> dict[str, Any]:
        req_addr = str((body or {}).get("address") or "").strip()
        target_addr = req_addr or str(db.get_settings().get("ble_address") or "").strip()
        if not target_addr:
            raise HTTPException(status_code=400, detail="No BLE address provided or saved in settings")
        try:
            if dispatcher.transport_manager.transport.mode == "ble":
                await dispatcher.transport_manager.disconnect()
            res = await forget_ble_bond(target_addr)
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_ble_forget",
                sender_name=target_addr,
                raw_text=f"Removed BlueZ BLE bond for {target_addr}",
                status="ok",
                meta={"removed": res.get("removed")},
            )
            await dispatcher.events.publish("log", log_entry)
            return res
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/radio/contacts")
    async def radio_contacts(refresh: bool = False) -> dict[str, Any]:
        contacts = await dispatcher.transport_manager.transport.get_contacts(refresh=refresh)
        known_prefixes = {c["pubkey_prefix"]: c for c in db.list_clients()}
        enriched = []
        for c in contacts:
            prefix = c.get("pubkey_prefix", "")
            existing = known_prefixes.get(prefix)
            enriched.append(
                {
                    **c,
                    "registered": existing is not None,
                    "client_id": existing["id"] if existing else None,
                    "client_name": existing["name"] if existing else None,
                }
            )
        return {"contacts": enriched}

    @app.post("/api/radio/connect")
    async def radio_connect(body: RadioConnectRequest | None = None) -> dict[str, Any]:
        if body is not None:
            updates = body.model_dump(exclude_none=True)
            if updates:
                db.update_settings(updates)
        settings = db.get_settings()
        try:
            st = await dispatcher.transport_manager.reconnect(settings)
            return {"ok": True, "radio": st}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to connect radio: {exc}") from exc

    @app.post("/api/radio/disconnect")
    async def radio_disconnect() -> dict[str, Any]:
        st = await dispatcher.transport_manager.disconnect()
        return {"ok": True, "radio": st}

    @app.post("/api/radio/advert")
    async def radio_advert(flood: bool = True) -> dict[str, Any]:
        try:
            res = await dispatcher.send_advert(flood=flood)
            return res
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/send")
    async def radio_send(body: SendMessageRequest) -> dict[str, Any]:
        try:
            return await dispatcher.send_manual_dm(body.destination, body.text)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/radio/channels")
    async def radio_channels(refresh: bool = False) -> dict[str, Any]:
        channels = await dispatcher.transport_manager.transport.get_channels(refresh=refresh)
        return {"channels": channels}

    @app.put("/api/radio/channels/{channel_idx}")
    async def radio_set_channel(channel_idx: int, body: RadioChannelSetRequest) -> dict[str, Any]:
        if not 0 <= channel_idx <= 7:
            raise HTTPException(status_code=400, detail="channel_idx must be between 0 and 7")
        try:
            return await dispatcher.transport_manager.transport.set_channel(
                channel_idx, body.name, body.secret_hex
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/radio/channels/{channel_idx}")
    async def radio_delete_channel(channel_idx: int) -> dict[str, Any]:
        try:
            return await dispatcher.transport_manager.transport.delete_channel(channel_idx)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/sync-clock")
    async def radio_sync_clock() -> dict[str, Any]:
        try:
            return await dispatcher.transport_manager.transport.sync_clock()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/radio/identity")
    async def radio_set_identity(body: RadioIdentityUpdate) -> dict[str, Any]:
        if body.name is None and (body.lat is None or body.lon is None):
            raise HTTPException(status_code=400, detail="Provide node name and/or both lat & lon")
        try:
            st = await dispatcher.transport_manager.transport.set_identity(
                name=body.name, lat=body.lat, lon=body.lon
            )
            return {"ok": True, "radio": st}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/radio/pin")
    async def radio_set_pin(body: RadioPinUpdate) -> dict[str, Any]:
        try:
            res = await dispatcher.transport_manager.transport.set_device_pin(body.pin)
            if body.sync_gateway_pin:
                new_ble_pin = "" if body.pin == 0 else str(body.pin)
                db.update_settings({"ble_pin": new_ble_pin})
                transport = dispatcher.transport_manager.transport
                if hasattr(transport, "ble_pin"):
                    transport.ble_pin = new_ble_pin
            self_name = (dispatcher.transport_manager.get_status().get("self_info") or {}).get("name") or "Companion"
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_pin",
                sender_name=str(self_name),
                raw_text="Set BLE PIN (dynamic)" if body.pin == 0 else "Set BLE PIN (6-digit)",
                status="ok",
                meta={"dynamic": body.pin == 0, "synced_gateway_pin": body.sync_gateway_pin},
            )
            await dispatcher.events.publish("log", log_entry)
            return {
                "ok": True,
                "dynamic": res.get("dynamic", body.pin == 0),
                "synced_gateway_pin": body.sync_gateway_pin,
                "settings": public_settings(db.get_settings()),
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/radio/params")
    async def radio_set_params(body: RadioParamsUpdate) -> dict[str, Any]:
        try:
            st = await dispatcher.transport_manager.transport.set_radio_params(
                freq=body.freq,
                bw=body.bw,
                sf=body.sf,
                cr=body.cr,
                tx_power=body.tx_power,
            )
            self_name = (st.get("self_info") or {}).get("name") or "Companion"
            tx_part = f" · {body.tx_power} dBm" if body.tx_power is not None else ""
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_rf",
                sender_name=str(self_name),
                raw_text=f"Set LoRa RF: {body.freq:.3f} MHz · BW {body.bw:g} kHz · SF{body.sf} · CR{body.cr}{tx_part}",
                status="ok",
                meta={
                    "freq": body.freq,
                    "bw": body.bw,
                    "sf": body.sf,
                    "cr": body.cr,
                    "tx_power": body.tx_power,
                },
            )
            await dispatcher.events.publish("log", log_entry)
            return {"ok": True, "radio": st}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/reboot")
    async def radio_reboot() -> dict[str, Any]:
        try:
            self_name = (dispatcher.transport_manager.get_status().get("self_info") or {}).get("name") or "Companion"
            res = await dispatcher.transport_manager.transport.reboot_device()
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_reboot",
                sender_name=str(self_name),
                raw_text="Reboot companion radio",
                status="ok",
            )
            await dispatcher.events.publish("log", log_entry)
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/radio/backup")
    async def radio_backup(include_private_key: bool = True) -> dict[str, Any]:
        try:
            backup = await dispatcher.transport_manager.transport.export_radio_backup(
                include_private_key=include_private_key
            )
            gw_settings = db.get_settings()
            stored_pin = str(gw_settings.get("ble_pin") or "").strip()
            if stored_pin:
                backup["ble_pin"] = stored_pin
            id_info = backup.get("identity") or {}
            pk_status = id_info.get("private_key_status") or "unknown"
            self_name = id_info.get("name") or "Companion"
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_backup",
                sender_name=str(self_name),
                raw_text=(
                    f"Exported radio backup (key={pk_status}, "
                    f"{len(backup.get('channels') or [])} ch, {len(backup.get('contacts') or [])} contacts)"
                ),
                status="ok",
                meta={
                    "private_key_status": pk_status,
                    "channels": len(backup.get("channels") or []),
                    "contacts": len(backup.get("contacts") or []),
                },
            )
            await dispatcher.events.publish("log", log_entry)
            return backup
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/restore")
    async def radio_restore(body: RadioRestoreRequest) -> dict[str, Any]:
        try:
            res = await dispatcher.transport_manager.transport.restore_radio_backup(
                body.backup,
                restore_private_key=body.restore_private_key,
                restore_identity=body.restore_identity,
                restore_radio_params=body.restore_radio_params,
                restore_other_params=body.restore_other_params,
                restore_pin=body.restore_pin,
                restore_channels=body.restore_channels,
                restore_contacts=body.restore_contacts,
                reset_contact_paths=body.reset_contact_paths,
                sync_clock=body.sync_clock,
            )
            restored_pin = res.get("restored_pin")
            if body.restore_pin and body.sync_gateway_pin and restored_pin is not None:
                new_ble_pin = "" if int(restored_pin) == 0 else str(int(restored_pin))
                db.update_settings({"ble_pin": new_ble_pin})
                transport = dispatcher.transport_manager.transport
                if hasattr(transport, "ble_pin"):
                    transport.ble_pin = new_ble_pin
            self_name = (
                (res.get("radio") or {}).get("self_info") or {}
            ).get("name") or "Companion"
            counts = res.get("counts") or {}
            log_entry = db.add_audit_log(
                direction="outbound",
                sender_key="radio_restore",
                sender_name=str(self_name),
                raw_text=(
                    f"Restored radio backup ({', '.join(res.get('applied') or []) or 'none'}; "
                    f"{counts.get('channels', 0)} ch, {counts.get('contacts', 0)} contacts)"
                ),
                status="ok" if res.get("ok") else "error",
                meta={
                    "applied": res.get("applied"),
                    "counts": counts,
                    "error_count": len(res.get("errors") or []),
                    "reboot_recommended": res.get("reboot_recommended"),
                },
            )
            await dispatcher.events.publish("log", log_entry)
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/radio/contact-uri")
    async def radio_contact_uri(key: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            advert_uri = await dispatcher.transport_manager.transport.export_contact_uri(key=key)
            qr_uri = advert_uri
            if key is None:
                self_info = dispatcher.transport_manager.get_status().get("self_info") or {}
                pub = str(self_info.get("public_key") or "").strip().lower()
                name = str(self_info.get("name") or "").strip() or "MeshCore"
                node_type = int(self_info.get("adv_type") or 1)
                if len(pub) == 64:
                    qr_uri = "meshcore://contact/add?" + urlencode(
                        {"name": name, "public_key": pub, "type": node_type},
                        quote_via=quote,
                    )
            else:
                contacts = await dispatcher.transport_manager.transport.get_contacts(refresh=False)
                match = next(
                    (
                        c
                        for c in contacts
                        if str(c.get("public_key") or "").lower().startswith(key.strip().lower())
                    ),
                    None,
                )
                if match and len(str(match.get("public_key") or "")) == 64:
                    qr_uri = "meshcore://contact/add?" + urlencode(
                        {
                            "name": str(match.get("adv_name") or "Contact").strip(),
                            "public_key": str(match["public_key"]).lower(),
                            "type": int(match.get("type") or 1),
                        },
                        quote_via=quote,
                    )
            qr = segno.make(qr_uri, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="svg", scale=5, border=3, dark="#000000", light="#ffffff", xmldecl=False)
            return {
                "uri": qr_uri,
                "advert_uri": advert_uri,
                "qr_svg": buf.getvalue().decode("utf-8"),
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/import-uri")
    async def radio_import_uri(body: ImportContactUriRequest) -> dict[str, Any]:
        try:
            res = await dispatcher.transport_manager.transport.import_contact_uri(body.uri)
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/radio/contacts/{key}")
    async def radio_remove_contact(key: str) -> dict[str, Any]:
        try:
            return await dispatcher.transport_manager.transport.remove_contact(key)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/contacts/{key}/reset-path")
    async def radio_reset_path(key: str) -> dict[str, Any]:
        try:
            return await dispatcher.transport_manager.transport.reset_contact_path(key)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/contacts/{key}/discover-path")
    async def radio_discover_path(key: str) -> dict[str, Any]:
        try:
            return await dispatcher.discover_contact_path(key)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/contacts/{key}/status")
    async def radio_contact_status(key: str) -> dict[str, Any]:
        try:
            return await dispatcher.request_contact_status(key)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/contacts/{key}/telemetry")
    async def radio_contact_telemetry(key: str) -> dict[str, Any]:
        try:
            return await dispatcher.request_contact_telemetry(key)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/radio/trace")
    async def radio_trace(body: TraceRequest) -> dict[str, Any]:
        try:
            return await dispatcher.trace_path(body.path)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Outbound Alert Webhook (Token or Proxy/Ingress Session) & Config Backup
    # ------------------------------------------------------------------
    @app.post("/api/alerts/generate-token")
    async def alerts_generate_token() -> dict[str, Any]:
        new_tok = secrets.token_urlsafe(32)
        db.update_settings({"alert_webhook_token": new_tok})
        return {"ok": True, "token": new_tok}

    @app.post("/api/alerts/test")
    async def alerts_test(body: AlertSendRequest) -> dict[str, Any]:
        """UI endpoint for sending test alerts from the Web UI."""
        try:
            return await dispatcher.send_alert(
                message=body.message,
                role=body.role,
                role_id=body.role_id,
                client_id=body.client_id,
                destination=body.destination,
                channel_idx=body.channel_idx,
                title=body.title,
            )
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/alerts/send")
    async def alerts_send(request: Request, body: AlertSendRequest) -> dict[str, Any]:
        # Authorized if a trusted proxy/Ingress header is set OR a valid Bearer / X-Mesh-Alert-Token is provided.
        proxy_user = (
            (
                request.headers.get("Remote-User")
                or request.headers.get("X-Remote-User-Name")
                or request.headers.get("X-Ingress-Path")
                or ""
            ).strip()
            if cfg.trust_proxy_headers
            else ""
        )
        saved_tok = str(db.get_settings().get("alert_webhook_token") or "").strip()
        auth_hdr = request.headers.get("Authorization") or ""
        provided_tok = ""
        if auth_hdr.lower().startswith("bearer "):
            provided_tok = auth_hdr[7:].strip()
        elif request.headers.get("X-Mesh-Alert-Token"):
            provided_tok = request.headers.get("X-Mesh-Alert-Token", "").strip()

        if not proxy_user:
            if not saved_tok:
                raise HTTPException(
                    status_code=401,
                    detail="Alert webhook token is not configured. Generate one in Radio & Settings.",
                )
            if not provided_tok or not hmac.compare_digest(provided_tok, saved_tok):
                raise HTTPException(status_code=401, detail="Invalid or missing alert webhook token")

        try:
            return await dispatcher.send_alert(
                message=body.message,
                role=body.role,
                role_id=body.role_id,
                client_id=body.client_id,
                destination=body.destination,
                channel_idx=body.channel_idx,
                title=body.title,
            )
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/config/export")
    async def config_export() -> dict[str, Any]:
        return db.export_config()

    @app.post("/api/config/import")
    async def config_import(body: ConfigImportRequest) -> dict[str, Any]:
        counts = db.import_config(body.model_dump(exclude_none=True))
        traffic_st = dispatcher.reconfigure_traffic(db.get_settings())
        await dispatcher.events.publish("traffic_status", traffic_st)
        return {"ok": True, "imported": counts}

    # ------------------------------------------------------------------
    # Map, Discovered Nodes & Live RF Traffic
    # ------------------------------------------------------------------
    @app.get("/api/map/nodes")
    async def map_nodes() -> dict[str, Any]:
        return dispatcher.get_map_state()

    @app.post("/api/map/prune")
    async def map_prune(days: int | None = Query(default=None, ge=1, le=365)) -> dict[str, Any]:
        use_days = days if days is not None else int(db.get_settings().get("node_retention_days", 30))
        deleted = db.prune_stale_nodes(use_days)
        return {"ok": True, "deleted": deleted, "days": use_days}

    @app.post("/api/map/sync")
    async def map_sync() -> dict[str, Any]:
        try:
            return await dispatcher.sync_nodes_from_radio()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Radio contact sync failed: {exc}") from exc

    @app.get("/api/map/rf-traffic")
    async def map_rf_traffic() -> dict[str, Any]:
        return {
            "rf_traffic": dispatcher.get_rf_traffic_stats(),
            "recent_packets": list(dispatcher._rf_packets)[:80],
            "traffic_policy": dispatcher.traffic.get_status(),
        }

    @app.delete("/api/map/nodes/{public_key}")
    async def map_delete_node(public_key: str) -> dict[str, Any]:
        if not db.delete_node(public_key):
            raise HTTPException(status_code=404, detail="Node not found")
        return {"ok": True}

    @app.delete("/api/map/nodes")
    async def map_clear_nodes(keep_contacts: bool = True) -> dict[str, Any]:
        deleted = db.clear_discovered_nodes(keep_contacts=keep_contacts)
        return {"ok": True, "deleted": deleted}

    # ------------------------------------------------------------------
    # Messages (Channels + Direct Messages Chat Window)
    # ------------------------------------------------------------------
    @app.get("/api/messages/conversations")
    async def list_conversations() -> dict[str, Any]:
        radio_chans = await dispatcher.transport_manager.transport.get_channels()
        return db.list_conversations(radio_chans)

    @app.get("/api/messages")
    async def list_messages(
        kind: str | None = Query(default=None),
        channel_idx: int | None = Query(default=None),
        peer_key: str | None = Query(default=None),
        limit: int = Query(default=150, ge=1, le=500),
    ) -> dict[str, Any]:
        msgs = db.list_messages(kind=kind, channel_idx=channel_idx, peer_key=peer_key, limit=limit)
        return {"messages": msgs}

    @app.post("/api/messages/send")
    async def send_chat_message(body: ChatSendRequest) -> dict[str, Any]:
        try:
            if body.kind == "channel":
                idx = 0 if body.channel_idx is None else body.channel_idx
                return await dispatcher.send_channel_message(idx, body.text, reply_to_msg_id=body.reply_to_msg_id)
            if not body.destination:
                raise HTTPException(status_code=400, detail="destination public key is required for DM")
            return await dispatcher.send_manual_dm(body.destination, body.text, reply_to_msg_id=body.reply_to_msg_id)
        except TrafficPolicyError as exc:
            raise HTTPException(
                status_code=429,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/messages")
    async def clear_messages(
        kind: str | None = Query(default=None),
        channel_idx: int | None = Query(default=None),
        peer_key: str | None = Query(default=None),
    ) -> dict[str, Any]:
        deleted = db.clear_messages(kind=kind, channel_idx=channel_idx, peer_key=peer_key)
        return {"ok": True, "deleted": deleted}

    # ------------------------------------------------------------------
    # Commands CRUD & Test
    # ------------------------------------------------------------------
    @app.get("/api/commands")
    async def list_commands() -> dict[str, Any]:
        return {"commands": db.list_commands(), "builtins": BUILTIN_HANDLERS, "ha_actions": HA_ACTIONS}

    @app.post("/api/commands", status_code=201)
    async def create_command(body: CommandCreate) -> dict[str, Any]:
        try:
            cmd = db.create_command(
                name=body.name,
                description=body.description,
                enabled=body.enabled,
                action_type=body.action_type,
                config=body.config,
                cooldown_seconds=body.cooldown_seconds,
                reply_enabled=body.reply_enabled,
                role_ids=body.role_ids,
                requires_confirmation=body.requires_confirmation,
                arg_validation_regex=body.arg_validation_regex,
                arg_allowed_values=body.arg_allowed_values,
            )
            return {"command": cmd}
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Command '{body.name}' already exists") from exc

    @app.put("/api/commands/{command_id}")
    async def update_command(command_id: int, body: CommandUpdate) -> dict[str, Any]:
        try:
            cmd = db.update_command(
                command_id=command_id,
                name=body.name,
                description=body.description,
                enabled=body.enabled,
                action_type=body.action_type,
                config=body.config,
                cooldown_seconds=body.cooldown_seconds,
                reply_enabled=body.reply_enabled,
                role_ids=body.role_ids,
                requires_confirmation=body.requires_confirmation,
                arg_validation_regex=body.arg_validation_regex,
                arg_allowed_values=body.arg_allowed_values,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Command name conflict") from exc
        if cmd is None:
            raise HTTPException(status_code=404, detail="Command not found")
        return {"command": cmd}

    @app.delete("/api/commands/{command_id}")
    async def delete_command(command_id: int) -> dict[str, Any]:
        if not db.delete_command(command_id):
            raise HTTPException(status_code=404, detail="Command not found")
        return {"ok": True}

    @app.post("/api/commands/{command_id}/test")
    async def test_command(command_id: int, body: CommandTestRequest) -> dict[str, Any]:
        try:
            return await dispatcher.test_command(command_id, args=body.args, client_id=body.client_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Command not found") from exc

    # ------------------------------------------------------------------
    # Roles CRUD
    # ------------------------------------------------------------------
    @app.get("/api/roles")
    async def list_roles() -> dict[str, Any]:
        return {"roles": db.list_roles()}

    @app.post("/api/roles", status_code=201)
    async def create_role(body: RoleCreate) -> dict[str, Any]:
        try:
            role = db.create_role(body.name, body.description, body.command_ids)
            return {"role": role}
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Role '{body.name}' already exists") from exc

    @app.put("/api/roles/{role_id}")
    async def update_role(role_id: int, body: RoleUpdate) -> dict[str, Any]:
        try:
            role = db.update_role(
                role_id=role_id,
                name=body.name,
                description=body.description,
                command_ids=body.command_ids,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Role name conflict") from exc
        if role is None:
            raise HTTPException(status_code=404, detail="Role not found")
        return {"role": role}

    @app.delete("/api/roles/{role_id}")
    async def delete_role(role_id: int) -> dict[str, Any]:
        if not db.delete_role(role_id):
            raise HTTPException(status_code=404, detail="Role not found")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Clients CRUD
    # ------------------------------------------------------------------
    @app.get("/api/clients")
    async def list_clients() -> dict[str, Any]:
        return {"clients": db.list_clients()}

    @app.post("/api/clients", status_code=201)
    async def create_client(body: ClientCreate) -> dict[str, Any]:
        try:
            client = db.create_client(
                name=body.name,
                public_key=body.public_key,
                enabled=body.enabled,
                notes=body.notes,
                role_ids=body.role_ids,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="A client with that public key (or 12-char key prefix) already exists",
            ) from exc
        radio_synced = False
        if client.get("enabled") and len(str(client.get("public_key") or "")) == 64:
            try:
                res = await dispatcher.transport_manager.transport.ensure_contact(
                    public_key=str(client["public_key"]),
                    name=str(client["name"]),
                )
                radio_synced = bool(res.get("ok"))
            except Exception as exc:
                logger.warning("Failed syncing new client %s to radio: %s", client.get("name"), exc)
        return {"client": client, "radio_synced": radio_synced}

    @app.put("/api/clients/{client_id}")
    async def update_client(client_id: int, body: ClientUpdate) -> dict[str, Any]:
        try:
            client = db.update_client(
                client_id=client_id,
                name=body.name,
                public_key=body.public_key,
                enabled=body.enabled,
                notes=body.notes,
                role_ids=body.role_ids,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="Public key (or 12-char prefix) conflicts with another client",
            ) from exc
        if client is None:
            raise HTTPException(status_code=404, detail="Client not found")
        radio_synced = False
        if client.get("enabled") and len(str(client.get("public_key") or "")) == 64:
            try:
                res = await dispatcher.transport_manager.transport.ensure_contact(
                    public_key=str(client["public_key"]),
                    name=str(client["name"]),
                )
                radio_synced = bool(res.get("ok"))
            except Exception as exc:
                logger.warning("Failed syncing updated client %s to radio: %s", client.get("name"), exc)
        return {"client": client, "radio_synced": radio_synced}

    @app.delete("/api/clients/{client_id}")
    async def delete_client(client_id: int) -> dict[str, Any]:
        if not db.delete_client(client_id):
            raise HTTPException(status_code=404, detail="Client not found")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Plugins
    # ------------------------------------------------------------------
    @app.get("/api/plugins")
    async def list_plugins() -> dict[str, Any]:
        return plugins.list_info()

    @app.post("/api/plugins/reload")
    async def reload_plugins() -> dict[str, Any]:
        return plugins.reload()

    @app.get("/api/plugins/files/{filename}")
    async def read_plugin_file(filename: str) -> dict[str, Any]:
        try:
            return {"filename": filename, "content": plugins.read_file(filename)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/plugins/files/{filename}")
    async def write_plugin_file(filename: str, body: PluginFileUpdate) -> dict[str, Any]:
        try:
            info = plugins.write_file(filename, body.content)
            return {"ok": True, "plugins": info}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/plugins/files/{filename}")
    async def delete_plugin_file(filename: str) -> dict[str, Any]:
        try:
            info = plugins.delete_file(filename)
            return {"ok": True, "plugins": info}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Home Assistant Integration (Test + Entity Picker)
    # ------------------------------------------------------------------
    @app.post("/api/ha/test")
    async def ha_test(body: HATestRequest | None = None) -> dict[str, Any]:
        try:
            url = body.ha_url if body and body.ha_url is not None else None
            tok = body.ha_token if body and body.ha_token else None
            verify = body.ha_verify_ssl if body and body.ha_verify_ssl is not None else None
            return await dispatcher.ha_client.test_connection(url=url, token=tok, verify_ssl=verify)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Home Assistant connection failed: {exc}") from exc

    @app.get("/api/ha/entities")
    async def ha_entities(
        search: str = Query(default=""),
        domain: str = Query(default=""),
        refresh: bool = Query(default=False),
    ) -> dict[str, Any]:
        try:
            entities = await dispatcher.ha_client.list_entities(
                search=search, domain=domain, refresh=refresh
            )
            return {"entities": entities}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Audit Logs & Settings
    # ------------------------------------------------------------------
    @app.get("/api/logs")
    async def list_logs(
        limit: int = Query(default=100, ge=1, le=500),
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return {"logs": db.list_audit_logs(limit=limit, status=status_filter, search=search)}

    @app.delete("/api/logs")
    async def clear_logs() -> dict[str, Any]:
        deleted = db.clear_audit_logs()
        return {"ok": True, "deleted": deleted}

    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        return {"settings": public_settings(db.get_settings())}

    @app.put("/api/settings")
    async def update_settings(body: SettingsUpdate) -> dict[str, Any]:
        before = db.get_settings()
        updates = body.model_dump(exclude_none=True)
        clear_tok = bool(updates.pop("ha_clear_token", False))
        if clear_tok:
            updates["ha_token"] = ""
        elif "ha_token" in updates and not str(updates["ha_token"]).strip():
            updates.pop("ha_token")

        clear_pin = bool(updates.pop("ble_clear_pin", False))
        if clear_pin:
            updates["ble_pin"] = ""
        elif "ble_pin" in updates and not str(updates["ble_pin"]).strip():
            updates.pop("ble_pin")

        clear_alert = bool(updates.pop("alert_clear_token", False))
        if clear_alert:
            updates["alert_webhook_token"] = ""
        elif "alert_webhook_token" in updates and not str(updates["alert_webhook_token"]).strip():
            updates.pop("alert_webhook_token")

        after = db.update_settings(updates)
        traffic_st = dispatcher.reconfigure_traffic(after)
        await dispatcher.events.publish("traffic_status", traffic_st)

        transport_keys = {
            "transport_mode",
            "serial_port",
            "serial_baudrate",
            "tcp_host",
            "tcp_port",
            "ble_address",
            "ble_pin",
            "auto_sync_clock",
            "stats_poll_seconds",
        }
        transport_changed = any(before.get(k) != after.get(k) for k in transport_keys)
        reconnect_error = None
        if transport_changed:
            _, reconnect_error = await dispatcher.transport_manager.apply_settings(
                after, connect_now=False
            )

        return {
            "settings": public_settings(after),
            "radio": dispatcher.transport_manager.get_status(),
            "traffic": traffic_st,
            "reconnect_error": reconnect_error,
        }

    # ------------------------------------------------------------------
    # React SPA & PWA Root Assets (built Vite bundle in frontend/dist)
    # ------------------------------------------------------------------
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    pwa_files: dict[str, tuple[str, dict[str, str]]] = {
        "manifest.webmanifest": ("application/manifest+json", {"Cache-Control": "no-cache"}),
        "sw.js": ("application/javascript", {"Cache-Control": "no-store, no-cache, must-revalidate", "Service-Worker-Allowed": "/"}),
        "icon.svg": ("image/svg+xml", {"Cache-Control": "public, max-age=86400"}),
        "icon-192.png": ("image/png", {"Cache-Control": "public, max-age=86400"}),
        "icon-512.png": ("image/png", {"Cache-Control": "public, max-age=86400"}),
        "icon-maskable-512.png": ("image/png", {"Cache-Control": "public, max-age=86400"}),
        "apple-touch-icon.png": ("image/png", {"Cache-Control": "public, max-age=86400"}),
        "favicon-32x32.png": ("image/png", {"Cache-Control": "public, max-age=86400"}),
        "favicon.ico": ("image/x-icon", {"Cache-Control": "public, max-age=86400"}),
    }

    for fname, (media_type, hdrs) in pwa_files.items():
        def _make_static_route(file_name: str, mtype: str, headers: dict[str, str]):
            async def _serve_file() -> FileResponse:
                target = FRONTEND_DIST_DIR / file_name
                if not target.exists():
                    raise HTTPException(status_code=404, detail="Asset not found")
                return FileResponse(target, media_type=mtype, headers=headers)
            return _serve_file

        app.add_api_route(f"/{fname}", _make_static_route(fname, media_type, hdrs), methods=["GET"])

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(
            FRONTEND_DIST_DIR / "index.html",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    cfg = AppConfig.from_env()
    parser = argparse.ArgumentParser(description="MeshCore Command Gateway Server")
    parser.add_argument("--host", default=cfg.host)
    parser.add_argument("--port", type=int, default=cfg.port)
    args = parser.parse_args()

    app = create_app(cfg)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
