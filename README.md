# MeshCore Gateway for Home Assistant

Home Assistant add-on and custom integration for a MeshCore LoRa companion radio (BLE, USB serial, or TCP).

## Add-on Installation

1. In Home Assistant, go to **Settings → Add-ons → Add-on Store → ⋮ → Repositories**.
2. Add `https://github.com/onetxpanda/mesh-ha`.
3. Install **MeshCore Gateway**, configure your initial transport options if desired, and start the add-on.
4. Open the **MeshCore** panel in the Home Assistant sidebar (Ingress) or connect directly on port `8830`.

Persistent state (`mesh.db`) and custom Python plugins (`plugins/`) are stored in the add-on config directory (`/addon_configs/<slug>/`).

## Custom Integration Installation

1. Add `https://github.com/onetxpanda/mesh-ha` as a custom repository in HACS (category: **Integration**), or copy `custom_components/meshcore_gateway` into `/config/custom_components/meshcore_gateway`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → MeshCore Gateway**.
4. Enter the add-on URL (for example `http://<addon-hostname>:8830` or `http://<ha-host>:8830`).

## Features

- **Add-on:** Companion radio management (BLE/USB/TCP, LoRa RF presets, BLE PIN, identity, adverts, contact QR), live mesh map with RF packet feed and trace echo, channel/DM chat, role-based `!command` engine (Home Assistant entities/actions, templates, shell, Python plugins), traffic governor, and webhook alerts.
- **Integration:** Real-time SSE-backed sensors and binary sensors for the companion radio and selected nodes/repeaters, GPS `device_tracker` entities, `button` controls, `notify` entities, Home Assistant services (`send_message`, `send_channel_message`, `send_alert`, `send_advert`, `trace_path`, `request_status`, `request_telemetry`), and `meshcore_gateway_message` / `meshcore_gateway_command` bus events.
