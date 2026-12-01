"""Diagnostics for Astra Energy."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME

from .api import redact_url_credentials
from .const import (
    CONF_BROWSER_PROXY_TOKEN,
    CONF_BROWSER_PROXY_URL,
    CONF_WEB_COOKIE,
    CONF_WEB_SESSION_ID,
    DOMAIN,
)

TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    "access_token",
    "refresh_token",
    "cookie",
    "cookies",
    "session",
    "session_id",
    CONF_WEB_COOKIE,
    CONF_WEB_SESSION_ID,
    CONF_BROWSER_PROXY_TOKEN,
    "raw_meter_id",
}


def _redacted_status(status: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return a coordinator status dict with any URL credentials removed."""
    if not status:
        return status
    cleaned = dict(status)
    if "url" in cleaned:
        cleaned["url"] = redact_url_credentials(cleaned["url"])
    return cleaned


def _redacted_entry_section(entry: Any) -> dict[str, Any]:
    """Return the entry payload without credentials embedded in a URL."""
    data = dict(entry.data)
    options = dict(entry.options)
    for payload in (data, options):
        if CONF_BROWSER_PROXY_URL in payload:
            payload[CONF_BROWSER_PROXY_URL] = redact_url_credentials(
                payload[CONF_BROWSER_PROXY_URL]
            )
    return {
        "version": entry.version,
        "minor_version": entry.minor_version,
        "data": data,
        "options": options,
    }


async def async_get_config_entry_diagnostics(hass, entry) -> dict:
    """Return diagnostics with sensitive fields redacted."""
    coordinator = entry.runtime_data
    deferred_backoff_until = coordinator.deferred_backoff_until
    data = {
        "entry": _redacted_entry_section(entry),
        "setup_state": coordinator.setup_state,
        "last_update_success": coordinator.last_update_success,
        "last_error": coordinator.last_error,
        "api_status": coordinator.api_status,
        "response_class": coordinator.response_class,
        "last_successful_source": coordinator.last_successful_source,
        "last_successful_at": coordinator.last_successful_at.isoformat()
        if coordinator.last_successful_at
        else None,
        "deferred_failures": coordinator.deferred_failures,
        "deferred_backoff_until": deferred_backoff_until.isoformat()
        if deferred_backoff_until
        else None,
        "transient_failures": coordinator.transient_failures,
        "web_session_status": coordinator.web_session_status,
        "browser_proxy_status": _redacted_status(coordinator.browser_proxy_status),
        "meters": [
            {
                "meter_id": reading.meter_id,
                "raw_meter_id": reading.raw_meter_id,
                "legacy_meter_id": reading.legacy_meter_id,
                "available_channels": [
                    channel
                    for channel, value in {
                        "grid": reading.grid_kwh_total,
                        "solar": reading.solar_kwh_total,
                        "total": reading.total_kwh,
                        "raw_grid": reading.raw_grid_kwh_total,
                        "exported": reading.exported_kwh_total,
                        "grid_price": reading.grid_price_gross_eur_per_kwh,
                        "solar_price": reading.solar_price_gross_eur_per_kwh,
                        "current_month_grid": reading.current_month_grid_kwh,
                        "current_month_solar": reading.current_month_solar_kwh,
                        "current_month_total": reading.current_month_total_kwh,
                        "current_year_grid": reading.current_year_grid_kwh,
                        "current_year_solar": reading.current_year_solar_kwh,
                        "current_year_total": reading.current_year_total_kwh,
                        "autarky": reading.autarky_percent,
                        "pv_co2_savings": reading.pv_co2_savings_t,
                    }.items()
                    if value is not None
                ],
            }
            for reading in (coordinator.data or {}).values()
        ],
        "domain": DOMAIN,
    }
    return async_redact_data(data, TO_REDACT)
