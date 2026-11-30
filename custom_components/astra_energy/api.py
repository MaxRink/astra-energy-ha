"""Astra API client."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from hashlib import md5
from time import perf_counter
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from .const import (
    DAILY_INTERVAL_CONCURRENCY,
    DEFAULT_ANOMALY_REDISTRIBUTION_WINDOW,
    DEFAULT_GRID_PRICE_NET,
    DEFAULT_MAX_INTERVAL_AVERAGE_KW,
    DEFAULT_MOBILE_BASE_URLS,
    DEFAULT_MONTHLY_METRICS_CACHE_HOURS,
    DEFAULT_OVERVIEW_METRICS_CACHE_HOURS,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_SMOOTH_INTERVAL_ANOMALIES,
    DEFAULT_SMOOTHING_LOOKAROUND_DAYS,
    DEFAULT_SOLAR_PRICE_NET,
    DEFAULT_TAX_RATE,
)

if TYPE_CHECKING:
    from aiohttp import ClientSession

_LOGGER = logging.getLogger(__name__)
ASTRA_TIME_ZONE = ZoneInfo("Europe/Berlin")

# One action can mint a timestamp over an extra POST and can fall back to a
# second endpoint, so a per-request timeout alone let a single cycle spend
# minutes in the transport.  Bound a whole action, not just one request.
_ACTION_BUDGET_SECONDS = 45.0
_MIN_ATTEMPT_SECONDS = 5.0
_REQUEST_CONNECT_TIMEOUT = 10
_REQUEST_SOCK_READ_TIMEOUT = 20


def _transport_timeout(seconds: float) -> Any:
    """Return one transport timeout bounded to ``seconds``.

    Home Assistant always ships aiohttp, but this repository's test environment
    does not install it.  Fall back to the scalar total timeout that aiohttp
    also accepts so the client stays importable without the transport
    dependency.
    """
    total = max(1.0, min(float(seconds), float(DEFAULT_REQUEST_TIMEOUT)))
    try:
        from aiohttp import ClientTimeout
    except ModuleNotFoundError:  # pragma: no cover - test environment
        return total
    return ClientTimeout(
        total=total,
        connect=min(_REQUEST_CONNECT_TIMEOUT, total),
        sock_read=min(_REQUEST_SOCK_READ_TIMEOUT, total),
    )


def redact_url_credentials(value: str | None) -> str | None:
    """Return a URL without the ``user:password@`` part of its netloc.

    The browser proxy URL is user provided and may carry HTTP basic
    credentials, which must not appear in a diagnostics download.
    """
    if not isinstance(value, str) or "@" not in value:
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        # A malformed URL (an unclosed IPv6 literal, for example) must not abort
        # the diagnostics download.
        return "**REDACTED**"
    if parsed.username is None and parsed.password is None:
        return value
    netloc = parsed.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def proxy_url_error(url: str, *, enabled: bool) -> str | None:
    """Return a translation key when the browser proxy URL cannot be used."""
    if not url:
        return "proxy_url_required" if enabled else None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "proxy_url_invalid"
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "proxy_url_invalid"
    return None


_SENSITIVE_TEXT_RE = re.compile(
    r"(?ix)"
    r"""["']?(?:[a-z0-9]+_)*(?:authorization|bearer|cookie|password|passwd|secret|"""
    r"""sessionid|session_id|sid|token)["']?\s*[:=]\s*"""
    r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|"""
    r"""(?:Bearer|Basic|Token)\s+[^\s,;}']+|[^\s,;}]+)"""
)

_MAX_RETRY_AFTER_SECONDS = 300.0


def _retry_after_seconds(response: Any) -> float | None:
    """Parse a bounded Retry-After header without sleeping in the API client."""
    headers = getattr(response, "headers", {})
    value = None
    for key, header_value in getattr(headers, "items", lambda: ())():
        if str(key).lower() == "retry-after":
            value = str(header_value).strip()
            break
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            seconds = (retry_at - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, _MAX_RETRY_AFTER_SECONDS)


def _sanitize_error_text(value: Any, secrets: tuple[str, ...] = ()) -> str:
    """Return a compact error message without common credential fields."""
    text = re.sub(r"\s+", " ", str(value)).strip()
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    text = _SENSITIVE_TEXT_RE.sub("<redacted>", text)
    return text[:500]


class AstraApiError(Exception):
    """Base Astra API error."""

    def __init__(self, message: str) -> None:
        super().__init__(_sanitize_error_text(message))


class AstraAuthError(AstraApiError):
    """Authentication failed or the session expired."""


class AstraInvalidCredentialsError(AstraAuthError):
    """Astra explicitly rejected the configured credentials."""


class AstraSessionExpiredError(AstraAuthError):
    """Astra explicitly rejected an authenticated session."""


class AstraNetworkError(AstraApiError):
    """Astra could not be reached or the request failed transiently."""


class AstraHttpError(AstraApiError):
    """Astra returned an unsuccessful HTTP status."""


class AstraRateLimitError(AstraHttpError):
    """Astra asked the client to retry a transient request later."""

    def __init__(self, status: int, retry_after: float | None = None) -> None:
        super().__init__(f"Astra HTTP {status}; retry later")
        self.status = status
        self.retry_after = retry_after


class AstraProtocolError(AstraApiError):
    """Astra returned malformed or unverifiable data."""


class AstraDeferredDataError(AstraProtocolError):
    """Astra returned a transient payload that must not be imported yet."""


@dataclass(frozen=True)
class AstraMeterReading:
    """Latest normalized Astra meter reading."""

    meter_id: str
    meter_name: str
    timestamp: datetime | None
    power_w: float | None
    imported_kwh_total: float | None
    grid_kwh_total: float | None = None
    solar_kwh_total: float | None = None
    total_kwh: float | None = None
    unsmoothed_grid_kwh_total: float | None = None
    unsmoothed_solar_kwh_total: float | None = None
    unsmoothed_total_kwh: float | None = None
    raw_grid_kwh_total: float | None = None
    exported_kwh_total: float | None = None
    cost_total: float | None = None
    currency: str | None = None
    grid_price_net_eur_per_kwh: float | None = None
    grid_price_gross_eur_per_kwh: float | None = None
    solar_price_net_eur_per_kwh: float | None = None
    solar_price_gross_eur_per_kwh: float | None = None
    tax_rate: float | None = None
    grid_cost_total_gross_eur: float | None = None
    solar_cost_total_gross_eur: float | None = None
    total_cost_total_gross_eur: float | None = None
    current_month_grid_kwh: float | None = None
    current_month_solar_kwh: float | None = None
    current_month_total_kwh: float | None = None
    current_month_raw_grid_kwh: float | None = None
    current_month_grid_cost_gross_eur: float | None = None
    current_month_solar_cost_gross_eur: float | None = None
    current_month_total_cost_gross_eur: float | None = None
    current_year_grid_kwh: float | None = None
    current_year_solar_kwh: float | None = None
    current_year_total_kwh: float | None = None
    current_year_raw_grid_kwh: float | None = None
    current_year_grid_cost_gross_eur: float | None = None
    current_year_solar_cost_gross_eur: float | None = None
    current_year_total_cost_gross_eur: float | None = None
    autarky_percent: float | None = None
    pv_co2_savings_t: float | None = None
    raw_meter_id: str | None = None
    legacy_meter_id: str | None = None
    raw: dict[str, Any] | None = None


def _md5(value: str) -> str:
    """Return lowercase MD5 hex digest used by Astra's Android API."""
    return md5(value.encode()).hexdigest()


def _checksum(action: str, timestamp: str) -> str:
    """Return Astra request checksum."""
    return _md5(f"SNAFU{action}{timestamp}")


def _looks_like_md5(value: str) -> bool:
    """Return whether a value can be an Astra response checksum."""
    return len(value) == 32 and all(char in "0123456789abcdefABCDEF" for char in value)


def _response_shape(text: str) -> str:
    """Return a safe, compact response shape for protocol errors."""
    stripped = text.lstrip()
    lower = stripped[:256].casefold()
    if lower.startswith(("<!doctype html", "<html")) or "<html" in lower:
        return "HTML"
    if lower.startswith(("{", "[")):
        return "JSON"
    return "plain text"


def _safe_content_type(response: Any) -> str:
    """Classify a response content type without logging provider-controlled text."""
    headers = getattr(response, "headers", None)
    value = str(headers.get("Content-Type") or "").casefold() if headers else ""
    if "json" in value:
        return "json"
    if "html" in value:
        return "html"
    if value.startswith("text/"):
        return "text"
    if value:
        return "other"
    return "unknown"


def _auth_status(value: Any) -> bool | None:
    """Return the explicit authentication status in a provider response."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"1", "true", "yes", "ok", "success"}:
            return True
        if normalized in {"0", "false", "no", "failed", "failure", "invalid"}:
            return False
    return None


def _response_reason(
    data: dict[str, Any], default: str, secrets: tuple[str, ...] = ()
) -> str:
    """Return a useful provider reason without copying arbitrary response data."""
    for key in (
        "error",
        "error_message",
        "message",
        "msg",
        "reason",
        "detail",
        "status",
    ):
        value = data.get(key)
        if isinstance(value, str):
            reason = _sanitize_error_text(value, secrets)
            if reason:
                return reason
    return default


def _is_auth_rejection(data: dict[str, Any]) -> bool:
    """Return whether a response explicitly describes an authentication failure."""
    status = _auth_status(data.get("auth"))
    if status is False:
        return True
    if status is True:
        return False
    reason = _response_reason(data, "").casefold()
    return any(
        marker in reason
        for marker in (
            "authentication failed",
            "invalid credential",
            "invalid password",
            "login failed",
            "unauthorized",
            "wrong password",
            "zugangsdaten",
            "passwort",
        )
    )


def _checksum_verified_body(text: str) -> str:
    """Return response body after validating Astra's trailing MD5 checksum."""
    shape = _response_shape(text)
    if shape == "JSON":
        try:
            json.loads(text)
        except json.JSONDecodeError:
            pass
        else:
            _LOGGER.debug("Astra accepted unsuffixed JSON response")
            return text
    if len(text) < 32:
        raise AstraDeferredDataError(
            "Astra response is too short (empty or truncated provider response)"
        )
    body = text[:-32]
    checksum = text[-32:]
    if not _looks_like_md5(checksum):
        raise AstraProtocolError(
            f"Astra response is not checksum-suffixed ({shape} response)"
        )
    if _md5(body) != checksum:
        raise AstraDeferredDataError("Astra response checksum mismatch")
    return body


def _session_id(username: str, password: str) -> str:
    """Return Astra Android session id for username/password."""
    return _md5(f"{username}{_md5(password)}")


def _base_urls_from_config(base_url: str) -> list[str]:
    """Return configured mobile endpoints plus known compatible fallbacks."""
    urls: list[str] = []
    for item in re.split(r"[,;\s]+", base_url):
        item = item.strip().rstrip("/")
        if item and item not in urls:
            urls.append(item)
    for item in DEFAULT_MOBILE_BASE_URLS:
        if item not in urls:
            urls.append(item)
    return urls


def _total_or_zero(value: float | None) -> float:
    """Return a cumulative meter value or zero when Astra omitted it."""
    return value if value is not None else 0.0


def _round_or_none(value: float | None, digits: int = 6) -> float | None:
    """Round a numeric value while preserving missing data."""
    return round(value, digits) if value is not None else None


def _cost_gross(kwh: float | None, price_gross: float | None) -> float | None:
    """Return gross cost for an energy amount and price."""
    if kwh is None or price_gross is None or kwh < 0 or price_gross < 0:
        return None
    return round(kwh * price_gross, 4)


def _max_present(*values: float | None) -> float | None:
    """Return the maximum non-null provider value."""
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _accumulated_cost(
    current_total: float | None,
    previous_total: float | None,
    current_cost: float | None,
    previous_cost: float | None,
    current_price: float | None,
) -> float | None:
    """Keep lifetime cost totals stable across tariff changes.

    A provider can recompute a lifetime cost at the current tariff even when
    the lifetime energy counter did not advance.  That is a repricing of old
    consumption, not new cost.  Only a verified positive cumulative-energy
    delta is charged at the currently observed tariff.  A counter reset or an
    unavailable baseline preserves the provider value and avoids inventing
    historical prices.
    """
    if previous_cost is None or previous_total is None or current_total is None:
        return current_cost
    delta = current_total - previous_total
    if delta <= 0 or current_price is None or current_price < 0:
        return previous_cost
    return round(previous_cost + (delta * current_price), 4)


def _reading_with_lifetime_cost_context(
    reading: AstraMeterReading,
    previous: AstraMeterReading | None,
) -> AstraMeterReading:
    """Accumulate lifetime costs from verified energy deltas only."""
    if previous is None:
        return reading
    grid = _grid_total(reading)
    previous_grid = _grid_total(previous)
    grid_cost = _accumulated_cost(
        grid,
        previous_grid,
        reading.grid_cost_total_gross_eur,
        previous.grid_cost_total_gross_eur,
        reading.grid_price_gross_eur_per_kwh,
    )
    solar_cost = _accumulated_cost(
        reading.solar_kwh_total,
        previous.solar_kwh_total,
        reading.solar_cost_total_gross_eur,
        previous.solar_cost_total_gross_eur,
        reading.solar_price_gross_eur_per_kwh,
    )
    total_cost = (
        round((grid_cost or 0.0) + (solar_cost or 0.0), 4)
        if grid_cost is not None or solar_cost is not None
        else reading.total_cost_total_gross_eur
    )
    return replace(
        reading,
        grid_cost_total_gross_eur=grid_cost,
        solar_cost_total_gross_eur=solar_cost,
        total_cost_total_gross_eur=total_cost,
    )


def monotonic_reading(
    reading: AstraMeterReading,
    previous: AstraMeterReading | None,
) -> AstraMeterReading:
    """Return a cumulative reading that cannot roll back from a prior reading.

    Astra can revise grid/solar splits after first publishing a day. Home
    Assistant's Energy dashboard treats decreases in source counters as negative
    consumption, so the public cumulative counters must stay monotonic. Raw
    provider values remain visible through unsmoothed diagnostics and attributes.
    """
    # Browser/native responses can arrive out of order while the provider is
    # refreshing. A stale sample with a larger counter must not be accepted as
    # new consumption.
    if (
        previous is not None
        and reading.timestamp is not None
        and previous.timestamp is not None
        and reading.timestamp < previous.timestamp
    ):
        return previous
    grid = _max_present(
        reading.grid_kwh_total,
        reading.imported_kwh_total,
        previous.grid_kwh_total if previous else None,
        previous.imported_kwh_total if previous else None,
    )
    solar = _max_present(
        reading.solar_kwh_total,
        previous.solar_kwh_total if previous else None,
    )
    total_candidates = [
        reading.total_kwh,
        previous.total_kwh if previous else None,
    ]
    if grid is not None and solar is not None:
        total_candidates.append(grid + solar)
    total = _max_present(*total_candidates)

    if (
        grid == reading.grid_kwh_total
        and solar == reading.solar_kwh_total
        and total == reading.total_kwh
    ):
        return _reading_with_lifetime_cost_context(
            _reading_with_period_context(reading, previous), previous
        )

    repaired = replace(
        reading,
        imported_kwh_total=grid,
        grid_kwh_total=grid,
        solar_kwh_total=solar,
        total_kwh=total,
        raw={
            **(reading.raw or {}),
            "monotonic_repair": {
                "provider_grid_kwh_total": reading.grid_kwh_total,
                "provider_solar_kwh_total": reading.solar_kwh_total,
                "provider_total_kwh": reading.total_kwh,
                "previous_grid_kwh_total": previous.grid_kwh_total if previous else None,
                "previous_solar_kwh_total": previous.solar_kwh_total if previous else None,
                "previous_total_kwh": previous.total_kwh if previous else None,
            },
        },
    )
    return _reading_with_lifetime_cost_context(
        _reading_with_period_context(repaired, previous), previous
    )


def _reading_with_period_context(
    reading: AstraMeterReading,
    previous: AstraMeterReading | None,
) -> AstraMeterReading:
    """Fill omitted period summaries from a previous reading in the same period."""
    if previous is None or reading.timestamp is None or previous.timestamp is None:
        return reading

    month_values: dict[str, float | None] = {}
    year_values: dict[str, float | None] = {}
    # Astra's period summaries are based on German local calendar periods.
    # Comparing UTC fields misclassifies readings around midnight on New
    # Year's Eve (and during DST transitions), causing month/year counters to
    # inherit the wrong baseline.
    reading_local = _provider_local_timestamp(reading.timestamp)
    previous_local = _provider_local_timestamp(previous.timestamp)
    same_month = (
        reading_local.year == previous_local.year
        and reading_local.month == previous_local.month
    )
    same_year = reading_local.year == previous_local.year
    if same_month:
        month_values = _advanced_period_values(reading, previous, "current_month")
    if same_year:
        year_values = _advanced_period_values(reading, previous, "current_year")

    if not month_values and not year_values:
        return reading

    updated = replace(
        reading,
        current_month_grid_kwh=month_values.get(
            "grid", reading.current_month_grid_kwh
        ),
        current_month_solar_kwh=month_values.get(
            "solar", reading.current_month_solar_kwh
        ),
        current_month_total_kwh=month_values.get(
            "total", reading.current_month_total_kwh
        ),
        current_month_raw_grid_kwh=month_values.get(
            "raw_grid", reading.current_month_raw_grid_kwh
        ),
        current_year_grid_kwh=year_values.get("grid", reading.current_year_grid_kwh),
        current_year_solar_kwh=year_values.get("solar", reading.current_year_solar_kwh),
        current_year_total_kwh=year_values.get("total", reading.current_year_total_kwh),
        current_year_raw_grid_kwh=year_values.get(
            "raw_grid", reading.current_year_raw_grid_kwh
        ),
        autarky_percent=(
            reading.autarky_percent
            if reading.autarky_percent is not None or not same_year
            else previous.autarky_percent
        ),
        pv_co2_savings_t=(
            reading.pv_co2_savings_t
            if reading.pv_co2_savings_t is not None or not same_year
            else previous.pv_co2_savings_t
        ),
        raw={
            **(reading.raw or {}),
            "period_context_repair": {
                "previous_timestamp": previous.timestamp.isoformat(),
                "same_month": same_month,
                "same_year": same_year,
            },
        },
    )
    return _reading_with_period_costs(updated)


def _advanced_period_values(
    reading: AstraMeterReading,
    previous: AstraMeterReading,
    prefix: str,
) -> dict[str, float | None]:
    """Return period values advanced by the cumulative delta when missing."""
    values: dict[str, float | None] = {}
    for key, current, previous_total, previous_period in (
        (
            "grid",
            _grid_total(reading),
            _grid_total(previous),
            getattr(previous, f"{prefix}_grid_kwh"),
        ),
        (
            "solar",
            reading.solar_kwh_total,
            previous.solar_kwh_total,
            getattr(previous, f"{prefix}_solar_kwh"),
        ),
        (
            "total",
            reading.total_kwh,
            previous.total_kwh,
            getattr(previous, f"{prefix}_total_kwh"),
        ),
        (
            "raw_grid",
            reading.raw_grid_kwh_total,
            previous.raw_grid_kwh_total,
            getattr(previous, f"{prefix}_raw_grid_kwh"),
        ),
    ):
        if getattr(reading, f"{prefix}_{key}_kwh") is not None or previous_period is None:
            continue
        delta = _nonnegative_delta(current, previous_total)
        values[key] = _round_or_none(previous_period + (delta or 0.0))
    return values


def _grid_total(reading: AstraMeterReading) -> float | None:
    """Return the preferred grid/import cumulative total."""
    return (
        reading.grid_kwh_total
        if reading.grid_kwh_total is not None
        else reading.imported_kwh_total
    )


def _nonnegative_delta(current: float | None, previous: float | None) -> float | None:
    """Return a non-negative cumulative delta when both values are known."""
    if current is None or previous is None:
        return None
    return max(current - previous, 0.0)


def _reading_with_period_costs(reading: AstraMeterReading) -> AstraMeterReading:
    """Recalculate current month/year costs after period repair."""
    month_grid_cost = _cost_gross(
        reading.current_month_grid_kwh,
        reading.grid_price_gross_eur_per_kwh,
    )
    month_solar_cost = _cost_gross(
        reading.current_month_solar_kwh,
        reading.solar_price_gross_eur_per_kwh,
    )
    year_grid_cost = _cost_gross(
        reading.current_year_grid_kwh,
        reading.grid_price_gross_eur_per_kwh,
    )
    year_solar_cost = _cost_gross(
        reading.current_year_solar_kwh,
        reading.solar_price_gross_eur_per_kwh,
    )
    return replace(
        reading,
        current_month_grid_cost_gross_eur=(
            month_grid_cost
            if reading.current_month_grid_cost_gross_eur is None
            else reading.current_month_grid_cost_gross_eur
        ),
        current_month_solar_cost_gross_eur=(
            month_solar_cost
            if reading.current_month_solar_cost_gross_eur is None
            else reading.current_month_solar_cost_gross_eur
        ),
        current_month_total_cost_gross_eur=(
            _sum_present_costs(month_grid_cost, month_solar_cost)
            if reading.current_month_total_cost_gross_eur is None
            else reading.current_month_total_cost_gross_eur
        ),
        current_year_grid_cost_gross_eur=(
            year_grid_cost
            if reading.current_year_grid_cost_gross_eur is None
            else reading.current_year_grid_cost_gross_eur
        ),
        current_year_solar_cost_gross_eur=(
            year_solar_cost
            if reading.current_year_solar_cost_gross_eur is None
            else reading.current_year_solar_cost_gross_eur
        ),
        current_year_total_cost_gross_eur=(
            _sum_present_costs(year_grid_cost, year_solar_cost)
            if reading.current_year_total_cost_gross_eur is None
            else reading.current_year_total_cost_gross_eur
        ),
    )


def _sum_present_costs(*values: float | None) -> float | None:
    """Return a rounded sum when at least one cost is present."""
    present = [value for value in values if value is not None]
    if not present:
        return None
    return _round_or_none(sum(present), 4)


def _parse_number(value: Any) -> float | None:
    """Parse German/English number strings into floats."""
    if value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"[^0-9,.\-]", "", text)
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _parse_datetime(value: Any) -> datetime | None:
    """Parse common Astra date strings."""
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=ASTRA_TIME_ZONE).astimezone(UTC)
        except ValueError:
            continue
    return None


def _normalize_identifier(value: Any) -> str | None:
    """Return a Home Assistant-safe identifier value."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return re.sub(r"[^A-Za-z0-9_.:-]+", "_", text).strip("_") or None


def _raw_meter_id_from_row(row: dict[str, Any]) -> str | None:
    """Extract the raw Astra meter identifier when the API exposes one."""
    preferred_keys = (
        "meter_id",
        "meterId",
        "zaehler_id",
        "zaehlerId",
        "zähler_id",
        "zaehlernummer",
        "zählernummer",
        "zaehler_nr",
        "zähler_nr",
        "serial",
        "serial_number",
        "geraet",
        "gerät",
        "device",
        "prnr",
        "prnr1",
        "id",
        "mtr_id",
        "mtrid",
    )
    for key in preferred_keys:
        raw_id = _normalize_identifier(row.get(key))
        if raw_id:
            return raw_id
    label = str(row.get("v01") or "").strip()
    if re.search(r"\d", label) and not re.search(r"\s", label):
        return _normalize_identifier(label)
    return None


def _derived_meter_id(*parts: str) -> str:
    """Return a stable fallback meter id when Astra omits a raw id."""
    return f"derived_{_md5('|'.join(parts))[:16]}"


def _raw_payload_without_ids(row: dict[str, Any]) -> dict[str, Any]:
    """Return row data with sensitive/high-cardinality identifiers removed."""
    return {
        key: value
        for key, value in row.items()
        if key.lower()
        not in {
            "id",
            "meter_id",
            "meterid",
            "zaehler_id",
            "zähler_id",
            "zaehlernummer",
            "zählernummer",
            "serial",
            "serial_number",
            "prnr",
            "prnr1",
            "mtr_id",
            "mtrid",
        }
    }


def _meter_channel_kind(meter_name: str, medium: str, account: str) -> str:
    """Classify one Astra meter row as total, grid, solar/object, or generic."""
    text = f"{meter_name} {medium} {account}".casefold()
    if "netzbezug" in text or "netzstrom" in text or " t1" in text or "zt1" in text:
        return "grid"
    if (
        "objektbezug" in text
        or "objektstrom" in text
        or "pv" in text
        or " t2" in text
        or "zt2" in text
    ):
        return "solar"
    if "vgb" in text or ("strom" in text and "netz" not in text and "objekt" not in text):
        return "total"
    return "generic"


def _reading_from_channel(channel: dict[str, Any]) -> AstraMeterReading:
    """Build a reading from one ungrouped channel row."""
    meter_id = channel["raw_meter_id"] or channel["legacy_meter_id"]
    total = channel["total"]
    return AstraMeterReading(
        meter_id=meter_id,
        meter_name=channel["meter_name"],
        timestamp=channel["timestamp"],
        power_w=None,
        imported_kwh_total=total,
        grid_kwh_total=total,
        total_kwh=total,
        unsmoothed_grid_kwh_total=total,
        unsmoothed_total_kwh=total,
        raw_meter_id=channel["raw_meter_id"],
        legacy_meter_id=channel["legacy_meter_id"],
        raw={
            "action": "get_mtr_lzs",
            "unit": channel["unit"],
            "interval_consumption": channel["interval_consumption"],
            "medium": channel["medium"],
            "account": channel["account"],
            "row": channel["row"],
        },
    )


def _combined_reading_from_channels(channels: list[dict[str, Any]]) -> AstraMeterReading:
    """Build one logical meter reading from Astra's total/grid/PV rows."""
    total_channel = _first_channel(channels, "total") or channels[0]
    grid_channel = _first_channel(channels, "grid")
    solar_channel = _first_channel(channels, "solar")
    timestamps = [channel["timestamp"] for channel in channels if channel["timestamp"]]
    raw_meter_id = total_channel["raw_meter_id"]
    legacy_meter_id = _derived_meter_id(
        total_channel["meter_name"],
        total_channel["medium"],
        total_channel["account"],
    )
    meter_id = raw_meter_id or legacy_meter_id
    solar_total = solar_channel["total"] if solar_channel else None
    total_kwh = total_channel["total"]
    raw_grid_total = grid_channel["total"] if grid_channel else None
    grid_total = (
        max(total_kwh - solar_total, 0.0)
        if solar_total is not None
        else raw_grid_total if raw_grid_total is not None else total_kwh
    )
    return AstraMeterReading(
        meter_id=meter_id,
        meter_name=total_channel["meter_name"],
        timestamp=max(timestamps) if timestamps else None,
        power_w=None,
        imported_kwh_total=grid_total,
        grid_kwh_total=grid_total,
        solar_kwh_total=solar_total,
        total_kwh=total_kwh,
        unsmoothed_grid_kwh_total=grid_total,
        unsmoothed_solar_kwh_total=solar_total,
        unsmoothed_total_kwh=total_kwh,
        raw_grid_kwh_total=raw_grid_total,
        raw_meter_id=raw_meter_id,
        legacy_meter_id=legacy_meter_id,
        raw={
            "action": "get_mtr_lzs",
            "grid_source": "derived_total_minus_solar"
            if solar_total is not None
            else "raw_grid_or_total",
            "raw_grid_kwh_total": raw_grid_total,
            "channels": {
                channel["kind"]: {
                    "raw_meter_id": channel["raw_meter_id"],
                    "legacy_meter_id": channel["legacy_meter_id"],
                    "meter_name": channel["meter_name"],
                    "medium": channel["medium"],
                    "account": channel["account"],
                    "unit": channel["unit"],
                    "interval_consumption": channel["interval_consumption"],
                    "row": channel["row"],
                }
                for channel in channels
            },
        },
    )


def _first_channel(channels: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    """Return the first channel with a matching kind."""
    return next((channel for channel in channels if channel["kind"] == kind), None)


def _iter_months(start: date, end: date) -> list[tuple[int, int]]:
    """Return unique year/month pairs between two dates inclusive."""
    months: list[tuple[int, int]] = []
    year = start.year
    month = start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1
    return months


def _iter_days(start: date, end: date) -> list[date]:
    """Return dates between start and end inclusive."""
    days: list[date] = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def _first_day_of_month(value: date) -> date:
    """Return the first day of the month containing value."""
    return value.replace(day=1)


def _previous_month(value: date) -> date:
    """Return the first day of the month before value."""
    first = _first_day_of_month(value)
    if first.month == 1:
        return date(first.year - 1, 12, 1)
    return date(first.year, first.month - 1, 1)


def _provider_day_start(day: date) -> datetime:
    """Return Astra's provider-local day start converted to UTC."""
    return datetime.combine(day, time.min, tzinfo=ASTRA_TIME_ZONE).astimezone(UTC)


def _provider_local_timestamp(value: datetime) -> datetime:
    """Return a timestamp in Astra's provider-local time zone."""
    return value.astimezone(ASTRA_TIME_ZONE)


def _split_csv_text(value: Any) -> list[str]:
    """Split Astra's comma-separated label/title strings."""
    if not value or str(value).strip() == "0":
        return []
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _split_15m_series(value: Any) -> list[list[float]]:
    """Split Astra's semicolon/comma-separated 15-minute series values."""
    if not value or str(value).strip() == "0":
        return []
    result: list[list[float]] = []
    for part in str(value).split(";"):
        points = []
        for item in part.split(","):
            parsed = _parse_number(item)
            if parsed is not None:
                points.append(parsed)
        result.append(points)
    return result


def _series_value(series: dict[str, list[float]], name: str, index: int) -> float | None:
    """Return one point from a named 15-minute series."""
    values = series.get(name.casefold())
    if not values or index >= len(values):
        return None
    return values[index]


def _redistribution_weights(
    points: list[dict[str, Any]],
    indexes: list[int],
    weight_keys: tuple[str, ...],
    *,
    key: str,
    lookaround_days: int,
    exclude_weight_index: int | None = None,
    ignore_weight_indexes: set[int] | None = None,
) -> list[float]:
    """Return normalized weights for redistributing a delayed interval value."""
    ignore_weight_indexes = ignore_weight_indexes or set()
    if lookaround_days > 0:
        profile_weights = []
        for index in indexes:
            timestamp = points[index]["timestamp"]
            local_timestamp = _provider_local_timestamp(timestamp)
            bucket_weight = 0.0
            for other_index, other in enumerate(points):
                if other_index == exclude_weight_index:
                    continue
                if other_index in ignore_weight_indexes:
                    continue
                if other is points[index] or not other.get("valid", True):
                    continue
                other_local = _provider_local_timestamp(other["timestamp"])
                if abs((other_local.date() - local_timestamp.date()).days) > lookaround_days:
                    continue
                if other_local.time() == local_timestamp.time():
                    bucket_weight += max(float(other.get(key) or 0.0), 0.0)
            profile_weights.append(bucket_weight)
        if any(profile_weights):
            total = sum(profile_weights)
            return [weight / total for weight in profile_weights]
    weights = []
    for index in indexes:
        if index == exclude_weight_index or index in ignore_weight_indexes:
            weight = 0.0
        else:
            weight = sum(max(float(points[index].get(key) or 0.0), 0.0) for key in weight_keys)
        weights.append(weight)
    if not any(weights):
        if exclude_weight_index is not None and len(indexes) > 1:
            share = 1.0 / (len(indexes) - 1)
            return [0.0 if index == exclude_weight_index else share for index in indexes]
        return [1.0 / len(indexes)] * len(indexes)
    total = sum(weights)
    return [weight / total for weight in weights]


def _interval_hour_start(timestamp: datetime) -> datetime:
    """Return the recorder hour bucket for an interval-end timestamp."""
    start = timestamp.replace(minute=0, second=0, microsecond=0)
    if timestamp == start:
        return start - timedelta(hours=1)
    return start


def _redistribute_interval_spikes(
    points: list[dict[str, Any]],
    key: str,
    *,
    max_interval_kwh: float,
    smooth_anomalies: bool,
    redistribution_window: int,
    smoothing_lookaround_days: int,
    report: dict[str, int],
) -> None:
    """Redistribute implausible delayed values over preceding flat buckets."""
    weight_keys = ("solar_kwh",) if key == "total_kwh" else ("total_kwh",)
    delayed_catchup_min_kwh = max(1.0, max_interval_kwh / 4.0)
    for index, point in enumerate(points):
        value = float(point.get(key) or 0.0)
        hard_spike = value > max_interval_kwh
        if not hard_spike and (
            not smooth_anomalies or value <= delayed_catchup_min_kwh
        ):
            continue
        start = index
        while start > 0 and index - start < redistribution_window:
            previous = float(points[start - 1].get(key) or 0.0)
            if previous > 0.001:
                break
            start -= 1
        indexes = list(range(start, index + 1))
        if not hard_spike and len(indexes) < 3:
            continue
        if not smooth_anomalies or len(indexes) <= 1:
            point["valid"] = False
            point.setdefault("anomalies", []).append(f"{key}_spike")
            report[f"{key}_rejected"] = report.get(f"{key}_rejected", 0) + 1
            continue
        weights = _redistribution_weights(
            points,
            indexes,
            weight_keys,
            key=key,
            lookaround_days=smoothing_lookaround_days,
            exclude_weight_index=index if hard_spike else None,
            ignore_weight_indexes=set() if hard_spike else {index},
        )
        for target_index, weight in zip(indexes, weights, strict=False):
            points[target_index][key] = value * weight
        reason = "redistributed" if hard_spike else "catchup_redistributed"
        report[f"{key}_{reason}"] = report.get(f"{key}_{reason}", 0) + 1
        report[f"{key}_redistributed_buckets"] = (
            report.get(f"{key}_redistributed_buckets", 0) + len(indexes)
        )


def _redistribute_delayed_interval_runs(
    points: list[dict[str, Any]],
    key: str,
    *,
    max_interval_kwh: float,
    smooth_anomalies: bool,
    redistribution_window: int,
    smoothing_lookaround_days: int,
    report: dict[str, int],
) -> None:
    """Redistribute a catch-up run after a long flat interval gap."""
    if not smooth_anomalies:
        return
    weight_keys = ("solar_kwh",) if key == "total_kwh" else ("total_kwh",)
    delayed_catchup_min_kwh = max(1.0, max_interval_kwh / 4.0)
    index = 1
    while index < len(points):
        value = float(points[index].get(key) or 0.0)
        previous = float(points[index - 1].get(key) or 0.0)
        if value <= 0.001 or previous > 0.001:
            index += 1
            continue
        start = index
        while start > 0 and index - start < redistribution_window:
            earlier = float(points[start - 1].get(key) or 0.0)
            if earlier > 0.001:
                break
            start -= 1
        flat_count = index - start
        if flat_count < 8:
            index += 1
            continue
        run_end = index
        while (
            run_end + 1 < len(points)
            and run_end - index < 3
            and float(points[run_end + 1].get(key) or 0.0) > 0.001
        ):
            run_end += 1
        total = sum(float(points[target].get(key) or 0.0) for target in range(index, run_end + 1))
        if total <= delayed_catchup_min_kwh:
            index = run_end + 1
            continue
        indexes = list(range(start, run_end + 1))
        weights = _redistribution_weights(
            points,
            indexes,
            weight_keys,
            key=key,
            lookaround_days=smoothing_lookaround_days,
            ignore_weight_indexes=set(range(index, run_end + 1)),
        )
        for target_index, weight in zip(indexes, weights, strict=False):
            points[target_index][key] = total * weight
        report[f"{key}_delayed_run_redistributed"] = (
            report.get(f"{key}_delayed_run_redistributed", 0) + 1
        )
        report[f"{key}_redistributed_buckets"] = (
            report.get(f"{key}_redistributed_buckets", 0) + len(indexes)
        )
        index = run_end + 1


def _enforce_interval_split_invariants(
    points: list[dict[str, Any]],
    report: dict[str, int],
) -> None:
    """Keep sanitized interval source splits physically possible."""
    overflow = 0.0
    spare_capacity: list[tuple[int, float]] = []
    for index, point in enumerate(points):
        if not point.get("valid", True):
            continue
        total = max(float(point.get("total_kwh") or 0.0), 0.0)
        solar = max(float(point.get("solar_kwh") or 0.0), 0.0)
        point["total_kwh"] = total
        if solar > total:
            overflow += solar - total
            solar = total
            point["solar_kwh"] = solar
            report["solar_kwh_clamped_to_total"] = (
                report.get("solar_kwh_clamped_to_total", 0) + 1
            )
        capacity = max(total - solar, 0.0)
        if capacity > 0:
            spare_capacity.append((index, capacity))

    if overflow <= 0:
        return

    total_capacity = sum(capacity for _, capacity in spare_capacity)
    if total_capacity <= 0:
        report["solar_kwh_overflow_clipped"] = (
            report.get("solar_kwh_overflow_clipped", 0) + 1
        )
        return

    remaining = overflow
    for index, capacity in spare_capacity:
        share = min(capacity, overflow * capacity / total_capacity)
        if share <= 0:
            continue
        points[index]["solar_kwh"] = float(points[index].get("solar_kwh") or 0.0) + share
        remaining -= share
    report["solar_kwh_overflow_reallocated"] = (
        report.get("solar_kwh_overflow_reallocated", 0) + 1
    )
    report["solar_kwh_overflow_reallocated_buckets"] = (
        report.get("solar_kwh_overflow_reallocated_buckets", 0) + len(spare_capacity)
    )
    if remaining > 0.000001:
        report["solar_kwh_overflow_clipped"] = (
            report.get("solar_kwh_overflow_clipped", 0) + 1
        )


def _sanitize_interval_points(
    points: list[dict[str, Any]],
    *,
    max_average_kw: float = DEFAULT_MAX_INTERVAL_AVERAGE_KW,
    smooth_anomalies: bool = DEFAULT_SMOOTH_INTERVAL_ANOMALIES,
    redistribution_window: int = DEFAULT_ANOMALY_REDISTRIBUTION_WINDOW,
    smoothing_lookaround_days: int = DEFAULT_SMOOTHING_LOOKAROUND_DAYS,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Reject or smooth impossible interval values before cumulative import."""
    sanitized = [{**point} for point in sorted(points, key=lambda item: item["timestamp"])]
    report: dict[str, int] = {}
    max_interval_kwh = max_average_kw / 4.0
    for point in sanitized:
        point["valid"] = True
        for key in ("total_kwh", "solar_kwh", "raw_grid_kwh"):
            value = float(point.get(key) or 0.0)
            if value < 0:
                point[key] = None
                point["valid"] = False
                point.setdefault("anomalies", []).append(f"{key}_negative")
                report[f"{key}_negative_rejected"] = (
                    report.get(f"{key}_negative_rejected", 0) + 1
                )
        if not point["valid"]:
            for key in ("unsmoothed_total_kwh", "unsmoothed_solar_kwh", "unsmoothed_grid_kwh"):
                point[key] = 0.0
    for key in ("total_kwh", "solar_kwh"):
        _redistribute_interval_spikes(
            sanitized,
            key,
            max_interval_kwh=max_interval_kwh,
            smooth_anomalies=smooth_anomalies,
            redistribution_window=redistribution_window,
            smoothing_lookaround_days=smoothing_lookaround_days,
            report=report,
        )
        _redistribute_delayed_interval_runs(
            sanitized,
            key,
            max_interval_kwh=max_interval_kwh,
            smooth_anomalies=smooth_anomalies,
            redistribution_window=redistribution_window,
            smoothing_lookaround_days=smoothing_lookaround_days,
            report=report,
        )
    _enforce_interval_split_invariants(sanitized, report)
    for point in sanitized:
        if not point.get("valid", True):
            continue
        total = max(float(point.get("total_kwh") or 0.0), 0.0)
        solar = max(float(point.get("solar_kwh") or 0.0), 0.0)
        point["grid_kwh"] = max(total - solar, 0.0)
        if point["grid_kwh"] > max_interval_kwh:
            point["valid"] = False
            point.setdefault("anomalies", []).append("grid_kwh_spike")
            report["grid_kwh_capped"] = report.get("grid_kwh_capped", 0) + 1
    return sanitized, report


def _daily_interval_values_and_report_from_payload(
    data: dict[str, Any],
    day: date,
    *,
    max_average_kw: float = DEFAULT_MAX_INTERVAL_AVERAGE_KW,
    smooth_anomalies: bool = DEFAULT_SMOOTH_INTERVAL_ANOMALIES,
    redistribution_window: int = DEFAULT_ANOMALY_REDISTRIBUTION_WINDOW,
    smoothing_lookaround_days: int = DEFAULT_SMOOTHING_LOOKAROUND_DAYS,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse one `get_mtr_eb` daily payload into sanitized 15-minute values."""
    points, report = _daily_interval_raw_values_from_payload(data, day)
    if report:
        return points, report
    sanitized, sanitize_report = _sanitize_interval_points(
        points,
        max_average_kw=max_average_kw,
        smooth_anomalies=smooth_anomalies,
        redistribution_window=redistribution_window,
        smoothing_lookaround_days=smoothing_lookaround_days,
    )
    return sanitized, sanitize_report


def _daily_interval_raw_values_from_payload(
    data: dict[str, Any],
    day: date,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse one `get_mtr_eb` daily payload into unsanitized 15-minute values."""
    rows = data.get("data") or []
    if not rows or not isinstance(rows[0], dict):
        return [], {"empty_payload": 1}
    row = rows[0]
    labels = _split_csv_text(row.get("_lvb_lbl_14h"))
    titles = _split_csv_text(row.get("_lvb_ttl"))
    series_values = _split_15m_series(row.get("_lvb_vll_14h"))
    if not labels or not titles or not series_values:
        return [], {"empty_series": 1}
    series = {
        title.casefold(): values for title, values in zip(titles, series_values, strict=False)
    }
    points: list[dict[str, Any]] = []
    day_start = _provider_day_start(day)
    for index, label in enumerate(labels):
        timestamp = day_start + timedelta(minutes=15 * (index + 1))
        total = _series_value(series, "Gesamtbezug", index) or 0.0
        pv = _series_value(series, "PV-Bezug", index)
        solar = (pv if pv is not None else _series_value(series, "Objektbezug", index)) or 0.0
        raw_grid = _series_value(series, "Netzbezug", index)
        battery = _series_value(series, "Batterie-Bezug", index) or 0.0
        points.append(
            {
                "timestamp": timestamp,
                "label": label,
                "total_kwh": total,
                "solar_kwh": solar,
                "grid_kwh": max(total - solar, 0.0),
                "unsmoothed_total_kwh": total,
                "unsmoothed_solar_kwh": solar,
                "unsmoothed_grid_kwh": max(total - solar, 0.0),
                "raw_grid_kwh": raw_grid,
                "battery_kwh": battery,
            }
        )
    return points, {}


def _daily_interval_values_from_payload(data: dict[str, Any], day: date) -> list[dict[str, Any]]:
    """Parse one `get_mtr_eb` daily payload into 15-minute interval values."""
    points, _report = _daily_interval_values_and_report_from_payload(data, day)
    return points


def _overview_metrics_from_payload(data: dict[str, Any]) -> dict[str, float]:
    """Extract current-year overview metrics from Astra's overview payload."""
    metrics: dict[str, float] = {}
    for row in data.get("data") or []:
        if not isinstance(row, dict):
            continue
        key = str(row.get("v01") or "").casefold()
        value = _parse_number(row.get("v02"))
        if value is None:
            continue
        if key == "str_mtr_vbo_vb_strom_gesbez":
            metrics["current_year_total_kwh"] = value
        elif key == "str_mtr_vbo_vb_strom_t1":
            metrics["current_year_raw_grid_kwh"] = value
        elif key in {"str_mtr_vbo_strom_t2", "str_mtr_vbo_vb_strom_pv"}:
            metrics["current_year_solar_kwh"] = value
        elif key == "str_mtr_vbo_vmco_strom_pv":
            metrics["pv_co2_savings_t"] = value
        elif key == "str_mtr_vbo_autarkiegrad":
            metrics["autarky_percent"] = value

    total = metrics.get("current_year_total_kwh")
    solar = metrics.get("current_year_solar_kwh")
    if total is not None and solar is not None:
        metrics["current_year_grid_kwh"] = max(total - solar, 0.0)
    elif metrics.get("current_year_raw_grid_kwh") is not None:
        metrics["current_year_grid_kwh"] = metrics["current_year_raw_grid_kwh"]
    return metrics


def _monthly_metrics_from_payload(data: dict[str, Any], month_index: int) -> dict[str, float]:
    """Extract current-month metrics from Astra's monthly medium payload."""
    metrics: dict[str, float] = {}
    rows = data.get("data") or []
    if not rows or not isinstance(rows[0], dict):
        return metrics
    row = rows[0]
    titles = _split_csv_text(row.get("_hvb_ttl") or row.get("_vb_ttl"))
    values = _split_15m_series(row.get("_hvb_vll") or row.get("_vb_vll"))
    if not titles or not values:
        return metrics
    series = {
        title.casefold(): numbers for title, numbers in zip(titles, values, strict=False)
    }

    def value(name: str) -> float | None:
        numbers = series.get(name.casefold())
        if not numbers or month_index >= len(numbers):
            return None
        return numbers[month_index]

    total = value("Gesamtbezug")
    raw_grid = value("Netzbezug")
    solar = value("Objektbezug")
    pv = value("PV-Bezug")
    if solar is None or (solar == 0 and pv is not None):
        solar = pv
    if total is not None:
        metrics["current_month_total_kwh"] = total
    if raw_grid is not None:
        metrics["current_month_raw_grid_kwh"] = raw_grid
    if solar is not None:
        metrics["current_month_solar_kwh"] = solar
    if total is not None and solar is not None:
        metrics["current_month_grid_kwh"] = max(total - solar, 0.0)
    elif raw_grid is not None:
        metrics["current_month_grid_kwh"] = raw_grid
    return metrics


class AstraClient:
    """Small async client for Astra energy data."""

    def __init__(
        self,
        session: ClientSession,
        *,
        username: str,
        password: str,
        base_url: str,
        grid_price_net: float = DEFAULT_GRID_PRICE_NET,
        solar_price_net: float = DEFAULT_SOLAR_PRICE_NET,
        tax_rate: float = DEFAULT_TAX_RATE,
        max_interval_average_kw: float = DEFAULT_MAX_INTERVAL_AVERAGE_KW,
        smooth_interval_anomalies: bool = DEFAULT_SMOOTH_INTERVAL_ANOMALIES,
        anomaly_redistribution_window: int = DEFAULT_ANOMALY_REDISTRIBUTION_WINDOW,
        smoothing_lookaround_days: int = DEFAULT_SMOOTHING_LOOKAROUND_DAYS,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._base_urls = _base_urls_from_config(base_url)
        self._authenticated = False
        self._sid = _session_id(username, password)
        self._location_id = "-1"
        self._year = str(datetime.now(ASTRA_TIME_ZONE).year)
        self._month = "-1"
        self._date = "-1"
        self._medium = "1"
        self._language = "de"
        self._grid_price_net = float(grid_price_net)
        self._solar_price_net = float(solar_price_net)
        self._tax_rate = float(tax_rate)
        self._max_interval_average_kw = float(max_interval_average_kw)
        self._smooth_interval_anomalies = bool(smooth_interval_anomalies)
        self._anomaly_redistribution_window = int(anomaly_redistribution_window)
        self._smoothing_lookaround_days = int(smoothing_lookaround_days)
        self._request_timeout = DEFAULT_REQUEST_TIMEOUT
        # The monthly endpoint is slow and its values only change at the
        # provider's monthly aggregation cadence.  Keep a short-lived cache
        # so the normal hourly refresh does not issue the same request every
        # time.  A month change always invalidates the entry.
        self._monthly_metrics_cache: dict[
            tuple[int, int], tuple[datetime, dict[str, float]]
        ] = {}
        # Current-year overview values only change at the provider's daily
        # aggregation cadence.  Cache them briefly so an hourly poll does not
        # issue the same slow request every time.
        self._overview_metrics_cache: tuple[int, datetime, dict[str, float]] | None = None
        # `auth_login` returns the current overview rows alongside the login
        # metadata.  Reuse them for the first refresh so startup does not
        # immediately issue a redundant `get_mtr_vb_overview` request.
        self._login_overview: dict[str, Any] | None = None
        # The provider requires a fresh timestamp/checksum pair for every
        # action.  Serialize the timestamp + action pair so overlapping HA
        # refresh/backfill tasks cannot race the provider session or create a
        # burst of concurrent requests against its slow API.
        self._request_lock = asyncio.Lock()

    async def _post_action(self, action: str, **params: str) -> str:  # pragma: no cover
        """POST one action while keeping provider requests single-flight."""
        async with self._request_lock:
            return await self._post_action_unlocked(action, **params)

    async def _post_action_unlocked(self, action: str, **params: str) -> str:  # pragma: no cover
        """POST one Android API action and verify Astra's MD5 response suffix."""
        last_error: AstraApiError | None = None
        deadline = perf_counter() + _ACTION_BUDGET_SECONDS

        def _attempt_timeout() -> float:
            """Return the transport timeout left inside the action budget."""
            remaining = deadline - perf_counter()
            return min(float(self._request_timeout), max(remaining, _MIN_ATTEMPT_SECONDS))

        for url in self._base_urls:
            if last_error is not None and deadline - perf_counter() <= 0:
                # The budget is spent; another endpoint would stack another
                # timeout on top of an already slow cycle.
                _LOGGER.debug(
                    "Astra action=%s stopped after exhausting the request budget", action
                )
                break
            try:
                timestamp = await self._post_raw_at_url(
                    url,
                    {
                        "s_action": "get_ts",
                        "s_ts": "",
                        "s_cs": _checksum("get_ts", ""),
                    },
                    timeout=_attempt_timeout(),
                )
                payload = {
                    "s_action": action,
                    "s_ts": timestamp,
                    "s_cs": _checksum(action, timestamp),
                    **params,
                }
                return await self._post_raw_at_url(url, payload, timeout=_attempt_timeout())
            except AstraAuthError:
                self._authenticated = False
                raise
            except AstraRateLimitError:
                # Do not probe the remaining endpoint or amplify a provider
                # rate limit.  The coordinator will schedule the next retry.
                raise
            except AstraApiError as err:
                last_error = err
                _LOGGER.debug("Astra mobile endpoint failed for action=%s url=%s: %s", action, url, err)
        if last_error is not None:
            if isinstance(last_error, AstraDeferredDataError):
                raise AstraDeferredDataError(
                    f"Astra action {action} returned deferred data after "
                    f"trying {len(self._base_urls)} endpoint(s): {last_error}"
                ) from last_error
            raise last_error
        raise AstraApiError("No Astra mobile endpoints configured")

    async def _post_raw_at_url(
        self, url: str, payload: dict[str, str], timeout: float | None = None
    ) -> str:  # pragma: no cover
        """POST form data to one endpoint and return the checksum-verified payload."""
        payload = {**payload, "s_dv": "1"}
        request_timeout = _transport_timeout(
            self._request_timeout if timeout is None else timeout
        )
        try:
            async with self._session.post(
                url,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=request_timeout,
            ) as response:
                read = getattr(response, "read", None)
                if callable(read):
                    raw_body = await read()
                    encoding = "utf-8"
                    get_encoding = getattr(response, "get_encoding", None)
                    if callable(get_encoding):
                        encoding = get_encoding() or encoding
                    text = raw_body.decode(encoding, errors="replace")
                    response_bytes = len(raw_body)
                else:
                    text = await response.text()
                    response_bytes = len(text.encode("utf-8"))
                if response.status >= 400:
                    if response.status in {401, 403} and self._authenticated:
                        self._authenticated = False
                        raise AstraSessionExpiredError(
                            f"Astra session rejected (HTTP {response.status})"
                        )
                    if response.status in {429, 503}:
                        raise AstraRateLimitError(
                            response.status, _retry_after_seconds(response)
                        )
                    raise AstraHttpError(f"Astra HTTP {response.status}")
        except AstraApiError:
            raise
        except Exception as err:
            raise AstraNetworkError(
                f"Astra request failed: {type(err).__name__}: {_sanitize_error_text(err)}"
            ) from err
        try:
            return _checksum_verified_body(text)
        except AstraDeferredDataError as err:
            raise AstraDeferredDataError(
                f"{err}; http_status={response.status}; response_bytes={response_bytes}; "
                f"content_type={_safe_content_type(response)}"
            ) from err

    async def async_login(self) -> None:  # pragma: no cover
        """Authenticate through the Android JSON endpoint."""
        self._login_overview = None
        self._overview_metrics_cache = None
        # A new session can return different aggregates; keeping one cache and
        # dropping the other mixed data from two sessions in one snapshot.
        self._monthly_metrics_cache.clear()
        payload = await self._post_action(
            "auth_login",
            s_sid=self._sid,
            s_immo=self._location_id,
            s_year=self._year,
            s_med=self._medium,
            s_lang=self._language,
            s_mnt=self._month,
            s_datum=self._date,
        )
        try:
            data = json.loads(payload)
        except ValueError as err:
            raise AstraProtocolError("Astra login response is not JSON") from err
        if not isinstance(data, dict):
            raise AstraProtocolError("Astra login response is not an object")
        auth_status = _auth_status(data.get("auth"))
        if auth_status is False or (
            auth_status is None and _is_auth_rejection(data)
        ):
            self._authenticated = False
            raise AstraInvalidCredentialsError(
                _response_reason(
                    data,
                    "Astra authentication failed",
                    (self._username, self._password, self._sid),
                )
            )
        if auth_status is not True:
            raise AstraProtocolError("Astra login response has no valid auth status")
        self._location_id = str(data.get("immo_sel") or self._location_id)
        login_rows = data.get("data")
        if isinstance(login_rows, list):
            self._login_overview = {"data": login_rows}
        elif isinstance(login_rows, dict):
            self._login_overview = login_rows
        self._authenticated = True

    async def _get_json(self, action: str, **overrides: str) -> dict[str, Any]:  # pragma: no cover
        """Fetch one authenticated JSON endpoint."""
        if not self._authenticated:
            await self.async_login()
        started = perf_counter()
        params = {
            "s_sid": self._sid,
            "s_immo": self._location_id,
            "s_year": self._year,
            "s_mnt": self._month,
            "s_datum": self._date,
            "s_med": self._medium,
            "s_lang": self._language,
        }
        params.update(overrides)
        payload = await self._post_action(
            action,
            **params,
        )
        try:
            data = json.loads(payload)
        except ValueError as err:
            raise AstraProtocolError(f"Astra {action} response is not JSON") from err
        if not isinstance(data, dict):
            raise AstraProtocolError(f"Astra {action} response is not an object")
        auth_status = _auth_status(data.get("auth"))
        if auth_status is False or (
            auth_status is None and _is_auth_rejection(data)
        ):
            self._authenticated = False
            raise AstraSessionExpiredError(
                _response_reason(
                    data,
                    "Astra session expired",
                    (self._username, self._password, self._sid),
                )
            )
        if auth_status is not True:
            raise AstraProtocolError(f"Astra {action} response has no valid auth status")
        rows = data.get("data")
        row_count = len(rows) if isinstance(rows, list) else None
        _LOGGER.debug(
            "Astra API action=%s year=%s month=%s date=%s medium=%s rows=%s elapsed=%.3fs",
            action,
            params.get("s_year"),
            params.get("s_mnt"),
            params.get("s_datum"),
            params.get("s_med"),
            row_count,
            perf_counter() - started,
        )
        return data

    async def async_get_meters(self) -> list[AstraMeterReading]:  # pragma: no cover
        """Return latest readings for all configured meters."""
        if not self._authenticated:
            await self.async_login()
        readings = await self._read_latest_meter_stands()
        if readings:
            overview_values = await self._read_overview_metrics()
            monthly_values = await self._read_monthly_metrics()
            first = readings[0]
            # `get_mtr_lzs` already exposes cumulative total, T1 and T2
            # counters.  The energy-balance card is only a fallback for
            # accounts whose meter-stand rows omit one of those channels.
            balance_values = {}
            if first.solar_kwh_total is None or first.raw_grid_kwh_total is None:
                balance_values = await self._read_energy_balance_values()
            if balance_values:
                readings[0] = replace(
                    first,
                    grid_kwh_total=(
                        balance_values["grid_kwh_total"]
                        if balance_values.get("grid_kwh_total") is not None
                        else first.grid_kwh_total
                    ),
                    solar_kwh_total=(
                        balance_values["solar_kwh_total"]
                        if balance_values.get("solar_kwh_total") is not None
                        else first.solar_kwh_total
                    ),
                    total_kwh=(
                        balance_values["total_kwh"]
                        if balance_values.get("total_kwh") is not None
                        else first.total_kwh
                    ),
                    unsmoothed_grid_kwh_total=(
                        balance_values["grid_kwh_total"]
                        if balance_values.get("grid_kwh_total") is not None
                        else first.unsmoothed_grid_kwh_total
                    ),
                    unsmoothed_solar_kwh_total=(
                        balance_values["solar_kwh_total"]
                        if balance_values.get("solar_kwh_total") is not None
                        else first.unsmoothed_solar_kwh_total
                    ),
                    unsmoothed_total_kwh=(
                        balance_values["total_kwh"]
                        if balance_values.get("total_kwh") is not None
                        else first.unsmoothed_total_kwh
                    ),
                    raw={
                        **(first.raw or {}),
                        "energy_balance": {
                            key: value for key, value in balance_values.items() if value is not None
                        },
                    },
                )
            readings[0] = self._reading_with_metrics(
                readings[0],
                overview_values=overview_values,
                monthly_values=monthly_values,
            )
            return readings
        # No meter row means the login overview was not consumed.  Do not let
        # it leak into a later refresh as if it were fresh.
        self._login_overview = None
        return [
            self._reading_with_metrics(reading)
            for reading in await self._read_overview_values()
        ]

    def _reading_with_metrics(
        self,
        reading: AstraMeterReading,
        *,
        overview_values: dict[str, float] | None = None,
        monthly_values: dict[str, float] | None = None,
    ) -> AstraMeterReading:
        """Attach tariff, current-year, and current-month metrics to a reading."""
        overview_values = overview_values or {}
        monthly_values = monthly_values or {}
        grid_price_gross = _round_or_none(self._grid_price_net * (1 + self._tax_rate))
        solar_price_gross = _round_or_none(self._solar_price_net * (1 + self._tax_rate))
        grid_total = (
            reading.grid_kwh_total
            if reading.grid_kwh_total is not None
            else reading.imported_kwh_total
        )
        current_month_grid = monthly_values.get("current_month_grid_kwh")
        current_month_solar = monthly_values.get("current_month_solar_kwh")
        current_year_grid = overview_values.get("current_year_grid_kwh")
        current_year_solar = overview_values.get("current_year_solar_kwh")
        return replace(
            reading,
            grid_price_net_eur_per_kwh=self._grid_price_net,
            grid_price_gross_eur_per_kwh=grid_price_gross,
            solar_price_net_eur_per_kwh=self._solar_price_net,
            solar_price_gross_eur_per_kwh=solar_price_gross,
            tax_rate=self._tax_rate,
            grid_cost_total_gross_eur=_cost_gross(grid_total, grid_price_gross),
            solar_cost_total_gross_eur=_cost_gross(reading.solar_kwh_total, solar_price_gross),
            total_cost_total_gross_eur=_round_or_none(
                (_cost_gross(grid_total, grid_price_gross) or 0.0)
                + (_cost_gross(reading.solar_kwh_total, solar_price_gross) or 0.0),
                4,
            )
            if grid_total is not None or reading.solar_kwh_total is not None
            else None,
            current_month_grid_kwh=current_month_grid,
            current_month_solar_kwh=current_month_solar,
            current_month_total_kwh=monthly_values.get("current_month_total_kwh"),
            current_month_raw_grid_kwh=monthly_values.get("current_month_raw_grid_kwh"),
            current_month_grid_cost_gross_eur=_cost_gross(
                current_month_grid, grid_price_gross
            ),
            current_month_solar_cost_gross_eur=_cost_gross(
                current_month_solar, solar_price_gross
            ),
            current_month_total_cost_gross_eur=_round_or_none(
                (_cost_gross(current_month_grid, grid_price_gross) or 0.0)
                + (_cost_gross(current_month_solar, solar_price_gross) or 0.0),
                4,
            )
            if current_month_grid is not None or current_month_solar is not None
            else None,
            current_year_grid_kwh=current_year_grid,
            current_year_solar_kwh=current_year_solar,
            current_year_total_kwh=overview_values.get("current_year_total_kwh"),
            current_year_raw_grid_kwh=overview_values.get("current_year_raw_grid_kwh"),
            current_year_grid_cost_gross_eur=_cost_gross(current_year_grid, grid_price_gross),
            current_year_solar_cost_gross_eur=_cost_gross(
                current_year_solar, solar_price_gross
            ),
            current_year_total_cost_gross_eur=_round_or_none(
                (_cost_gross(current_year_grid, grid_price_gross) or 0.0)
                + (_cost_gross(current_year_solar, solar_price_gross) or 0.0),
                4,
            )
            if current_year_grid is not None or current_year_solar is not None
            else None,
            autarky_percent=overview_values.get("autarky_percent"),
            pv_co2_savings_t=overview_values.get("pv_co2_savings_t"),
            raw={
                **(reading.raw or {}),
                "overview": overview_values,
                "monthly": monthly_values,
                "tariff": {
                    "grid_price_net_eur_per_kwh": self._grid_price_net,
                    "solar_price_net_eur_per_kwh": self._solar_price_net,
                    "tax_rate": self._tax_rate,
                    "source": "configured_observed_astra_tariff",
                },
            },
        )

    async def async_get_history(  # pragma: no cover
        self,
        meter_id: str,
        start: datetime,
        end: datetime,
    ) -> list[AstraMeterReading]:
        """Return historical interval or cumulative readings for one meter."""
        if not self._authenticated:
            await self.async_login()
        readings = await self.async_get_historical_meter_stands(start, end)
        if meter_id:
            readings = [reading for reading in readings if reading.meter_id == meter_id]
        return readings

    async def async_get_historical_meter_stands(  # pragma: no cover
        self,
        start: datetime,
        end: datetime,
    ) -> list[AstraMeterReading]:
        """Fetch historical meter stands for the month range around start/end."""
        if not self._authenticated:
            await self.async_login()
        start_date = start.date()
        end_date = end.date()
        readings_by_key: dict[tuple[str, datetime | None, float | None], AstraMeterReading] = {}
        for year, month in _iter_months(start_date, end_date):
            data = await self._get_json(
                "get_mtr_lzs",
                s_year=str(year),
                s_mnt=str(month),
                s_datum="-1",
            )
            for reading in self._meter_stands_from_payload(data):
                if reading.timestamp and not (start <= reading.timestamp <= end):
                    continue
                readings_by_key[
                    (reading.meter_id, reading.timestamp, reading.imported_kwh_total)
                ] = reading
        return sorted(
            readings_by_key.values(),
            key=lambda reading: (
                reading.timestamp or datetime.min.replace(tzinfo=UTC),
                reading.meter_id,
            ),
        )

    async def async_get_historical_interval_meter_stands(  # pragma: no cover
        self,
        start: datetime,
        end: datetime,
        *,
        start_baseline: AstraMeterReading | None = None,
        end_template: AstraMeterReading | None = None,
        payload_cache: dict[str, dict[str, Any]] | None = None,
        cache_before: datetime | None = None,
        max_average_kw: float | None = None,
        smooth_anomalies: bool | None = None,
        redistribution_window: int | None = None,
        smoothing_lookaround_days: int | None = None,
    ) -> list[AstraMeterReading]:
        """Fetch 15-minute energy balance intervals as cumulative readings."""
        max_average_kw = (
            self._max_interval_average_kw if max_average_kw is None else max_average_kw
        )
        smooth_anomalies = (
            self._smooth_interval_anomalies if smooth_anomalies is None else smooth_anomalies
        )
        redistribution_window = (
            self._anomaly_redistribution_window
            if redistribution_window is None
            else redistribution_window
        )
        smoothing_lookaround_days = (
            self._smoothing_lookaround_days
            if smoothing_lookaround_days is None
            else smoothing_lookaround_days
        )

        template = start_baseline
        forward_from_start = start_baseline is not None
        if template is None and end_template is not None:
            template = end_template
        if template is None:
            latest_readings: list[AstraMeterReading] = []
            try:
                latest_readings = await self._read_latest_meter_stands()
            except AstraApiError as err:
                _LOGGER.warning(
                    "Astra latest meter stand fetch failed before interval backfill: %s",
                    err,
                )
            template = latest_readings[0] if latest_readings else None
        if template is None:
            try:
                monthly_readings = await self.async_get_historical_meter_stands(start, end)
            except AstraApiError as err:
                _LOGGER.warning(
                    "Astra monthly meter stand fetch failed before interval backfill: %s",
                    err,
                )
                monthly_readings = []
            template = monthly_readings[-1] if monthly_readings else None
        if template is None:
            _LOGGER.warning(
                "Astra interval backfill deferred because no cumulative meter baseline is available"
            )
            return []

        days = _iter_days(start.date(), end.date())
        semaphore = asyncio.Semaphore(DAILY_INTERVAL_CONCURRENCY)
        cache_before_date = cache_before.date() if cache_before else None
        payload_cache = payload_cache if payload_cache is not None else {}
        cache_hits = 0
        fetched = 0
        cache_changed = False
        failed_days: set[date] = set()
        abort = asyncio.Event()

        async def fetch_day(day: date) -> tuple[date, dict[str, Any], dict[str, int]]:
            nonlocal cache_changed, cache_hits, fetched
            cache_key = day.isoformat()
            if cache_before_date is not None and day < cache_before_date and cache_key in payload_cache:
                cache_hits += 1
                return day, payload_cache[cache_key], {}
            if abort.is_set():
                # A rate limit or auth failure already failed this window, so do
                # not start the remaining days against a throttling provider.
                failed_days.add(day)
                return day, {"data": []}, {"interval_fetch_aborted": 1}
            async with semaphore:
                try:
                    data = await self._get_json(
                        "get_mtr_eb",
                        s_year=str(day.year),
                        s_mnt=str(day.month),
                        s_datum=day.isoformat(),
                    )
                except AstraAuthError:
                    abort.set()
                    raise
                except AstraRateLimitError:
                    # Do not keep pulling day after day while the provider is
                    # throttling us: the batch aborts and the caller skips the
                    # import instead of writing zero kilowatt hours.
                    abort.set()
                    raise
                except AstraApiError as err:
                    if cache_key in payload_cache:
                        cache_hits += 1
                        _LOGGER.debug(
                            "Astra interval payload fetch failed for %s; using cached payload: %s",
                            day.isoformat(),
                            err,
                        )
                        return day, payload_cache[cache_key], {"interval_cache_fallback": 1}
                    _LOGGER.debug(
                        "Astra interval payload fetch failed for %s: %s",
                        day.isoformat(),
                        err,
                    )
                    failed_days.add(day)
                    return day, {"data": []}, {"interval_fetch_failed": 1}
                fetched += 1
                if payload_cache.get(cache_key) != data:
                    payload_cache[cache_key] = data
                    cache_changed = True
                return day, data, {}

        results = await asyncio.gather(
            *(fetch_day(day) for day in days), return_exceptions=True
        )
        for result in results:
            if isinstance(result, BaseException):
                # return_exceptions keeps a losing task's exception from becoming
                # "never retrieved", and an auth or rate limit error has to reach
                # the caller unchanged.
                raise result
        payloads = results
        if failed_days and len(failed_days) < len(days):
            # A day with no payload and no cache fallback contributes no
            # intervals, and importing the remaining days would leave a hole in
            # a cumulative series that the importer then attributes to the
            # wrong hour. Fail the whole window instead; a fully failed window
            # still returns nothing so the caller imports no rows at all.
            raise AstraDeferredDataError(
                "interval history incomplete for "
                + ",".join(sorted(day.isoformat() for day in failed_days))
            )
        raw_points = []
        invalid_hours: set[datetime] = set()
        anomaly_report: dict[str, int] = {}
        for day, data, fetch_report in sorted(payloads, key=lambda item: item[0]):
            for key, value in fetch_report.items():
                anomaly_report[key] = anomaly_report.get(key, 0) + value
            day_points, day_report = _daily_interval_raw_values_from_payload(
                data,
                day,
            )
            for key, value in day_report.items():
                anomaly_report[key] = anomaly_report.get(key, 0) + value
            raw_points.extend(day_points)
        if anomaly_report.get("interval_fetch_failed"):
            _LOGGER.warning(
                "Astra interval backfill is missing %s daily payload(s); importing %s "
                "valid interval point(s)",
                anomaly_report["interval_fetch_failed"],
                len(raw_points),
            )
            if not raw_points:
                return []
        sanitized_points, sanitize_report = _sanitize_interval_points(
            raw_points,
            max_average_kw=max_average_kw,
            smooth_anomalies=smooth_anomalies,
            redistribution_window=redistribution_window,
            smoothing_lookaround_days=smoothing_lookaround_days,
        )
        for key, value in sanitize_report.items():
            anomaly_report[key] = anomaly_report.get(key, 0) + value
        points = []
        for point in sanitized_points:
            if not (start <= point["timestamp"] <= end):
                continue
            if not point.get("valid", True):
                invalid_hours.add(_interval_hour_start(point["timestamp"]))
                continue
            points.append(point)
        if invalid_hours:
            points = [
                point
                for point in points
                if _interval_hour_start(point["timestamp"]) not in invalid_hours
            ]
            anomaly_report["missing_hour_buckets"] = len(invalid_hours)
        if anomaly_report:
            _LOGGER.warning(
                "Astra sanitized historical interval payloads: %s",
                anomaly_report,
            )
        _LOGGER.info(
            "Astra historical interval fetch window %s to %s: %s days fetched, %s days cached",
            start.date().isoformat(),
            end.date().isoformat(),
            fetched,
            cache_hits,
        )

        end_total = _total_or_zero(template.total_kwh if template else None)
        end_solar = _total_or_zero(template.solar_kwh_total if template else None)
        end_grid = _total_or_zero(template.grid_kwh_total if template else None)
        if end_grid == 0.0 and end_total > 0.0:
            end_grid = max(end_total - end_solar, 0.0)
        raw_grid_total = _total_or_zero(
            template.raw_grid_kwh_total
            if template and template.raw_grid_kwh_total is not None
            else end_grid
        )
        if forward_from_start:
            totals = {
                "grid": end_grid,
                "solar": end_solar,
                "total": end_total,
                "raw_grid": raw_grid_total,
                "unsmoothed_grid": end_grid,
                "unsmoothed_solar": end_solar,
                "unsmoothed_total": end_total,
            }
        else:
            totals = {
                "grid": max(end_grid - sum(point["grid_kwh"] for point in points), 0.0),
                "solar": max(end_solar - sum(point["solar_kwh"] for point in points), 0.0),
                "total": max(end_total - sum(point["total_kwh"] for point in points), 0.0),
                "raw_grid": max(
                    raw_grid_total
                    - sum(point.get("raw_grid_kwh") or point["grid_kwh"] for point in points),
                    0.0,
                ),
                "unsmoothed_grid": max(
                    end_grid - sum(point["unsmoothed_grid_kwh"] for point in points), 0.0
                ),
                "unsmoothed_solar": max(
                    end_solar - sum(point["unsmoothed_solar_kwh"] for point in points), 0.0
                ),
                "unsmoothed_total": max(
                    end_total - sum(point["unsmoothed_total_kwh"] for point in points), 0.0
                ),
            }
        readings: list[AstraMeterReading] = []
        month_totals: dict[tuple[int, int], dict[str, float]] = {}
        year_totals: dict[int, dict[str, float]] = {}
        grid_price_gross = _round_or_none(self._grid_price_net * (1 + self._tax_rate))
        solar_price_gross = _round_or_none(self._solar_price_net * (1 + self._tax_rate))
        for point in sorted(points, key=lambda item: item["timestamp"]):
            totals["total"] += point["total_kwh"]
            totals["solar"] += point["solar_kwh"]
            totals["grid"] += point["grid_kwh"]
            totals["raw_grid"] += point.get("raw_grid_kwh") or point["grid_kwh"]
            totals["unsmoothed_total"] += point["unsmoothed_total_kwh"]
            totals["unsmoothed_solar"] += point["unsmoothed_solar_kwh"]
            totals["unsmoothed_grid"] += point["unsmoothed_grid_kwh"]
            period_totals = _update_interval_period_totals(
                point,
                month_totals,
                year_totals,
                grid_price_gross=grid_price_gross,
                solar_price_gross=solar_price_gross,
            )
            readings.append(
                _reading_from_interval_point(
                    point,
                    totals,
                    template=template,
                    grid_price_gross=grid_price_gross,
                    solar_price_gross=solar_price_gross,
                    grid_price_net=self._grid_price_net,
                    solar_price_net=self._solar_price_net,
                    tax_rate=self._tax_rate,
                    period_totals=period_totals,
                )
            )
        return readings

    async def _read_latest_meter_stands(self) -> list[AstraMeterReading]:  # pragma: no cover
        """Read latest meter stands from `get_mtr_lzs`."""
        data = await self._get_json("get_mtr_lzs")
        return self._meter_stands_from_payload(data)

    def _meter_stands_from_payload(self, data: dict[str, Any]) -> list[AstraMeterReading]:
        """Parse `get_mtr_lzs` JSON into normalized meter readings."""
        channel_rows: list[dict[str, Any]] = []
        for index, row in enumerate(data.get("data") or []):
            if not isinstance(row, dict):
                continue
            meter_name = str(row.get("v01") or f"Meter {index + 1}")
            total = _parse_number(row.get("v02"))
            unit = str(row.get("v03") or "").lower()
            if total is None or "kwh" not in unit:
                continue
            timestamp = _parse_datetime(row.get("v05"))
            medium = str(row.get("v06") or "")
            account = str(row.get("v07") or "")
            legacy_meter_id = _derived_meter_id(meter_name, medium, account)
            raw_meter_id = _raw_meter_id_from_row(row)
            channel_rows.append(
                {
                    "account": account,
                    "interval_consumption": _parse_number(row.get("v04")),
                    "legacy_meter_id": legacy_meter_id,
                    "medium": medium,
                    "meter_name": meter_name,
                    "raw_meter_id": raw_meter_id,
                    "row": _raw_payload_without_ids(row),
                    "timestamp": timestamp,
                    "total": total,
                    "unit": row.get("v03"),
                    "kind": _meter_channel_kind(meter_name, medium, account),
                }
            )
        if len(channel_rows) <= 1:
            return [_reading_from_channel(row) for row in channel_rows]
        return [_combined_reading_from_channels(channel_rows)]

    async def _read_energy_balance_values(self) -> dict[str, float | None]:  # pragma: no cover
        """Read optional grid/solar energy channels from Astra's energy balance card."""
        try:
            data = await self._get_json("get_mtr_eb")
        except AstraApiError:
            return {}
        return _energy_balance_values_from_payload(data)

    async def _read_overview_metrics(self) -> dict[str, float]:  # pragma: no cover
        """Read current-year overview metrics from Astra."""
        now = datetime.now(ASTRA_TIME_ZONE)
        cached = self._overview_metrics_cache
        if cached is not None:
            cached_year, fetched_at, values = cached
            if (
                cached_year == now.year
                and now - fetched_at
                < timedelta(hours=DEFAULT_OVERVIEW_METRICS_CACHE_HOURS)
            ):
                return dict(values)
        login_overview = self._login_overview
        if login_overview is not None:
            # The login payload is only valid for the request defaults that
            # produced it (year/month/date).  Consume it once and seed the
            # short cache so the first refresh does not issue a duplicate
            # `get_mtr_vb_overview` request.
            self._login_overview = None
            values = _overview_metrics_from_payload(login_overview)
            if values:
                self._overview_metrics_cache = (now.year, now, dict(values))
            return values
        try:
            data = await self._get_json("get_mtr_vb_overview")
        except AstraApiError:
            return {}
        values = _overview_metrics_from_payload(data)
        if values:
            self._overview_metrics_cache = (now.year, now, dict(values))
        return values

    async def _read_monthly_metrics(self) -> dict[str, float]:  # pragma: no cover
        """Read current-month medium metrics from Astra."""
        now = datetime.now(ASTRA_TIME_ZONE)
        today = now.date()
        cache_key = (today.year, today.month)
        cached = self._monthly_metrics_cache.get(cache_key)
        if cached is not None:
            fetched_at, values = cached
            if now - fetched_at < timedelta(hours=DEFAULT_MONTHLY_METRICS_CACHE_HOURS):
                return dict(values)
        try:
            data = await self._get_json(
                "get_mtr_vbmed",
                s_year=str(today.year),
                s_mnt="-1",
                s_datum="-1",
            )
        except AstraApiError:
            return {}
        values = _monthly_metrics_from_payload(data, today.month - 1)
        if values:
            self._monthly_metrics_cache = {cache_key: (now, dict(values))}
        return values

    async def _read_overview_values(self) -> list[AstraMeterReading]:  # pragma: no cover
        """Fallback to tenant overview values when no meter stand is exposed."""
        data = await self._get_json("get_mtr_vb_overview")
        readings: list[AstraMeterReading] = []
        for index, row in enumerate(data.get("data") or []):
            if not isinstance(row, dict):
                continue
            label = str(row.get("v01") or f"Overview {index + 1}")
            unit = str(row.get("v03") or "").lower()
            value = _parse_number(row.get("v02"))
            if value is None or "kwh" not in unit:
                continue
            meter_id = _md5(f"overview|{label}")[:16]
            readings.append(
                AstraMeterReading(
                    meter_id=meter_id,
                    meter_name=label,
                    timestamp=None,
                    power_w=None,
                    imported_kwh_total=value,
                    grid_kwh_total=value,
                    total_kwh=value,
                    unsmoothed_grid_kwh_total=value,
                    unsmoothed_total_kwh=value,
                    legacy_meter_id=meter_id,
                    raw={"action": "get_mtr_vb_overview", "unit": row.get("v03")},
                )
            )
        return readings


def _energy_balance_values_from_payload(data: dict[str, Any]) -> dict[str, float | None]:
    """Extract cumulative-looking grid and PV values from an energy balance payload."""
    values: dict[str, float | None] = {}

    def visit(value: Any, label_hint: str = "") -> None:
        if isinstance(value, dict):
            label = str(
                value.get("label")
                or value.get("name")
                or value.get("title")
                or value.get("v01")
                or label_hint
            )
            unit = str(value.get("unit") or value.get("v03") or value.get("eh") or "").lower()
            amount = _parse_number(
                value.get("value")
                or value.get("val")
                or value.get("v02")
                or value.get("_vb_vll")
                or value.get("_lvb_vll")
                or value.get("_ez_vll")
            )
            if amount is not None and ("kwh" in unit or "kwh" in label.lower()):
                _assign_energy_balance_value(values, label, amount)
            for key, item in value.items():
                if key in {"value", "val", "v02"}:
                    continue
                visit(item, f"{label} {key}".strip())
        elif isinstance(value, list):
            for item in value:
                visit(item, label_hint)

    visit(data)
    total = values.get("total_kwh")
    solar = values.get("solar_kwh_total")
    if total is not None and solar is not None:
        values["grid_kwh_total"] = max(total - solar, 0.0)
    return values


def _assign_energy_balance_value(
    values: dict[str, float | None], label: str, amount: float
) -> None:
    """Assign one energy-balance value from its label."""
    normalized = label.casefold().replace("-", " ").replace("_", " ")
    if "netzbezug" in normalized or "grid" in normalized:
        values["grid_kwh_total"] = amount
    elif "pv bezug" in normalized or "solar" in normalized or "photovoltaik" in normalized:
        values["solar_kwh_total"] = amount
    elif "gesamtbezug" in normalized or "total" in normalized:
        values["total_kwh"] = amount


def _latest_reading_by_month(
    readings: list[AstraMeterReading],
) -> dict[date, AstraMeterReading]:
    """Return the latest cumulative reading for each reading month."""
    result: dict[date, AstraMeterReading] = {}
    for reading in readings:
        if reading.timestamp is None:
            continue
        key = _first_day_of_month(reading.timestamp.date())
        current = result.get(key)
        if current is None or (
            current.timestamp is not None and reading.timestamp > current.timestamp
        ):
            result[key] = reading
    return result


def _empty_period_totals() -> dict[str, float]:
    """Return a mutable period-total bucket."""
    return {"grid": 0.0, "solar": 0.0, "total": 0.0, "raw_grid": 0.0}


def _update_interval_period_totals(
    point: dict[str, Any],
    month_totals: dict[tuple[int, int], dict[str, float]],
    year_totals: dict[int, dict[str, float]],
    *,
    grid_price_gross: float | None,
    solar_price_gross: float | None,
) -> dict[str, float | None]:
    """Update and return month/year running totals for one 15-minute interval."""
    interval_start = _provider_local_timestamp(point["timestamp"] - timedelta(minutes=15))
    month_key = (interval_start.year, interval_start.month)
    year_key = interval_start.year
    month = month_totals.setdefault(month_key, _empty_period_totals())
    year = year_totals.setdefault(year_key, _empty_period_totals())
    raw_grid = point.get("raw_grid_kwh") or point["grid_kwh"]
    for bucket in (month, year):
        bucket["grid"] += point["grid_kwh"]
        bucket["solar"] += point["solar_kwh"]
        bucket["total"] += point["total_kwh"]
        bucket["raw_grid"] += raw_grid
    return {
        "current_month_grid_kwh": _round_or_none(month["grid"]),
        "current_month_solar_kwh": _round_or_none(month["solar"]),
        "current_month_total_kwh": _round_or_none(month["total"]),
        "current_month_raw_grid_kwh": _round_or_none(month["raw_grid"]),
        "current_month_grid_cost_gross_eur": _cost_gross(month["grid"], grid_price_gross),
        "current_month_solar_cost_gross_eur": _cost_gross(month["solar"], solar_price_gross),
        "current_month_total_cost_gross_eur": _round_or_none(
            (_cost_gross(month["grid"], grid_price_gross) or 0.0)
            + (_cost_gross(month["solar"], solar_price_gross) or 0.0),
            4,
        )
        if grid_price_gross is not None or solar_price_gross is not None
        else None,
        "current_year_grid_kwh": _round_or_none(year["grid"]),
        "current_year_solar_kwh": _round_or_none(year["solar"]),
        "current_year_total_kwh": _round_or_none(year["total"]),
        "current_year_raw_grid_kwh": _round_or_none(year["raw_grid"]),
        "current_year_grid_cost_gross_eur": _cost_gross(year["grid"], grid_price_gross),
        "current_year_solar_cost_gross_eur": _cost_gross(year["solar"], solar_price_gross),
        "current_year_total_cost_gross_eur": _round_or_none(
            (_cost_gross(year["grid"], grid_price_gross) or 0.0)
            + (_cost_gross(year["solar"], solar_price_gross) or 0.0),
            4,
        )
        if grid_price_gross is not None or solar_price_gross is not None
        else None,
    }


def _reading_from_interval_point(
    point: dict[str, Any],
    totals: dict[str, float],
    *,
    template: AstraMeterReading | None,
    grid_price_gross: float | None = None,
    solar_price_gross: float | None = None,
    grid_price_net: float | None = None,
    solar_price_net: float | None = None,
    tax_rate: float | None = None,
    period_totals: dict[str, float | None] | None = None,
) -> AstraMeterReading:
    """Build one cumulative reading from a 15-minute interval point."""
    meter_id = template.meter_id if template else "astra_meter"
    meter_name = template.meter_name if template else "Astra Energy Meter"
    raw_meter_id = template.raw_meter_id if template else None
    legacy_meter_id = template.legacy_meter_id if template else meter_id
    period_totals = period_totals or {}
    return AstraMeterReading(
        meter_id=meter_id,
        meter_name=meter_name,
        timestamp=point["timestamp"],
        power_w=point["total_kwh"] * 4000.0,
        imported_kwh_total=totals["grid"],
        grid_kwh_total=totals["grid"],
        solar_kwh_total=totals["solar"],
        total_kwh=totals["total"],
        unsmoothed_grid_kwh_total=totals.get("unsmoothed_grid", totals["grid"]),
        unsmoothed_solar_kwh_total=totals.get("unsmoothed_solar", totals["solar"]),
        unsmoothed_total_kwh=totals.get("unsmoothed_total", totals["total"]),
        raw_grid_kwh_total=totals.get("raw_grid"),
        grid_price_net_eur_per_kwh=grid_price_net,
        grid_price_gross_eur_per_kwh=grid_price_gross,
        solar_price_net_eur_per_kwh=solar_price_net,
        solar_price_gross_eur_per_kwh=solar_price_gross,
        tax_rate=tax_rate,
        grid_cost_total_gross_eur=_cost_gross(totals["grid"], grid_price_gross),
        solar_cost_total_gross_eur=_cost_gross(totals["solar"], solar_price_gross),
        total_cost_total_gross_eur=_round_or_none(
            (_cost_gross(totals["grid"], grid_price_gross) or 0.0)
            + (_cost_gross(totals["solar"], solar_price_gross) or 0.0),
            4,
        )
        if grid_price_gross is not None or solar_price_gross is not None
        else None,
        current_month_grid_kwh=period_totals.get("current_month_grid_kwh"),
        current_month_solar_kwh=period_totals.get("current_month_solar_kwh"),
        current_month_total_kwh=period_totals.get("current_month_total_kwh"),
        current_month_raw_grid_kwh=period_totals.get("current_month_raw_grid_kwh"),
        current_month_grid_cost_gross_eur=period_totals.get(
            "current_month_grid_cost_gross_eur"
        ),
        current_month_solar_cost_gross_eur=period_totals.get(
            "current_month_solar_cost_gross_eur"
        ),
        current_month_total_cost_gross_eur=period_totals.get(
            "current_month_total_cost_gross_eur"
        ),
        current_year_grid_kwh=period_totals.get("current_year_grid_kwh"),
        current_year_solar_kwh=period_totals.get("current_year_solar_kwh"),
        current_year_total_kwh=period_totals.get("current_year_total_kwh"),
        current_year_raw_grid_kwh=period_totals.get("current_year_raw_grid_kwh"),
        current_year_grid_cost_gross_eur=period_totals.get(
            "current_year_grid_cost_gross_eur"
        ),
        current_year_solar_cost_gross_eur=period_totals.get(
            "current_year_solar_cost_gross_eur"
        ),
        current_year_total_cost_gross_eur=period_totals.get(
            "current_year_total_cost_gross_eur"
        ),
        raw_meter_id=raw_meter_id,
        legacy_meter_id=legacy_meter_id,
        raw={
            "action": "get_mtr_eb",
            "interval_label": point.get("label"),
            "interval_total_kwh": point["total_kwh"],
            "interval_grid_kwh": point["grid_kwh"],
            "interval_solar_kwh": point["solar_kwh"],
            "unsmoothed_interval_total_kwh": point.get("unsmoothed_total_kwh"),
            "unsmoothed_interval_grid_kwh": point.get("unsmoothed_grid_kwh"),
            "unsmoothed_interval_solar_kwh": point.get("unsmoothed_solar_kwh"),
            "raw_grid_kwh": point.get("raw_grid_kwh"),
            "grid_source": "derived_total_minus_solar",
            "period_totals": {
                key: value for key, value in period_totals.items() if value is not None
            },
        },
    )
