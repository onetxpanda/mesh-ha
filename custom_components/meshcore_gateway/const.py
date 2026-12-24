"""Constants for the MeshCore Gateway integration."""

from __future__ import annotations

DOMAIN = "meshcore_gateway"

CONF_URL = "url"
CONF_ALERT_TOKEN = "alert_token"
CONF_TRACKED_NODES = "tracked_nodes"
CONF_FIRE_RF_EVENTS = "fire_rf_events"

DEFAULT_URL = "http://localhost:8830"
DEFAULT_SCAN_INTERVAL_SECONDS = 60

EVENT_MESSAGE = f"{DOMAIN}_message"
EVENT_COMMAND = f"{DOMAIN}_command"
EVENT_RF_PACKET = f"{DOMAIN}_rf_packet"

SERVICE_SEND_MESSAGE = "send_message"
SERVICE_SEND_CHANNEL_MESSAGE = "send_channel_message"
SERVICE_SEND_ALERT = "send_alert"
SERVICE_SEND_ADVERT = "send_advert"
SERVICE_TRACE_PATH = "trace_path"
SERVICE_REQUEST_STATUS = "request_status"
SERVICE_REQUEST_TELEMETRY = "request_telemetry"

REPAIR_RADIO_DISCONNECTED = "radio_disconnected"

PLATFORMS = [
    "binary_sensor",
    "sensor",
    "device_tracker",
    "button",
    "notify",
]
