"""Device tracker platform for GPS-enabled MeshCore nodes."""

from __future__ import annotations

from homeassistant.components.device_tracker import SourceType
from homeassistant.components.device_tracker.config_entry import TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MeshCoreGatewayCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: MeshCoreGatewayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[TrackerEntity] = [MeshCoreCompanionTracker(coordinator)]

    for prefix in coordinator.tracked_node_prefixes():
        node = coordinator.get_node_by_prefix(prefix)
        if node and node.get("has_location"):
            entities.append(MeshCoreNodeTracker(coordinator, prefix))

    async_add_entities(entities)


class MeshCoreCompanionTracker(
    CoordinatorEntity[MeshCoreGatewayCoordinator], TrackerEntity
):
    """GPS tracker for the local companion radio."""

    _attr_has_entity_name = True
    _attr_name = "Location"
    _attr_source_type = SourceType.GPS

    def __init__(self, coordinator: MeshCoreGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.companion_identifier}_location"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    @property
    def latitude(self) -> float | None:
        si = ((self.coordinator.data or {}).get("status") or {}).get("radio", {}).get("self_info") or {}
        lat = si.get("adv_lat")
        lon = si.get("adv_lon")
        if lat in (None, 0, 0.0) and lon in (None, 0, 0.0):
            return None
        return float(lat) if lat is not None else None

    @property
    def longitude(self) -> float | None:
        si = ((self.coordinator.data or {}).get("status") or {}).get("radio", {}).get("self_info") or {}
        lat = si.get("adv_lat")
        lon = si.get("adv_lon")
        if lat in (None, 0, 0.0) and lon in (None, 0, 0.0):
            return None
        return float(lon) if lon is not None else None


class MeshCoreNodeTracker(
    CoordinatorEntity[MeshCoreGatewayCoordinator], TrackerEntity
):
    """GPS tracker for a tracked remote MeshCore node."""

    _attr_has_entity_name = True
    _attr_name = "Location"
    _attr_source_type = SourceType.GPS

    def __init__(self, coordinator: MeshCoreGatewayCoordinator, prefix: str) -> None:
        super().__init__(coordinator)
        self._prefix = prefix
        self._attr_unique_id = f"node_{prefix}_location"

    @property
    def device_info(self):
        node = self.coordinator.get_node_by_prefix(self._prefix) or {"pubkey_prefix": self._prefix}
        return self.coordinator.node_device_info(node)

    @property
    def latitude(self) -> float | None:
        node = self.coordinator.get_node_by_prefix(self._prefix)
        if not node or not node.get("has_location"):
            return None
        return float(node["lat"]) if node.get("lat") is not None else None

    @property
    def longitude(self) -> float | None:
        node = self.coordinator.get_node_by_prefix(self._prefix)
        if not node or not node.get("has_location"):
            return None
        return float(node["lon"]) if node.get("lon") is not None else None
