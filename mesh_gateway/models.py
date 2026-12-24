"""Pydantic models for the MeshCore Command Gateway API and internals."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

HEX_KEY_RE = re.compile(r"^[0-9a-fA-F]+$")
CMD_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
ROLE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._ -]{0,63}$")


ActionType = Literal["shell", "template", "builtin", "plugin", "homeassistant"]
TransportMode = Literal["serial", "tcp", "ble"]
UnknownSenderPolicy = Literal["ignore", "reply"]


def normalize_public_key(value: str) -> str:
    cleaned = value.strip().lower().replace(":", "").replace(" ", "")
    if len(cleaned) not in (12, 64) or not HEX_KEY_RE.match(cleaned):
        raise ValueError(
            "Public key must be a 12-character hex prefix or full 64-character hex Ed25519 key"
        )
    return cleaned


class SettingsUpdate(BaseModel):
    transport_mode: TransportMode | None = None
    serial_port: str | None = None
    serial_baudrate: int | None = Field(default=None, ge=1200, le=921600)
    tcp_host: str | None = Field(default=None, max_length=256)
    tcp_port: int | None = Field(default=None, ge=1, le=65535)
    ble_address: str | None = Field(default=None, max_length=128)
    ble_pin: str | None = Field(default=None, max_length=32)
    ble_clear_pin: bool | None = None
    auto_connect: bool | None = None
    auto_sync_clock: bool | None = None
    stats_poll_seconds: int | None = Field(default=None, ge=0, le=3600)
    node_retention_days: int | None = Field(default=None, ge=0, le=365)
    confirmation_timeout_seconds: int | None = Field(default=None, ge=15, le=600)
    alert_webhook_token: str | None = Field(default=None, max_length=256)
    alert_clear_token: bool | None = None
    command_prefix: str | None = Field(default=None, max_length=8)
    unknown_sender_policy: UnknownSenderPolicy | None = None
    unknown_sender_reply: str | None = Field(default=None, max_length=140)
    reply_on_unauthorized: bool | None = None
    unauthorized_reply: str | None = Field(default=None, max_length=140)
    reply_on_unknown_command: bool | None = None
    max_reply_bytes: int | None = Field(default=None, ge=40, le=200)
    max_reply_chunks: int | None = Field(default=None, ge=1, le=20)
    chunk_delay_ms: int | None = Field(default=None, ge=0, le=10000)
    use_retry_delivery: bool | None = None
    ha_url: str | None = Field(default=None, max_length=256)
    ha_token: str | None = Field(default=None, max_length=512)
    ha_clear_token: bool | None = None
    ha_verify_ssl: bool | None = None
    ha_timeout_seconds: int | None = Field(default=None, ge=2, le=60)
    traffic_policy_enabled: bool | None = None
    traffic_direct_burst: int | None = Field(default=None, ge=1, le=100)
    traffic_direct_refill_seconds: int | None = Field(default=None, ge=5, le=600)
    traffic_messages_burst: int | None = Field(default=None, ge=1, le=50)
    traffic_messages_refill_seconds: int | None = Field(default=None, ge=10, le=600)
    traffic_flood_burst: int | None = Field(default=None, ge=1, le=20)
    traffic_flood_refill_seconds: int | None = Field(default=None, ge=30, le=1800)
    traffic_min_tx_interval_ms: int | None = Field(default=None, ge=0, le=10000)
    traffic_dedupe_seconds: int | None = Field(default=None, ge=0, le=120)
    traffic_max_retry_attempts: int | None = Field(default=None, ge=1, le=5)
    traffic_max_flood_retries: int | None = Field(default=None, ge=0, le=3)


class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=256)
    command_ids: list[int] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not ROLE_NAME_RE.match(v):
            raise ValueError("Role name must start with alphanumeric and contain only letters, numbers, ., _, -, space")
        return v


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=256)
    command_ids: list[int] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not ROLE_NAME_RE.match(v):
            raise ValueError("Role name must start with alphanumeric and contain only letters, numbers, ., _, -, space")
        return v


class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    public_key: str
    enabled: bool = True
    notes: str = Field(default="", max_length=512)
    role_ids: list[int] = Field(default_factory=list)

    @field_validator("public_key")
    @classmethod
    def validate_key(cls, v: str) -> str:
        return normalize_public_key(v)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Client name cannot be empty")
        return v


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    public_key: str | None = None
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=512)
    role_ids: list[int] | None = None

    @field_validator("public_key")
    @classmethod
    def validate_key(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return normalize_public_key(v)


class CommandCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=256)
    enabled: bool = True
    action_type: ActionType
    config: dict[str, Any] = Field(default_factory=dict)
    cooldown_seconds: int = Field(default=0, ge=0, le=86400)
    reply_enabled: bool = True
    requires_confirmation: bool = False
    arg_validation_regex: str = Field(default="", max_length=256)
    arg_allowed_values: str = Field(default="", max_length=512)
    role_ids: list[int] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip().lower()
        if not CMD_NAME_RE.match(v):
            raise ValueError("Command name must start with alphanumeric and contain only letters, numbers, ., _, -")
        return v

    @field_validator("arg_validation_regex")
    @classmethod
    def validate_regex(cls, v: str) -> str:
        if v.strip():
            re.compile(v.strip())
        return v.strip()


class CommandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=256)
    enabled: bool | None = None
    action_type: ActionType | None = None
    config: dict[str, Any] | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)
    reply_enabled: bool | None = None
    requires_confirmation: bool | None = None
    arg_validation_regex: str | None = Field(default=None, max_length=256)
    arg_allowed_values: str | None = Field(default=None, max_length=512)
    role_ids: list[int] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().lower()
        if not CMD_NAME_RE.match(v):
            raise ValueError("Command name must start with alphanumeric and contain only letters, numbers, ., _, -")
        return v

    @field_validator("arg_validation_regex")
    @classmethod
    def validate_regex(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if v.strip():
            re.compile(v.strip())
        return v.strip()


class CommandTestRequest(BaseModel):
    args: str = ""
    client_id: int | None = None


class SendMessageRequest(BaseModel):
    destination: str = Field(min_length=12, max_length=64)
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("destination")
    @classmethod
    def validate_dest(cls, v: str) -> str:
        return normalize_public_key(v)


class PluginFileUpdate(BaseModel):
    content: str


class RadioConnectRequest(BaseModel):
    transport_mode: TransportMode | None = None
    serial_port: str | None = None
    serial_baudrate: int | None = Field(default=None, ge=1200, le=921600)
    tcp_host: str | None = Field(default=None, max_length=256)
    tcp_port: int | None = Field(default=None, ge=1, le=65535)
    ble_address: str | None = Field(default=None, max_length=128)
    ble_pin: str | None = Field(default=None, max_length=32)


class HATestRequest(BaseModel):
    ha_url: str | None = None
    ha_token: str | None = None
    ha_verify_ssl: bool | None = None


class ChatSendRequest(BaseModel):
    kind: Literal["channel", "dm"]
    channel_idx: int | None = Field(default=None, ge=0, le=31)
    destination: str | None = None
    text: str = Field(min_length=1, max_length=2000)
    reply_to_msg_id: int | None = Field(default=None, ge=1)

    @field_validator("destination")
    @classmethod
    def validate_opt_dest(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        return normalize_public_key(v)


class RadioIdentityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)


class RadioPinUpdate(BaseModel):
    pin: int
    sync_gateway_pin: bool = True

    @field_validator("pin")
    @classmethod
    def validate_pin(cls, v: int) -> int:
        if v == 0 or (100000 <= v <= 999999):
            return v
        raise ValueError("PIN must be a 6-digit number (100000–999999) or 0 for dynamic/random PIN")


class RadioParamsUpdate(BaseModel):
    freq: float = Field(ge=150.0, le=2500.0)
    bw: float = Field(ge=7.8, le=500.0)
    sf: int = Field(ge=5, le=12)
    cr: int = Field(ge=5, le=8)
    tx_power: int | None = Field(default=None, ge=0, le=30)


class RadioChannelSetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    secret_hex: str | None = Field(default=None, max_length=64)

    @field_validator("secret_hex")
    @classmethod
    def validate_secret(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        cleaned = v.strip().lower().replace(" ", "").replace(":", "")
        if len(cleaned) != 32 or not HEX_KEY_RE.match(cleaned):
            raise ValueError("Channel secret must be exactly 32 hex characters (16 bytes), or leave blank for #hashtag auto-key")
        return cleaned


class ImportContactUriRequest(BaseModel):
    uri: str = Field(min_length=12, max_length=512)


class TraceRequest(BaseModel):
    path: str = Field(default="", max_length=128)


class AlertSendRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    role: str | None = None
    role_id: int | None = None
    client_id: int | None = None
    destination: str | None = None
    channel_idx: int | None = Field(default=None, ge=0, le=31)
    title: str | None = Field(default=None, max_length=64)

    @field_validator("destination")
    @classmethod
    def validate_alert_dest(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        return normalize_public_key(v)


class ConfigImportRequest(BaseModel):
    settings: dict[str, Any] | None = None
    roles: list[dict[str, Any]] | None = None
    commands: list[dict[str, Any]] | None = None
    clients: list[dict[str, Any]] | None = None


class RadioRestoreRequest(BaseModel):
    backup: dict[str, Any]
    restore_private_key: bool = True
    restore_identity: bool = True
    restore_radio_params: bool = True
    restore_other_params: bool = True
    restore_pin: bool = False
    sync_gateway_pin: bool = True
    restore_channels: bool = True
    restore_contacts: bool = True
    reset_contact_paths: bool = False
    sync_clock: bool = True
