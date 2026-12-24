"""Notify entity platform for MeshCore Gateway roles and clients."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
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
    entities: list[NotifyEntity] = []

    for role in (coordinator.data or {}).get("roles") or []:
        rname = str(role.get("name") or "").strip()
        if rname:
            entities.append(MeshCoreRoleNotifyEntity(coordinator, rname))

    for client in (coordinator.data or {}).get("clients") or []:
        if not client.get("enabled"):
            continue
        pub = str(client.get("public_key") or "").strip()
        cname = str(client.get("name") or pub[:12]).strip()
        if pub:
            entities.append(MeshCoreClientNotifyEntity(coordinator, cname, pub))

    async_add_entities(entities)


class MeshCoreRoleNotifyEntity(
    CoordinatorEntity[MeshCoreGatewayCoordinator], NotifyEntity
):
    """Send LoRa alerts to every enabled client in a MeshCore role."""

    _attr_has_entity_name = True
    _attr_supported_features = NotifyEntityFeature.TITLE
    _attr_icon = "mdi:message-alert"

    def __init__(self, coordinator: MeshCoreGatewayCoordinator, role_name: str) -> None:
        super().__init__(coordinator)
        self._role_name = role_name
        self._attr_name = f"Notify Role {role_name}"
        self._attr_unique_id = f"{coordinator.companion_identifier}_notify_role_{role_name.lower()}"

    @property
    def device_info(self):
        return self.coordinator.companion_device_info

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        await self.coordinator.api.send_alert(message, title=title, role=self._role_name)


class MeshCoreClientNotifyEntity(
    CoordinatorEntity[MeshCoreGatewayCoordinator], NotifyEntity
):
    """Send a direct LoRa message to a specific allowed MeshCore client."""

    _attr_has_entity_name = True
    _attr_supported_features = NotifyEntityFeature.TITLE
    _attr_icon = "mdi:message-text"

    def __init__(
        self,
        coordinator: MeshCoreGatewayCoordinator,
        client_name: str,
        public_key: str,
    ) -> None:
        super().__init__(coordinator)
        self._public_key = public_key
        self._prefix = public_key[:12].lower()
        self._attr_name = f"Notify {client_name}"
        self._attr_unique_id = f"{coordinator.companion_identifier}_notify_client_{self._prefix}"

    @property
    def device_info(self):
        node = self.coordinator.get_node_by_prefix(self._prefix)
        if node:
            return self.coordinator.node_device_info(node)
        return self.coordinator.companion_device_info

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        text = f"[{title}] {message}" if title else message
        await self.coordinator.api.send_message(self._public_key, text)
