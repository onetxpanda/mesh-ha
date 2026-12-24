"""Config and options flows for MeshCore Gateway."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import MeshCoreGatewayApi, MeshCoreGatewayApiError
from .const import (
    CONF_ALERT_TOKEN,
    CONF_FIRE_RF_EVENTS,
    CONF_TRACKED_NODES,
    CONF_URL,
    DEFAULT_URL,
    DOMAIN,
)


class MeshCoreGatewayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for MeshCore Gateway."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            url = str(user_input[CONF_URL]).strip().rstrip("/")
            token = str(user_input.get(CONF_ALERT_TOKEN) or "").strip()
            api = MeshCoreGatewayApi(async_get_clientsession(self.hass), url, token)
            try:
                status = await api.get_status()
            except MeshCoreGatewayApiError:
                errors["base"] = "cannot_connect"
            except Exception:
                errors["base"] = "unknown"
            else:
                self_info = (status.get("radio") or {}).get("self_info") or {}
                unique_id = str(self_info.get("pubkey_prefix") or url).lower()
                title = str(self_info.get("name") or "MeshCore Gateway")
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=title,
                    data={CONF_URL: url, CONF_ALERT_TOKEN: token},
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default=DEFAULT_URL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
                vol.Optional(CONF_ALERT_TOKEN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MeshCoreGatewayOptionsFlow(config_entry)


class MeshCoreGatewayOptionsFlow(OptionsFlow):
    """Configure tracked nodes/repeaters and event forwarding."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        url = str(self._config_entry.data.get(CONF_URL) or DEFAULT_URL)
        token = str(self._config_entry.data.get(CONF_ALERT_TOKEN) or "")
        api = MeshCoreGatewayApi(async_get_clientsession(self.hass), url, token)

        node_options: list[SelectOptionDict] = []
        try:
            map_state = await api.get_map_nodes()
            nodes = list(map_state.get("nodes") or [])
            nodes.sort(
                key=lambda n: (
                    not bool(n.get("is_contact")),
                    str(n.get("name") or "").lower(),
                )
            )
            for n in nodes[:250]:
                pref = str(n.get("pubkey_prefix") or str(n.get("public_key") or "")[:12]).lower()
                if not pref:
                    continue
                name = str(n.get("name") or pref)
                ntype = str(n.get("node_type_name") or "node")
                node_options.append(SelectOptionDict(value=pref, label=f"{name} ({ntype} · {pref[:6]})"))
        except Exception:
            pass

        current_nodes = list(self._config_entry.options.get(CONF_TRACKED_NODES) or [])
        existing_vals = {o["value"] for o in node_options}
        for pref in current_nodes:
            if pref not in existing_vals:
                node_options.append(SelectOptionDict(value=pref, label=pref))

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_TRACKED_NODES,
                    default=current_nodes,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=node_options,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_FIRE_RF_EVENTS,
                    default=bool(self._config_entry.options.get(CONF_FIRE_RF_EVENTS, False)),
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
