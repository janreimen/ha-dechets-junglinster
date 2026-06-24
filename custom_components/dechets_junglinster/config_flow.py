"""Config flow for ha-dechets-junglinster."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_PDF_URL,
    CONF_REFRESH_INTERVAL_HOURS,
    DEFAULT_PDF_URL,
    DEFAULT_REFRESH_INTERVAL_HOURS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PDF_URL, default=DEFAULT_PDF_URL): str,
        vol.Optional(
            CONF_REFRESH_INTERVAL_HOURS,
            default=DEFAULT_REFRESH_INTERVAL_HOURS,
        ): vol.All(vol.Coerce(int), vol.Range(min=1, max=168)),
    }
)


class DeChetsJunglinsterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Déchets Junglinster."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            pdf_url: str = user_input[CONF_PDF_URL].strip()

            if not pdf_url.startswith("http"):
                errors[CONF_PDF_URL] = "invalid_url"
            elif not pdf_url.lower().endswith(".pdf"):
                errors[CONF_PDF_URL] = "not_a_pdf"
            else:
                # Quick reachability check (non-blocking)
                try:
                    import requests

                    resp = await self.hass.async_add_executor_job(
                        lambda: requests.head(pdf_url, timeout=10, allow_redirects=True)
                    )
                    if resp.status_code >= 400:
                        errors[CONF_PDF_URL] = "pdf_unreachable"
                except Exception:  # noqa: BLE001
                    errors[CONF_PDF_URL] = "pdf_unreachable"

            if not errors:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Déchets Junglinster",
                    data={
                        CONF_PDF_URL: pdf_url,
                        CONF_REFRESH_INTERVAL_HOURS: user_input[
                            CONF_REFRESH_INTERVAL_HOURS
                        ],
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DeChetsJunglinsterOptionsFlow:
        """Return the options flow."""
        return DeChetsJunglinsterOptionsFlow(config_entry)


class DeChetsJunglinsterOptionsFlow(config_entries.OptionsFlow):
    """Options flow to update PDF URL / refresh interval after initial setup."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PDF_URL,
                    default=self._config_entry.data.get(CONF_PDF_URL, DEFAULT_PDF_URL),
                ): str,
                vol.Optional(
                    CONF_REFRESH_INTERVAL_HOURS,
                    default=self._config_entry.data.get(
                        CONF_REFRESH_INTERVAL_HOURS, DEFAULT_REFRESH_INTERVAL_HOURS
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=168)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
