"""Binary sensor platform for MeshCore Gateway."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    async_add_entities([MeshCoreConnectedBinarySensor(coordinator)])


class MeshCoreConnectedBinarySensor(
    CoordinatorEntity[MeshCoreGatewayCoordinator], BinarySensorEntity
):
    """Represents whether the companion radio is currently connected."""

    _attr_has_entity_name = True
    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: MeshCoreGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.companion_identifier}_connected"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    @property
    def is_on(self) -> bool:
        radio = (self.coordinator.data or {}).get("status", {}).get("radio") or {}
        return bool(radio.get("connected"))

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        radio = (self.coordinator.data or {}).get("status", {}).get("radio") or {}
        self_info = radio.get("self_info") or {}
        return {
            "mode": radio.get("mode"),
            "endpoint": radio.get("endpoint"),
            "radio_freq": self_info.get("radio_freq"),
            "radio_bw": self_info.get("radio_bw"),
            "radio_sf": self_info.get("radio_sf"),
            "radio_cr": self_info.get("radio_cr"),
            "tx_power": self_info.get("tx_power"),
            "last_error": radio.get("last_error"),
        }
