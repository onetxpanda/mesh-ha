"""Sensor platform for MeshCore Gateway (companion radio + tracked nodes)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MeshCoreGatewayCoordinator


def _battery_pct(mv: Any) -> int | None:
    try:
        v = float(mv) / 1000.0
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    return max(0, min(100, round(((v - 3.3) / (4.2 - 3.3)) * 100)))


def _parse_iso_dt(val: Any) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


@dataclass(frozen=True, kw_only=True)
class CompanionSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]


COMPANION_SENSORS: tuple[CompanionSensorDescription, ...] = (
    CompanionSensorDescription(
        key="battery_mv",
        name="Battery Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        value_fn=lambda d: ((d.get("status") or {}).get("radio") or {}).get("self_info", {}).get("battery_mv"),
    ),
    CompanionSensorDescription(
        key="battery_pct",
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda d: _battery_pct(
            ((d.get("status") or {}).get("radio") or {}).get("self_info", {}).get("battery_mv")
        ),
    ),
    CompanionSensorDescription(
        key="noise_floor",
        name="Noise Floor",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        value_fn=lambda d: (
            (((d.get("status") or {}).get("radio") or {}).get("radio_stats") or {})
            .get("radio", {})
            .get("noise_floor")
        ),
    ),
    CompanionSensorDescription(
        key="last_snr",
        name="Last RF SNR",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        icon="mdi:signal-variant",
        value_fn=lambda d: ((d.get("map_state") or {}).get("rf_traffic") or {}).get("last_snr"),
    ),
    CompanionSensorDescription(
        key="packets_1m",
        name="RF Packets per Minute",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="pkt/min",
        icon="mdi:radio-tower",
        value_fn=lambda d: ((d.get("map_state") or {}).get("rf_traffic") or {}).get("packets_1m"),
    ),
    CompanionSensorDescription(
        key="tx_airtime",
        name="TX Airtime",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda d: (
            (((d.get("status") or {}).get("radio") or {}).get("radio_stats") or {})
            .get("radio", {})
            .get("tx_air_secs")
        ),
    ),
    CompanionSensorDescription(
        key="rx_airtime",
        name="RX Airtime",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda d: (
            (((d.get("status") or {}).get("radio") or {}).get("radio_stats") or {})
            .get("radio", {})
            .get("rx_air_secs")
        ),
    ),
    CompanionSensorDescription(
        key="direct_credits",
        name="Direct Airtime Credits",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gauge",
        value_fn=lambda d: (
            (((d.get("status") or {}).get("traffic") or {}).get("lanes") or {})
            .get("direct", {})
            .get("available_whole")
        ),
    ),
    CompanionSensorDescription(
        key="chat_credits",
        name="Chat Airtime Credits",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gauge",
        value_fn=lambda d: (
            (((d.get("status") or {}).get("traffic") or {}).get("lanes") or {})
            .get("messages", {})
            .get("available_whole")
        ),
    ),
    CompanionSensorDescription(
        key="flood_credits",
        name="Flood Airtime Credits",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gauge",
        value_fn=lambda d: (
            (((d.get("status") or {}).get("traffic") or {}).get("lanes") or {})
            .get("flood", {})
            .get("available_whole")
        ),
    ),
    CompanionSensorDescription(
        key="discovered_nodes",
        name="Discovered Nodes",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:map-marker-multiple",
        value_fn=lambda d: len((d.get("nodes_by_prefix") or {})),
    ),
)


@dataclass(frozen=True, kw_only=True)
class NodeSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any], dict[str, Any]], Any]


NODE_SENSORS: tuple[NodeSensorDescription, ...] = (
    NodeSensorDescription(
        key="snr",
        name="Last SNR",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        icon="mdi:signal-variant",
        value_fn=lambda node, _polled: node.get("last_snr"),
    ),
    NodeSensorDescription(
        key="rssi",
        name="Last RSSI",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        value_fn=lambda node, _polled: node.get("last_rssi"),
    ),
    NodeSensorDescription(
        key="last_seen",
        name="Last Seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda node, _polled: _parse_iso_dt(node.get("last_seen_at")),
    ),
    NodeSensorDescription(
        key="hops",
        name="Path Hops",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:transit-connection-variant",
        value_fn=lambda node, _polled: (
            node.get("out_path_len")
            if isinstance(node.get("out_path_len"), int) and node.get("out_path_len") >= 0
            else None
        ),
    ),
    NodeSensorDescription(
        key="remote_battery_mv",
        name="Remote Battery Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        entity_registry_enabled_default=False,
        value_fn=lambda _node, polled: (polled.get("status") or {}).get("bat"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: MeshCoreGatewayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        MeshCoreCompanionSensor(coordinator, desc) for desc in COMPANION_SENSORS
    ]

    for prefix in coordinator.tracked_node_prefixes():
        if coordinator.get_node_by_prefix(prefix) is None:
            continue
        for desc in NODE_SENSORS:
            entities.append(MeshCoreNodeSensor(coordinator, prefix, desc))

    async_add_entities(entities)


class MeshCoreCompanionSensor(
    CoordinatorEntity[MeshCoreGatewayCoordinator], SensorEntity
):
    """Companion radio telemetry sensor."""

    _attr_has_entity_name = True
    entity_description: CompanionSensorDescription

    def __init__(
        self,
        coordinator: MeshCoreGatewayCoordinator,
        description: CompanionSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.companion_identifier}_{description.key}"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})


class MeshCoreNodeSensor(
    CoordinatorEntity[MeshCoreGatewayCoordinator], SensorEntity
):
    """Telemetry sensor for a tracked remote MeshCore node or repeater."""

    _attr_has_entity_name = True
    entity_description: NodeSensorDescription

    def __init__(
        self,
        coordinator: MeshCoreGatewayCoordinator,
        prefix: str,
        description: NodeSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._prefix = prefix
        self.entity_description = description
        self._attr_unique_id = f"node_{prefix}_{description.key}"

    @property
    def device_info(self):
        node = self.coordinator.get_node_by_prefix(self._prefix) or {"pubkey_prefix": self._prefix}
        return self.coordinator.node_device_info(node)

    @property
    def native_value(self) -> Any:
        node = self.coordinator.get_node_by_prefix(self._prefix)
        if not node:
            return None
        polled = ((self.coordinator.data or {}).get("polled_status") or {}).get(self._prefix) or {}
        return self.entity_description.value_fn(node, polled)
