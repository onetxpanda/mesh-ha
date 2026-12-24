"""Button platform for MeshCore Gateway actions."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    entities: list[ButtonEntity] = [
        MeshCoreSyncClockButton(coordinator),
        MeshCoreZeroHopAdvertButton(coordinator),
        MeshCoreRebootRadioButton(coordinator),
    ]

    for prefix in coordinator.tracked_node_prefixes():
        node = coordinator.get_node_by_prefix(prefix)
        if node and node.get("node_type") in (2, 3):
            entities.append(MeshCorePollStatusButton(coordinator, prefix))
            entities.append(MeshCorePollTelemetryButton(coordinator, prefix))

    async_add_entities(entities)


class MeshCoreSyncClockButton(
    CoordinatorEntity[MeshCoreGatewayCoordinator], ButtonEntity
):
    """Sync companion radio clock."""

    _attr_has_entity_name = True
    _attr_name = "Sync Clock"
    _attr_icon = "mdi:clock-sync"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.companion_identifier}_sync_clock"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    async def async_press(self) -> None:
        await self.coordinator.api.sync_clock()


class MeshCoreZeroHopAdvertButton(
    CoordinatorEntity[MeshCoreGatewayCoordinator], ButtonEntity
):
    """Send a local zero-hop advert from the companion radio."""

    _attr_has_entity_name = True
    _attr_name = "Send Zero-Hop Advert"
    _attr_icon = "mdi:radio-tower"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.companion_identifier}_zero_hop_advert"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    async def async_press(self) -> None:
        await self.coordinator.api.send_advert(flood=False)


class MeshCoreRebootRadioButton(
    CoordinatorEntity[MeshCoreGatewayCoordinator], ButtonEntity
):
    """Reboot the companion radio (applies flash changes such as BLE PIN)."""

    _attr_has_entity_name = True
    _attr_name = "Reboot Radio"
    _attr_icon = "mdi:restart"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.companion_identifier}_reboot_radio"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    async def async_press(self) -> None:
        await self.coordinator.api.reboot_radio()


class MeshCorePollStatusButton(
    CoordinatorEntity[MeshCoreGatewayCoordinator], ButtonEntity
):
    """Poll remote status from a tracked repeater or room server."""

    _attr_has_entity_name = True
    _attr_name = "Poll Status"
    _attr_icon = "mdi:pulse"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator, prefix: str) -> None:
        super().__init__(coordinator)
        self._prefix = prefix
        self._attr_unique_id = f"node_{prefix}_poll_status"

    @property
    def device_info(self):
        node = self.coordinator.get_node_by_prefix(self._prefix) or {"pubkey_prefix": self._prefix}
        return self.coordinator.node_device_info(node)

    async def async_press(self) -> None:
        res = await self.coordinator.api.request_status(self._prefix)
        self.coordinator.record_polled_status(self._prefix, res)


class MeshCorePollTelemetryButton(
    CoordinatorEntity[MeshCoreGatewayCoordinator], ButtonEntity
):
    """Poll remote telemetry from a tracked repeater or room server."""

    _attr_has_entity_name = True
    _attr_name = "Poll Telemetry"
    _attr_icon = "mdi:thermometer"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator, prefix: str) -> None:
        super().__init__(coordinator)
        self._prefix = prefix
        self._attr_unique_id = f"node_{prefix}_poll_telemetry"

    @property
    def device_info(self):
        node = self.coordinator.get_node_by_prefix(self._prefix) or {"pubkey_prefix": self._prefix}
        return self.coordinator.node_device_info(node)

    async def async_press(self) -> None:
        res = await self.coordinator.api.request_telemetry(self._prefix)
        self.coordinator.record_polled_telemetry(self._prefix, res)
