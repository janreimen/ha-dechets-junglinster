"""
ha-dechets-junglinster – Home Assistant custom integration.

Downloads the Junglinster commune waste collection PDF, parses it, and
produces a .ics file served via a local HTTP endpoint for the ical_sensor
(homeassistant-ical-sensor) integration.

Setup flow:
  1. User configures the PDF URL and optional settings via config flow.
  2. On startup (and every SCAN_INTERVAL hours), the coordinator downloads
     the PDF, parses it, regenerates the ICS, and writes it to
     <config_dir>/www/dechets_junglinster.ics
  3. The user adds an ical_sensor pointing to:
         http://homeassistant.local:8123/local/dechets_junglinster.ics
"""

from __future__ import annotations

import logging
import os
from datetime import timedelta
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_PDF_URL,
    CONF_REFRESH_INTERVAL_HOURS,
    DEFAULT_REFRESH_INTERVAL_HOURS,
    DOMAIN,
    ICS_FILENAME,
)
from .ics_builder import write_ics
from .pdf_parser import download_pdf, parse_calendar_pdf

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HA integration entry points
# ---------------------------------------------------------------------------


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up dechets_junglinster from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    coordinator = DeChetsJunglinsterCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    # No platforms (sensor) needed: the ICS file is consumed directly by ical_sensor.
    # We do expose a service to force-refresh if needed.
    _register_services(hass, coordinator)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True


# ---------------------------------------------------------------------------
# Coordinator
# ---------------------------------------------------------------------------


class DeChetsJunglinsterCoordinator(DataUpdateCoordinator):
    """Manages periodic PDF download → ICS generation."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._entry = entry
        self._pdf_url: str = entry.data[CONF_PDF_URL]
        interval_hours: int = entry.data.get(
            CONF_REFRESH_INTERVAL_HOURS, DEFAULT_REFRESH_INTERVAL_HOURS
        )
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(hours=interval_hours),
        )

    # ------------------------------------------------------------------
    # ICS output path
    # ------------------------------------------------------------------

    @property
    def ics_path(self) -> Path:
        """Absolute path to the generated ICS file inside /config/www/."""
        www_dir = Path(self.hass.config.config_dir) / "www"
        www_dir.mkdir(parents=True, exist_ok=True)
        return www_dir / ICS_FILENAME

    @property
    def ics_url(self) -> str:
        """Local HA URL for the ICS file (for display in the UI)."""
        return f"/local/{ICS_FILENAME}"

    # ------------------------------------------------------------------
    # Update logic
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> dict:
        """Download PDF → parse → write ICS. Returns summary dict."""
        try:
            pdf_path = await self.hass.async_add_executor_job(
                download_pdf, self._pdf_url
            )
            events = await self.hass.async_add_executor_job(
                parse_calendar_pdf, pdf_path
            )
            if not events:
                raise UpdateFailed(
                    "No collection events found in the PDF. "
                    "The PDF layout may have changed — check the parser."
                )

            await self.hass.async_add_executor_job(
                write_ics, events, str(self.ics_path)
            )

            # Clean up temp PDF
            try:
                os.unlink(pdf_path)
            except OSError:
                pass

            _LOGGER.info(
                "ICS updated: %d events → %s", len(events), self.ics_path
            )

            # Summarise by type for the coordinator data dict
            by_type: dict[str, int] = {}
            for ev in events:
                by_type[ev.collection_type] = by_type.get(ev.collection_type, 0) + 1

            return {
                "event_count": len(events),
                "by_type": by_type,
                "ics_path": str(self.ics_path),
                "ics_url": self.ics_url,
                "pdf_url": self._pdf_url,
            }

        except UpdateFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"Error updating dechets_junglinster: {err}") from err


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------


def _register_services(
    hass: HomeAssistant, coordinator: DeChetsJunglinsterCoordinator
) -> None:
    """Register custom HA services."""

    async def handle_refresh(call) -> None:  # noqa: ANN001
        """Service: dechets_junglinster.refresh – force immediate refresh."""
        _LOGGER.info("Manual refresh triggered via service call")
        await coordinator.async_request_refresh()

    if not hass.services.has_service(DOMAIN, "refresh"):
        hass.services.async_register(DOMAIN, "refresh", handle_refresh)
