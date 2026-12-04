import asyncio
import datetime as dt
import importlib.util
import json
import logging
import sys
import types
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tools.analyze_capture import endpoint_key, redact_headers
from tools.astra_mobile_probe import checksum, session_id

api_path = Path(__file__).parents[1] / "custom_components" / "astra_energy" / "api.py"
component_dir = api_path.parent

custom_components_pkg = types.ModuleType("custom_components")
custom_components_pkg.__path__ = []
astra_pkg = types.ModuleType("custom_components.astra_energy")
astra_pkg.__path__ = [str(component_dir)]
sys.modules.setdefault("custom_components", custom_components_pkg)
sys.modules.setdefault("custom_components.astra_energy", astra_pkg)

spec = importlib.util.spec_from_file_location("custom_components.astra_energy.api", api_path)
assert spec and spec.loader
astra_api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = astra_api
spec.loader.exec_module(astra_api)

homeassistant_mod = types.ModuleType("homeassistant")
homeassistant_components_mod = types.ModuleType("homeassistant.components")
homeassistant_sensor_mod = types.ModuleType("homeassistant.components.sensor")
homeassistant_config_entries_mod = types.ModuleType("homeassistant.config_entries")
homeassistant_const_mod = types.ModuleType("homeassistant.const")
homeassistant_core_mod = types.ModuleType("homeassistant.core")
homeassistant_exceptions_mod = types.ModuleType("homeassistant.exceptions")
homeassistant_helpers_mod = types.ModuleType("homeassistant.helpers")
homeassistant_entity_mod = types.ModuleType("homeassistant.helpers.entity")
homeassistant_aiohttp_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
homeassistant_update_coordinator_mod = types.ModuleType("homeassistant.helpers.update_coordinator")
homeassistant_util_mod = types.ModuleType("homeassistant.util")
homeassistant_dt_mod = types.ModuleType("homeassistant.util.dt")
homeassistant_unit_conversion_mod = types.ModuleType("homeassistant.util.unit_conversion")


class StubDataUpdateCoordinator:
    @classmethod
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, *args, **kwargs):
        self.hass = kwargs.get("hass")
        self.config_entry = kwargs.get("config_entry")
        self.update_interval = kwargs.get("update_interval")
        self.data = None


class StubCoordinatorEntity:
    @classmethod
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, coordinator):
        self.coordinator = coordinator


@dataclass(frozen=True, kw_only=True)
class StubSensorEntityDescription:
    key: str
    translation_key: str | None = None
    native_unit_of_measurement: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    entity_category: str | None = None
    entity_registry_enabled_default: bool = True
    suggested_display_precision: int | None = None
    icon: str | None = None
    options: tuple[str, ...] | list[str] | None = None


class StubSensorEntity:
    pass


homeassistant_core_mod.HomeAssistant = object
homeassistant_config_entries_mod.ConfigEntryAuthFailed = RuntimeError
homeassistant_const_mod.CONF_PASSWORD = "password"
homeassistant_const_mod.CONF_USERNAME = "username"
homeassistant_const_mod.UnitOfEnergy = types.SimpleNamespace(KILO_WATT_HOUR="kWh")
homeassistant_const_mod.UnitOfPower = types.SimpleNamespace(WATT="W")
homeassistant_sensor_mod.SensorDeviceClass = types.SimpleNamespace(
    ENERGY="energy",
    ENUM="enum",
    MONETARY="monetary",
    POWER="power",
    DURATION="duration",
)
homeassistant_sensor_mod.SensorEntity = StubSensorEntity
homeassistant_sensor_mod.SensorEntityDescription = StubSensorEntityDescription
homeassistant_sensor_mod.SensorStateClass = types.SimpleNamespace(
    MEASUREMENT="measurement",
    TOTAL="total",
    TOTAL_INCREASING="total_increasing",
)
homeassistant_exceptions_mod.HomeAssistantError = RuntimeError
homeassistant_entity_mod.EntityCategory = types.SimpleNamespace(DIAGNOSTIC="diagnostic")
homeassistant_aiohttp_mod.async_get_clientsession = lambda _hass: None
homeassistant_update_coordinator_mod.DataUpdateCoordinator = StubDataUpdateCoordinator
homeassistant_update_coordinator_mod.CoordinatorEntity = StubCoordinatorEntity
class StubUpdateFailed(RuntimeError):
    """Mirror UpdateFailed's retry_after keyword for the coordinator tests."""

    def __init__(self, *args, retry_after=None, **kwargs):
        super().__init__(*args)
        self.retry_after = retry_after


homeassistant_update_coordinator_mod.UpdateFailed = StubUpdateFailed
homeassistant_dt_mod.utcnow = lambda: dt.datetime(2026, 6, 20, 12, 0, 0, tzinfo=dt.UTC)
homeassistant_dt_mod.as_utc = lambda value: value.astimezone(dt.UTC)
homeassistant_util_mod.dt = homeassistant_dt_mod
homeassistant_unit_conversion_mod.EnergyConverter = types.SimpleNamespace(UNIT_CLASS="energy")
sys.modules.setdefault("homeassistant", homeassistant_mod)
sys.modules.setdefault("homeassistant.components", homeassistant_components_mod)
sys.modules.setdefault("homeassistant.components.sensor", homeassistant_sensor_mod)
sys.modules.setdefault("homeassistant.config_entries", homeassistant_config_entries_mod)
sys.modules.setdefault("homeassistant.const", homeassistant_const_mod)
sys.modules.setdefault("homeassistant.core", homeassistant_core_mod)
sys.modules.setdefault("homeassistant.exceptions", homeassistant_exceptions_mod)
sys.modules.setdefault("homeassistant.helpers", homeassistant_helpers_mod)
sys.modules.setdefault("homeassistant.helpers.entity", homeassistant_entity_mod)
sys.modules.setdefault("homeassistant.helpers.aiohttp_client", homeassistant_aiohttp_mod)
sys.modules.setdefault(
    "homeassistant.helpers.update_coordinator", homeassistant_update_coordinator_mod
)
sys.modules.setdefault("homeassistant.util", homeassistant_util_mod)
sys.modules.setdefault("homeassistant.util.dt", homeassistant_dt_mod)
sys.modules.setdefault("homeassistant.util.unit_conversion", homeassistant_unit_conversion_mod)

reporting_path = component_dir / "reporting.py"
reporting_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.reporting", reporting_path
)
assert reporting_spec and reporting_spec.loader
reporting = importlib.util.module_from_spec(reporting_spec)
sys.modules[reporting_spec.name] = reporting
reporting_spec.loader.exec_module(reporting)

statistics_path = component_dir / "statistics.py"
statistics_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.statistics", statistics_path
)
assert statistics_spec and statistics_spec.loader
statistics = importlib.util.module_from_spec(statistics_spec)
sys.modules[statistics_spec.name] = statistics
statistics_spec.loader.exec_module(statistics)

web_session_path = component_dir / "web_session.py"
web_session_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.web_session", web_session_path
)
assert web_session_spec and web_session_spec.loader
web_session = importlib.util.module_from_spec(web_session_spec)
sys.modules[web_session_spec.name] = web_session
web_session_spec.loader.exec_module(web_session)

browser_proxy_path = component_dir / "browser_proxy.py"
browser_proxy_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.browser_proxy", browser_proxy_path
)
assert browser_proxy_spec and browser_proxy_spec.loader
browser_proxy = importlib.util.module_from_spec(browser_proxy_spec)
sys.modules[browser_proxy_spec.name] = browser_proxy
browser_proxy_spec.loader.exec_module(browser_proxy)

sensor_path = component_dir / "sensor.py"
sensor_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.sensor", sensor_path
)
assert sensor_spec and sensor_spec.loader
astra_sensor = importlib.util.module_from_spec(sensor_spec)
sys.modules[sensor_spec.name] = astra_sensor
sensor_spec.loader.exec_module(astra_sensor)
astra_coordinator = sys.modules["custom_components.astra_energy.coordinator"]


def _stub_redact(data, to_redact):
    """Minimal stand-in for homeassistant.components.diagnostics.async_redact_data."""
    if isinstance(data, dict):
        return {
            key: "**REDACTED**" if key in to_redact else _stub_redact(value, to_redact)
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [_stub_redact(item, to_redact) for item in data]
    return data


homeassistant_diagnostics_mod = types.ModuleType("homeassistant.components.diagnostics")
homeassistant_diagnostics_mod.async_redact_data = _stub_redact
sys.modules["homeassistant.components.diagnostics"] = homeassistant_diagnostics_mod

diagnostics_spec = importlib.util.spec_from_file_location(
    "custom_components.astra_energy.diagnostics", component_dir / "diagnostics.py"
)
assert diagnostics_spec and diagnostics_spec.loader
astra_diagnostics = importlib.util.module_from_spec(diagnostics_spec)
sys.modules[diagnostics_spec.name] = astra_diagnostics
diagnostics_spec.loader.exec_module(astra_diagnostics)


def test_deferred_error_classification_is_sanitized() -> None:
    err = astra_api.AstraDeferredDataError(
        "Astra response is too short; http_status=200; response_bytes=0; content_type=html"
    )
    assert astra_coordinator._response_class_for_error(err) == "empty_html"
    assert astra_coordinator._response_class_for_error(
        astra_api.AstraNetworkError("connection timeout")
    ) == "network_error"
    assert astra_coordinator._response_class_for_error(
        astra_api.AstraRateLimitError(429, 4)
    ) == "rate_limited"


def test_transient_backoff_is_jittered_and_bounded() -> None:
    delays = [
        astra_coordinator._transient_backoff_seconds(n) for n in range(1, 12)
    ]

    # Seconds, not timedelta: HA does int(loop.time()) + update_interval.
    assert all(isinstance(delay, float) for delay in delays)
    assert 240.0 <= delays[0] <= 360.0
    assert all(
        delay <= astra_coordinator._TRANSIENT_BACKOFF_MAX.total_seconds() * 1.2
        for delay in delays
    )
    assert delays[-1] >= astra_coordinator._TRANSIENT_BACKOFF_MAX.total_seconds() * 0.8


def test_transient_backoff_can_be_added_to_a_loop_time() -> None:
    """A timedelta here would break HA's reschedule path with a TypeError."""
    loop_time = 1000.0
    assert loop_time + astra_coordinator._transient_backoff_seconds(1) > loop_time


def test_transport_timeout_never_exceeds_the_configured_cap(monkeypatch) -> None:
    # Without aiohttp the client falls back to the scalar total timeout.
    monkeypatch.setitem(sys.modules, "aiohttp", None)
    assert astra_api._transport_timeout(600) == float(astra_api.DEFAULT_REQUEST_TIMEOUT)
    assert astra_api._transport_timeout(0) == 1.0
    assert astra_api._transport_timeout(12) == 12.0


def test_transport_timeout_bounds_every_aiohttp_phase(monkeypatch) -> None:
    @dataclass
    class ClientTimeout:
        total: float
        connect: float
        sock_read: float

    monkeypatch.setitem(sys.modules, "aiohttp", types.SimpleNamespace(ClientTimeout=ClientTimeout))
    cap = float(astra_api.DEFAULT_REQUEST_TIMEOUT)
    assert astra_api._transport_timeout(600) == ClientTimeout(
        total=cap,
        connect=min(astra_api._REQUEST_CONNECT_TIMEOUT, cap),
        sock_read=min(astra_api._REQUEST_SOCK_READ_TIMEOUT, cap),
    )
    # A short remaining budget must also cap the connect and read phases.
    assert astra_api._transport_timeout(3) == ClientTimeout(total=3.0, connect=3.0, sock_read=3.0)


def test_redact_url_credentials_strips_userinfo() -> None:
    assert (
        astra_api.redact_url_credentials("http://user:secret@proxy.test:8080/graph?x=1")
        == "http://proxy.test:8080/graph?x=1"
    )
    assert (
        astra_api.redact_url_credentials("https://proxy.test:8443")
        == "https://proxy.test:8443"
    )
    assert astra_api.redact_url_credentials("") == ""
    assert astra_api.redact_url_credentials(None) is None
    # Not a URL: nothing to strip, and the text must survive unchanged.
    assert astra_api.redact_url_credentials("user@example.test") == "user@example.test"
    # urlsplit raises on an unclosed IPv6 literal; the credentials must not leak.
    assert (
        astra_api.redact_url_credentials("http://user:secret@[::1:8080/graph")
        == "**REDACTED**"
    )


def test_proxy_url_validation_matches_config_flow_expectations() -> None:
    assert astra_api.proxy_url_error("", enabled=False) is None
    assert astra_api.proxy_url_error("", enabled=True) == "proxy_url_required"
    assert astra_api.proxy_url_error("http://proxy.test:43104", enabled=True) is None
    assert astra_api.proxy_url_error("https://proxy.test/graph", enabled=False) is None
    # aiohttp would reject these, so the options flow must not save them
    assert astra_api.proxy_url_error("proxy.test:43104", enabled=True) == (
        "proxy_url_invalid"
    )
    assert astra_api.proxy_url_error("ftp://proxy.test", enabled=True) == (
        "proxy_url_invalid"
    )
    assert astra_api.proxy_url_error("http://[::1:43104", enabled=True) == (
        "proxy_url_invalid"
    )


def test_action_budget_stops_endpoint_failover(monkeypatch) -> None:
    first_url = "https://first.test/action.php"
    second_url = "https://second.test/action.php"
    session = FakeSession(error=astra_api.AstraNetworkError("connection timed out"))
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url=f"{first_url},{second_url}",
    )
    monkeypatch.setattr(astra_api, "_ACTION_BUDGET_SECONDS", 0.0)

    with pytest.raises(astra_api.AstraNetworkError, match="connection timed out"):
        asyncio.run(client._post_action("auth_login", s_sid="sid"))

    assert [call[0][0] for call in session.calls] == [first_url]


def test_deferred_backoff_is_bounded() -> None:
    assert [
        astra_coordinator._deferred_backoff_delay(n)
        for n in range(1, 7)
    ] == [
        dt.timedelta(minutes=5),
        dt.timedelta(minutes=10),
        dt.timedelta(minutes=20),
        dt.timedelta(minutes=40),
        dt.timedelta(hours=1),
        dt.timedelta(hours=1),
    ]


def test_coordinator_retries_transient_failure_before_the_next_poll(monkeypatch) -> None:
    async def create_issue(*_args, **_kwargs):
        return None

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraNetworkError("connection reset")

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    with pytest.raises(RuntimeError, match="connection reset") as excinfo:
        asyncio.run(coordinator._async_update_data())

    retry_after = excinfo.value.retry_after
    assert isinstance(retry_after, float)
    assert 240.0 <= retry_after <= 360.0
    loop_time = 1000.0
    # This is exactly what Home Assistant does in _schedule_refresh.
    assert loop_time + retry_after > loop_time
    assert coordinator.transient_failures == 1
    assert coordinator.setup_state == "initial_refresh_pending"


def test_coordinator_backs_off_unclassified_provider_failure(monkeypatch) -> None:
    """Any provider failure backs off instead of waiting a full poll interval."""
    async def create_issue(*_args, **_kwargs):
        return None

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraApiError("unknown payload corner")

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    with pytest.raises(RuntimeError, match="unknown payload corner") as excinfo:
        asyncio.run(coordinator._async_update_data())

    retry_after = excinfo.value.retry_after
    assert isinstance(retry_after, float)
    assert retry_after <= astra_coordinator._TRANSIENT_BACKOFF_MAX.total_seconds() * 1.2
    assert coordinator.transient_failures == 1


def test_deferred_backoff_skips_provider_and_preserves_last_error() -> None:
    coordinator = object.__new__(astra_coordinator.AstraEnergyCoordinator)
    coordinator.data = {"meter": object()}
    coordinator._deferred_backoff_until = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)
    coordinator.api_status = "deferred"
    coordinator.response_class = "empty_html"
    coordinator.client = types.SimpleNamespace(
        async_get_meters=lambda: (_ for _ in ()).throw(AssertionError("provider called"))
    )

    result = asyncio.run(coordinator._async_update_data())

    assert result == coordinator.data
    assert coordinator.response_class == "empty_html"


def test_endpoint_key_strips_query() -> None:
    assert endpoint_key("https://example.test/api/x?a=1") == "https://example.test/api/x"


def test_redact_headers() -> None:
    assert redact_headers({"Cookie": "secret", "Accept": "json"}) == {
        "Cookie": "<redacted>",
        "Accept": "json",
    }


def test_android_checksum() -> None:
    assert astra_api._checksum("get_ts", "") == "f5085fbbea6b0dbcab2287087a5709ba"
    assert checksum("get_ts", "") == astra_api._checksum("get_ts", "")


def test_android_session_id() -> None:
    assert (
        astra_api._session_id("user@example.test", "secret") == "063fe5677535abe6f556fbfdbd9a6978"
    )
    assert session_id("user@example.test", "secret") == astra_api._session_id(
        "user@example.test", "secret"
    )


def test_parse_number() -> None:
    assert astra_api._parse_number("1.234,56 kWh") == 1234.56
    assert astra_api._parse_number("12,5") == 12.5
    assert astra_api._parse_number(7) == 7.0
    assert astra_api._parse_number(None) is None
    assert astra_api._parse_number("") is None
    assert astra_api._parse_number("not a number") is None
    assert astra_api._parse_number("1-2") is None


def test_small_parsing_helpers_cover_missing_values() -> None:
    assert astra_api._total_or_zero(None) == 0.0
    assert astra_api._round_or_none(1.23456, 2) == 1.23
    assert astra_api._round_or_none(None) is None
    assert astra_api._cost_gross(10.0, 0.5) == 5.0
    assert astra_api._cost_gross(None, 0.5) is None
    assert astra_api._cost_gross(10.0, None) is None
    assert astra_api._cost_gross(-10.0, 0.5) is None
    assert astra_api._cost_gross(10.0, -0.5) is None
    assert astra_api._parse_datetime(None) is None
    assert astra_api._parse_datetime("not a date") is None
    assert astra_api._normalize_identifier(None) is None
    assert astra_api._normalize_identifier("   ") is None
    assert astra_api._normalize_identifier("TEST Solar/0") == "TEST_Solar_0"
    assert astra_api._raw_meter_id_from_row({"v01": "TEST_SOLAR_0"}) == "TEST_SOLAR_0"
    assert astra_api._raw_meter_id_from_row({"v01": "Strom VGB"}) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        (False, False),
        (1, True),
        (0, False),
        (2, None),
        ("true", True),
        ("success", True),
        ("false", False),
        ("failed", False),
        ("unknown", None),
    ],
)
def test_auth_status_and_rejection_helpers_cover_explicit_states(
    value, expected
) -> None:
    assert astra_api._auth_status(value) is expected

    if expected is True:
        assert astra_api._is_auth_rejection({"auth": value}) is False
    elif expected is False:
        assert astra_api._is_auth_rejection({"auth": value}) is True


def test_parse_meter_stands_from_payload() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    readings = client._meter_stands_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "v01": "Main meter",
                    "v02": "1.234,5",
                    "v03": "kWh",
                    "v04": "12,3",
                    "v05": "20.06.2026",
                    "v06": "Strom",
                    "v07": "Account",
                }
            ],
        }
    )
    assert len(readings) == 1
    assert readings[0].meter_name == "Main meter"
    assert readings[0].imported_kwh_total == 1234.5
    assert readings[0].grid_kwh_total == 1234.5
    assert readings[0].meter_id.startswith("derived_")
    assert readings[0].raw["interval_consumption"] == 12.3


def test_parse_meter_skips_non_rows_and_non_energy_values() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    assert client._meter_stands_from_payload(
        {
            "auth": "1",
            "data": [
                "bad",
                {"v01": "No unit", "v02": "1.0", "v03": "EUR"},
                {"v01": "No value", "v02": "", "v03": "kWh"},
            ],
        }
    ) == []


def test_parse_meter_uses_raw_meter_id_when_available() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    readings = client._meter_stands_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "id": "TEST_SOLAR/0",
                    "v01": "Main meter",
                    "v02": "1.234,5",
                    "v03": "kWh",
                    "v05": "20.06.2026",
                    "v06": "Strom",
                    "v07": "Account",
                }
            ],
        }
    )
    assert readings[0].meter_id == "TEST_SOLAR_0"
    assert readings[0].raw_meter_id == "TEST_SOLAR_0"
    assert readings[0].legacy_meter_id.startswith("derived_")


def test_parse_combines_total_grid_and_solar_rows() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    readings = client._meter_stands_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "v01": "TEST_TOTAL/0",
                    "v02": "5.517,247",
                    "v03": "kWh",
                    "v04": "2.432,418",
                    "v05": "19.06.2026",
                    "v06": "Strom VGB",
                    "v07": "Wohnung Strom",
                },
                {
                    "v01": "TEST_GRID/0",
                    "v02": "4.695,978",
                    "v03": "kWh",
                    "v04": "1.605,326",
                    "v05": "17.06.2026",
                    "v06": "Strom T1 (Netzbezug)",
                    "v07": "Wohnung Netzstrom",
                },
                {
                    "v01": "TEST_SOLAR/0",
                    "v02": "743,183",
                    "v03": "kWh",
                    "v04": "286,016",
                    "v05": "17.06.2026",
                    "v06": "Strom T2 (Objektbezug)",
                    "v07": "Wohnung Objektstrom PV",
                },
            ],
        }
    )
    assert len(readings) == 1
    assert readings[0].meter_id == "TEST_TOTAL_0"
    assert readings[0].grid_kwh_total == 4774.064
    assert readings[0].solar_kwh_total == 743.183
    assert readings[0].total_kwh == 5517.247
    assert readings[0].raw["raw_grid_kwh_total"] == 4695.978
    assert readings[0].raw["grid_source"] == "derived_total_minus_solar"
    assert readings[0].raw["channels"]["grid"]["raw_meter_id"] == "TEST_GRID_0"
    assert readings[0].raw["channels"]["solar"]["raw_meter_id"] == "TEST_SOLAR_0"


def test_parse_combined_reading_preserves_zero_grid_total() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    readings = client._meter_stands_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "v01": "TEST_TOTAL/0",
                    "v02": "5,000",
                    "v03": "kWh",
                    "v05": "19.06.2026",
                    "v06": "Strom VGB",
                    "v07": "Wohnung Strom",
                },
                {
                    "v01": "TEST_GRID/0",
                    "v02": "0,000",
                    "v03": "kWh",
                    "v05": "19.06.2026",
                    "v06": "Strom T1 (Netzbezug)",
                    "v07": "Wohnung Netzstrom",
                },
            ],
        }
    )

    assert readings[0].grid_kwh_total == 0.0
    assert readings[0].raw_grid_kwh_total == 0.0


def test_channel_classification_and_ungrouped_reading() -> None:
    assert astra_api._meter_channel_kind("x", "other", "misc") == "generic"
    reading = astra_api._reading_from_channel(
        {
            "raw_meter_id": None,
            "legacy_meter_id": "legacy",
            "total": 12.0,
            "meter_name": "Generic",
            "timestamp": None,
            "unit": "kWh",
            "interval_consumption": None,
            "medium": "other",
            "account": "misc",
            "row": {},
        }
    )
    assert reading.meter_id == "legacy"
    assert reading.unsmoothed_total_kwh == 12.0


def test_energy_balance_values_from_payload() -> None:
    values = astra_api._energy_balance_values_from_payload(
        {
            "auth": "1",
            "data": [
                {"v01": "Netzbezug", "v02": "399,000", "v03": "kWh"},
                {"v01": "PV-Bezug", "v02": "20,790", "v03": "kWh"},
                {"v01": "Gesamtbezug", "v02": "423,591", "v03": "kWh"},
            ],
        }
    )
    assert values == {
        "grid_kwh_total": 402.801,
        "solar_kwh_total": 20.79,
        "total_kwh": 423.591,
    }


def test_iter_months() -> None:
    import datetime as dt

    assert astra_api._iter_months(dt.date(2025, 12, 31), dt.date(2026, 2, 1)) == [
        (2025, 12),
        (2026, 1),
        (2026, 2),
    ]
    assert astra_api._iter_days(dt.date(2026, 1, 1), dt.date(2026, 1, 3)) == [
        dt.date(2026, 1, 1),
        dt.date(2026, 1, 2),
        dt.date(2026, 1, 3),
    ]
    assert astra_api._previous_month(dt.date(2026, 1, 20)) == dt.date(2025, 12, 1)
    assert astra_api._previous_month(dt.date(2026, 6, 20)) == dt.date(2026, 5, 1)


def test_daily_interval_values_derive_grid_from_total_minus_solar() -> None:
    points = astra_api._daily_interval_values_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_lvb_lbl_14h": "00:15,00:30",
                    "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_lvb_vll_14h": "10.0,2.0;9.0,1.0;3.0,1.0;3.0,1.0;0.0,0.0",
                }
            ],
        },
        dt.date(2026, 6, 19),
    )

    assert [point["grid_kwh"] for point in points] == [7.0, 1.0]
    assert [point["raw_grid_kwh"] for point in points] == [9.0, 1.0]
    assert points[0]["timestamp"] == dt.datetime(2026, 6, 18, 22, 15, tzinfo=dt.UTC)
    assert points[0]["timestamp"].astimezone(ZoneInfo("Europe/Berlin")) == dt.datetime(
        2026,
        6,
        19,
        0,
        15,
        tzinfo=ZoneInfo("Europe/Berlin"),
    )


def test_empty_interval_payloads_and_series_are_reported() -> None:
    assert astra_api._daily_interval_values_and_report_from_payload(
        {"auth": "1", "data": []},
        dt.date(2026, 6, 19),
    ) == ([], {"empty_payload": 1})
    assert astra_api._daily_interval_values_and_report_from_payload(
        {"auth": "1", "data": [{}]},
        dt.date(2026, 6, 19),
    ) == ([], {"empty_series": 1})
    assert astra_api._split_csv_text("0") == []
    assert astra_api._split_15m_series("0") == []
    assert astra_api._series_value({}, "Gesamtbezug", 0) is None
    assert astra_api._series_value({"gesamtbezug": [1.0]}, "Gesamtbezug", 2) is None


def test_daily_interval_spike_is_redistributed_from_fixture() -> None:
    payload = json.loads(
        (Path(__file__).parent / "fixtures" / "astra_energy_spike_day.json").read_text()
    )

    points, report = astra_api._daily_interval_values_and_report_from_payload(
        payload,
        dt.date(2026, 6, 15),
    )

    assert len(points) == 4
    assert report["total_kwh_redistributed"] == 1
    assert report["total_kwh_redistributed_buckets"] == 3
    assert round(sum(point["total_kwh"] for point in points), 6) == 20
    assert max(point["total_kwh"] for point in points) <= 12.5
    assert [round(point["grid_kwh"], 6) for point in points] == [
        round(point["total_kwh"], 6) for point in points
    ]
    assert [point["unsmoothed_total_kwh"] for point in points] == [0.0, 0.0, 20.0, 0.0]


def test_daily_interval_spike_can_be_rejected_as_missing_data() -> None:
    points, report = astra_api._daily_interval_values_and_report_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_lvb_lbl_14h": "00:15",
                    "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_lvb_vll_14h": "20.0;20.0;0.0;0.0;0.0",
                }
            ],
        },
        dt.date(2026, 6, 15),
        max_average_kw=50.0,
    )

    assert points[0]["valid"] is False
    assert points[0]["anomalies"] == ["total_kwh_spike"]
    assert report["total_kwh_rejected"] == 1


def test_daily_interval_profiled_smoothing_uses_nearby_days() -> None:
    points = []
    for day in (dt.date(2026, 6, 14), dt.date(2026, 6, 15), dt.date(2026, 6, 16)):
        for minute, total in ((15, 0.0), (30, 2.0), (45, 4.0)):
            if day == dt.date(2026, 6, 15):
                total = 20.0 if minute == 45 else 0.0
            points.append(
                {
                    "timestamp": dt.datetime.combine(
                        day,
                        dt.time(0, minute),
                        tzinfo=dt.UTC,
                    ),
                    "total_kwh": total,
                    "solar_kwh": 0.0,
                    "grid_kwh": total,
                    "unsmoothed_total_kwh": total,
                    "unsmoothed_solar_kwh": 0.0,
                    "unsmoothed_grid_kwh": total,
                }
            )

    sanitized, report = astra_api._sanitize_interval_points(
        points,
        max_average_kw=50.0,
        smooth_anomalies=True,
        redistribution_window=3,
        smoothing_lookaround_days=1,
    )

    spike_day = [point for point in sanitized if point["timestamp"].date() == dt.date(2026, 6, 15)]
    assert report["total_kwh_redistributed"] == 1
    assert [round(point["total_kwh"], 3) for point in spike_day] == [0.0, 6.667, 13.333]
    assert [point["unsmoothed_total_kwh"] for point in spike_day] == [0.0, 0.0, 20.0]


def test_daily_interval_catchup_after_flat_gap_is_redistributed() -> None:
    points, report = astra_api._daily_interval_values_and_report_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_lvb_lbl_14h": "00:15,00:30,00:45",
                    "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_lvb_vll_14h": "0.0,0.0,8.0;0.0,0.0,8.0;0.0,0.0,0.0;0.0,0.0,0.0;0.0,0.0,0.0",
                }
            ],
        },
        dt.date(2026, 6, 15),
        max_average_kw=50.0,
    )

    assert report["total_kwh_catchup_redistributed"] == 1
    assert [round(point["total_kwh"], 6) for point in points] == [
        round(8.0 / 3.0, 6),
        round(8.0 / 3.0, 6),
        round(8.0 / 3.0, 6),
    ]
    assert [point["unsmoothed_total_kwh"] for point in points] == [0.0, 0.0, 8.0]


def test_daily_interval_catchup_requires_at_least_two_flat_buckets() -> None:
    points, report = astra_api._daily_interval_values_and_report_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_lvb_lbl_14h": "00:15,00:30",
                    "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_lvb_vll_14h": "0.0,8.0;0.0,8.0;0.0,0.0;0.0,0.0;0.0,0.0",
                }
            ],
        },
        dt.date(2026, 6, 15),
        max_average_kw=50.0,
    )

    assert "total_kwh_catchup_redistributed" not in report
    assert [point["total_kwh"] for point in points] == [0.0, 8.0]


def test_interval_catchup_can_redistribute_across_midnight() -> None:
    previous_day = dt.date(2026, 6, 18)
    current_day = dt.date(2026, 6, 19)
    raw_points = [
        {
            "timestamp": dt.datetime.combine(previous_day, dt.time(23, 30), tzinfo=dt.UTC),
            "total_kwh": 0.0,
            "solar_kwh": 0.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 0.0,
            "unsmoothed_solar_kwh": 0.0,
            "unsmoothed_grid_kwh": 0.0,
        },
        {
            "timestamp": dt.datetime.combine(previous_day, dt.time(23, 45), tzinfo=dt.UTC),
            "total_kwh": 0.0,
            "solar_kwh": 0.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 0.0,
            "unsmoothed_solar_kwh": 0.0,
            "unsmoothed_grid_kwh": 0.0,
        },
        {
            "timestamp": dt.datetime.combine(current_day, dt.time(0, 15), tzinfo=dt.UTC),
            "total_kwh": 9.0,
            "solar_kwh": 0.0,
            "grid_kwh": 9.0,
            "unsmoothed_total_kwh": 9.0,
            "unsmoothed_solar_kwh": 0.0,
            "unsmoothed_grid_kwh": 9.0,
        },
    ]

    sanitized, report = astra_api._sanitize_interval_points(raw_points, max_average_kw=50.0)

    assert report["total_kwh_catchup_redistributed"] == 1
    assert [point["timestamp"].date() for point in sanitized] == [
        previous_day,
        previous_day,
        current_day,
    ]
    assert [point["total_kwh"] for point in sanitized] == [3.0, 3.0, 3.0]


def test_delayed_interval_run_after_long_gap_is_redistributed() -> None:
    start = dt.datetime(2026, 6, 15, 12, 15, tzinfo=dt.UTC)
    raw_points = []
    for index in range(12):
        raw_points.append(
            {
                "timestamp": start + dt.timedelta(minutes=15 * index),
                "total_kwh": 0.0 if index < 8 else 2.0,
                "solar_kwh": 0.0,
                "grid_kwh": 0.0 if index < 8 else 2.0,
                "unsmoothed_total_kwh": 0.0 if index < 8 else 2.0,
                "unsmoothed_solar_kwh": 0.0,
                "unsmoothed_grid_kwh": 0.0 if index < 8 else 2.0,
            }
        )

    sanitized, report = astra_api._sanitize_interval_points(raw_points, max_average_kw=50.0)

    assert report["total_kwh_delayed_run_redistributed"] == 1
    assert round(sum(point["total_kwh"] for point in sanitized), 6) == 8.0
    assert max(point["total_kwh"] for point in sanitized) < 1.0
    assert [point["unsmoothed_total_kwh"] for point in sanitized[-4:]] == [2.0, 2.0, 2.0, 2.0]


def test_delayed_interval_run_respects_smoothing_toggle_and_minimum() -> None:
    start = dt.datetime(2026, 6, 15, 12, 15, tzinfo=dt.UTC)
    raw_points = [
        {
            "timestamp": start + dt.timedelta(minutes=15 * index),
            "total_kwh": 0.0 if index < 8 else 0.2,
            "solar_kwh": 0.0,
            "grid_kwh": 0.0 if index < 8 else 0.2,
        }
        for index in range(9)
    ]

    disabled, disabled_report = astra_api._sanitize_interval_points(
        [{**point} for point in raw_points],
        max_average_kw=50.0,
        smooth_anomalies=False,
    )
    below_minimum, below_minimum_report = astra_api._sanitize_interval_points(
        [{**point} for point in raw_points],
        max_average_kw=50.0,
        smooth_anomalies=True,
    )

    assert "total_kwh_delayed_run_redistributed" not in disabled_report
    assert "total_kwh_delayed_run_redistributed" not in below_minimum_report
    assert disabled[-1]["total_kwh"] == 0.2
    assert below_minimum[-1]["total_kwh"] == 0.2


def test_profiled_smoothing_ignores_out_of_window_days() -> None:
    timestamp = dt.datetime(2026, 6, 15, 0, 15, tzinfo=dt.UTC)
    weights = astra_api._redistribution_weights(
        [
            {"timestamp": timestamp, "total_kwh": 0.0, "solar_kwh": 0.0, "valid": True},
            {
                "timestamp": timestamp + dt.timedelta(days=10),
                "total_kwh": 4.0,
                "solar_kwh": 0.0,
                "valid": True,
            },
        ],
        [0],
        ("solar_kwh",),
        key="total_kwh",
        lookaround_days=1,
    )

    assert weights == [1.0]


def test_smoothing_falls_back_to_other_channel_then_equal_weights() -> None:
    timestamps = [
        dt.datetime(2026, 6, 15, 0, 15, tzinfo=dt.UTC),
        dt.datetime(2026, 6, 15, 0, 30, tzinfo=dt.UTC),
    ]
    other_channel = [
        {"timestamp": timestamps[0], "total_kwh": 0.0, "solar_kwh": 1.0, "valid": True},
        {"timestamp": timestamps[1], "total_kwh": 20.0, "solar_kwh": 3.0, "valid": True},
    ]
    assert astra_api._redistribution_weights(
        other_channel,
        [0, 1],
        ("solar_kwh",),
        key="total_kwh",
        lookaround_days=0,
    ) == [0.25, 0.75]

    equal = [
        {"timestamp": timestamps[0], "total_kwh": 0.0, "solar_kwh": 0.0, "valid": True},
        {"timestamp": timestamps[1], "total_kwh": 20.0, "solar_kwh": 0.0, "valid": True},
    ]
    assert astra_api._redistribution_weights(
        equal,
        [0, 1],
        ("solar_kwh",),
        key="total_kwh",
        lookaround_days=0,
    ) == [0.5, 0.5]


def test_single_channel_midnight_spike_does_not_weight_itself() -> None:
    start = dt.datetime(2026, 6, 21, 0, 15, tzinfo=dt.UTC)
    raw_points = [
        {
            "timestamp": start + dt.timedelta(minutes=15 * index),
            "total_kwh": 0.0,
            "solar_kwh": 0.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 0.0,
            "unsmoothed_solar_kwh": 0.0,
            "unsmoothed_grid_kwh": 0.0,
        }
        for index in range(96)
    ]
    raw_points.append(
        {
            "timestamp": start + dt.timedelta(minutes=15 * 96),
            "total_kwh": 14.75,
            "solar_kwh": 14.75,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 14.75,
            "unsmoothed_solar_kwh": 14.75,
            "unsmoothed_grid_kwh": 0.0,
        }
    )

    sanitized, report = astra_api._sanitize_interval_points(
        raw_points,
        max_average_kw=50.0,
        smooth_anomalies=True,
        redistribution_window=96,
        smoothing_lookaround_days=5,
    )

    assert report["total_kwh_redistributed"] == 1
    assert report["solar_kwh_redistributed"] == 1
    assert round(sum(point["solar_kwh"] for point in sanitized), 6) == 14.75
    assert max(point["solar_kwh"] for point in sanitized) < 0.16
    assert sanitized[-1]["unsmoothed_solar_kwh"] == 14.75


def test_captured_interval_catchup_does_not_weight_itself() -> None:
    payload_path = Path(__file__).parent / "fixtures" / "astra_raw_15min_catchup_day.json"
    payload = json.loads(payload_path.read_text())["actions"]["get_mtr_eb"]["payload"]
    raw_points, raw_report = astra_api._daily_interval_raw_values_from_payload(
        payload,
        dt.date(2026, 6, 19),
    )

    assert raw_report == {}
    assert max(point["total_kwh"] for point in raw_points) == pytest.approx(10.631)

    sanitized, report = astra_api._sanitize_interval_points(
        raw_points,
        max_average_kw=50.0,
        smooth_anomalies=True,
        redistribution_window=96,
        smoothing_lookaround_days=5,
    )

    assert report["total_kwh_catchup_redistributed"] == 1
    assert report["solar_kwh_catchup_redistributed"] == 1
    assert max(point["total_kwh"] for point in sanitized) < 3.0
    assert max(point["solar_kwh"] for point in sanitized) < 1.5
    assert round(sum(point["total_kwh"] for point in sanitized), 6) == round(
        sum(point["unsmoothed_total_kwh"] for point in sanitized),
        6,
    )


def test_interval_history_aborts_the_window_on_rate_limit() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True
    requested: list[str] = []

    async def latest():
        return [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.0,
                grid_kwh_total=100.0,
                solar_kwh_total=0.0,
                total_kwh=100.0,
            )
        ]

    async def throttled(_action, **params):
        requested.append(params["s_datum"])
        raise astra_api.AstraRateLimitError(429, 30)

    client._read_latest_meter_stands = latest
    client._get_json = throttled

    with pytest.raises(astra_api.AstraRateLimitError):
        asyncio.run(
            client.async_get_historical_interval_meter_stands(
                dt.datetime(2026, 6, 18, 0, 0, tzinfo=dt.UTC),
                dt.datetime(2026, 6, 20, 0, 0, tzinfo=dt.UTC),
            )
        )

    # The set flag stops the remaining days from hitting a throttling provider.
    assert len(requested) < 3


def test_interval_history_rejects_partially_fetched_window() -> None:
    payload = {
        "auth": "1",
        "data": [
            {
                "_lvb_lbl_14h": "00:15,00:30",
                "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                "_lvb_vll_14h": "0.25,0.25;0.25,0.25;0.0,0.0;0.0,0.0;0.0,0.0",
            }
        ],
    }
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def fake_latest():
        return [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.5,
                grid_kwh_total=100.5,
                solar_kwh_total=0.0,
                total_kwh=100.5,
            )
        ]

    async def fake_get_json(_action, **params):
        if params["s_datum"] == "2026-06-19":
            raise astra_api.AstraProtocolError("Astra response is too short")
        return payload

    client._read_latest_meter_stands = fake_latest
    client._get_json = fake_get_json

    # A partially fetched window must not be imported: the missing day leaves a
    # hole in a cumulative series that the importer would attribute to the wrong
    # hour, and the old code filled it with zero kWh.
    with pytest.raises(astra_api.AstraDeferredDataError, match="2026-06-19"):
        asyncio.run(
            client.async_get_historical_interval_meter_stands(
                dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
                dt.datetime(2026, 6, 20, 0, 30, tzinfo=dt.UTC),
            )
        )


def test_interval_history_uses_cached_day_when_fetch_fails() -> None:
    payload = {
        "auth": "1",
        "data": [
            {
                "_lvb_lbl_14h": "00:15,00:30",
                "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                "_lvb_vll_14h": "0.25,0.25;0.25,0.25;0.0,0.0;0.0,0.0;0.0,0.0",
            }
        ],
    }
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def fake_latest():
        return [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.5,
                grid_kwh_total=100.5,
                solar_kwh_total=0.0,
                total_kwh=100.5,
            )
        ]

    async def provider_empty_for_cached_day(_action, **params):
        if params["s_datum"] == "2026-06-20":
            raise astra_api.AstraDeferredDataError("Astra response is too short")
        return {"auth": "1", "data": []}

    client._read_latest_meter_stands = fake_latest
    client._get_json = provider_empty_for_cached_day

    readings = asyncio.run(
        client.async_get_historical_interval_meter_stands(
            dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 20, 0, 30, tzinfo=dt.UTC),
            payload_cache={"2026-06-20": payload},
        )
    )

    assert [reading.timestamp for reading in readings] == [
        dt.datetime(2026, 6, 19, 22, 15, tzinfo=dt.UTC),
        dt.datetime(2026, 6, 19, 22, 30, tzinfo=dt.UTC),
    ]
    assert [reading.total_kwh for reading in readings] == [100.25, 100.5]


def test_interval_cache_ignores_unmigratable_home_assistant_store(monkeypatch) -> None:
    class IncompatibleStore:
        def __init__(self, *_args, **_kwargs):
            pass

        async def async_load(self):
            raise NotImplementedError

    storage = types.ModuleType("homeassistant.helpers.storage")
    storage.Store = IncompatibleStore
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.storage", storage)

    assert asyncio.run(statistics._async_interval_payload_cache(object(), "entry")) == {}


def test_interval_history_propagates_auth_failures_instead_of_using_cache() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True
    template = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=0.0,
        total_kwh=100.0,
    )

    async def auth_failed(*_args, **_kwargs):
        raise astra_api.AstraSessionExpiredError("expired")

    client._get_json = auth_failed
    with pytest.raises(astra_api.AstraSessionExpiredError):
        asyncio.run(
            client.async_get_historical_interval_meter_stands(
                dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
                dt.datetime(2026, 6, 20, 23, 59, tzinfo=dt.UTC),
                end_template=template,
                payload_cache={"2026-06-20": {"data": []}},
                cache_before=dt.datetime(2026, 6, 19, tzinfo=dt.UTC),
            )
        )


def test_interval_history_defers_without_cumulative_baseline() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def latest_failed():
        raise astra_api.AstraProtocolError("Astra response is too short")

    async def monthly_failed(_start, _end):
        raise astra_api.AstraProtocolError("Astra response is too short")

    async def should_not_fetch_intervals(_action, **_params):
        raise AssertionError("interval data must not be fetched without a baseline")

    client._read_latest_meter_stands = latest_failed
    client.async_get_historical_meter_stands = monthly_failed
    client._get_json = should_not_fetch_intervals

    readings = asyncio.run(
        client.async_get_historical_interval_meter_stands(
            dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 20, 0, 30, tzinfo=dt.UTC),
        )
    )

    assert readings == []


def test_interval_history_returns_empty_when_requested_day_payload_is_missing() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def latest():
        return [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 23, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.0,
                grid_kwh_total=100.0,
                solar_kwh_total=20.0,
                total_kwh=120.0,
            )
        ]

    async def interval_payload(_action, **_params):
        raise astra_api.AstraProtocolError("Astra response is too short")

    client._read_latest_meter_stands = latest
    client._get_json = interval_payload

    readings = asyncio.run(
        client.async_get_historical_interval_meter_stands(
            dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
        )
    )

    assert readings == []


def test_interval_history_can_start_from_recorder_baseline() -> None:
    payload = {
        "auth": "1",
        "data": [
            {
                "_lvb_lbl_14h": "00:15,00:30",
                "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                "_lvb_vll_14h": "0.25,0.25;0.20,0.20;0.05,0.05;0.05,0.05;0.0,0.0",
            }
        ],
    }
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def latest_failed():
        raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def monthly_failed(_start, _end):
        raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def interval_payload(_action, **_params):
        return payload

    client._read_latest_meter_stands = latest_failed
    client.async_get_historical_meter_stands = monthly_failed
    client._get_json = interval_payload

    readings = asyncio.run(
        client.async_get_historical_interval_meter_stands(
            dt.datetime(2026, 6, 18, 22, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 19, 0, 30, tzinfo=dt.UTC),
            start_baseline=astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 18, 22, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.0,
                grid_kwh_total=100.0,
                solar_kwh_total=20.0,
                total_kwh=120.0,
            ),
        )
    )

    assert [reading.timestamp for reading in readings] == [
        dt.datetime(2026, 6, 18, 22, 15, tzinfo=dt.UTC),
        dt.datetime(2026, 6, 18, 22, 30, tzinfo=dt.UTC),
    ]
    assert [reading.grid_kwh_total for reading in readings] == [100.2, 100.4]
    assert [reading.solar_kwh_total for reading in readings] == [20.05, 20.1]
    assert [reading.total_kwh for reading in readings] == [120.25, 120.5]


def test_interval_history_cached_baseline_does_not_require_login() -> None:
    payload = {
        "auth": "1",
        "data": [
            {
                "_lvb_lbl_14h": "00:15",
                "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                "_lvb_vll_14h": "0.25;0.20;0.05;0.05;0.0",
            }
        ],
    }
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = False

    async def login_failed():
        raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def should_not_fetch(_action, **_params):
        raise AssertionError("cached baseline recovery must not hit the provider")

    client.async_login = login_failed
    client._get_json = should_not_fetch

    readings = asyncio.run(
        client.async_get_historical_interval_meter_stands(
            dt.datetime(2026, 6, 18, 22, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 19, 0, 30, tzinfo=dt.UTC),
            start_baseline=astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 18, 22, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=100.0,
                grid_kwh_total=100.0,
                solar_kwh_total=20.0,
                total_kwh=120.0,
            ),
            payload_cache={"2026-06-18": payload, "2026-06-19": payload},
            cache_before=dt.datetime(2026, 6, 20, 0, 0, tzinfo=dt.UTC),
        )
    )

    assert len(readings) == 1
    assert readings[0].grid_kwh_total == 100.2
    assert readings[0].solar_kwh_total == 20.05
    assert readings[0].total_kwh == 120.25


def test_historical_backfill_deferred_error_does_not_create_repair_issue(monkeypatch) -> None:
    calls = []

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class Client:
        async def async_get_historical_meter_stands(self, _start, _end):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    coordinator = types.SimpleNamespace(
        client=Client(),
        config_entry=types.SimpleNamespace(options={}),
    )

    monkeypatch.setattr(statistics, "async_create_issue", create_issue)
    monkeypatch.setattr(statistics, "async_delete_issue", delete_issue)

    result = asyncio.run(
        statistics.async_backfill_statistics(
            object(),
            coordinator,
            days=1,
            recent_refresh_hours=0,
            history_granularity=statistics.HISTORY_GRANULARITY_MONTHLY,
            import_statistics=True,
        )
    )

    assert result == {}
    assert [call[0] for call in calls] == ["delete"]
    assert calls[0][1][1] == statistics.ISSUE_BACKFILL_FAILED


def test_historical_backfill_allows_interval_fetch_when_live_api_is_deferred(
    monkeypatch,
) -> None:
    calls = []

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class Client:
        async def async_get_historical_interval_meter_stands(self, *_args, **_kwargs):
            return [
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=dt.datetime(2026, 6, 20, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=100.5,
                    grid_kwh_total=100.5,
                    solar_kwh_total=20.0,
                    total_kwh=120.5,
                )
            ]

    coordinator = types.SimpleNamespace(
        api_status="deferred",
        client=Client(),
        config_entry=types.SimpleNamespace(options={}),
        data={},
    )

    monkeypatch.setattr(statistics, "async_delete_issue", delete_issue)

    result = asyncio.run(
        statistics.async_backfill_statistics(
            object(),
            coordinator,
            days=0,
            recent_refresh_hours=96,
            history_granularity=statistics.HISTORY_GRANULARITY_QUARTER_HOUR,
            import_statistics=False,
        )
    )

    assert result == {"meter_1": 1}
    assert [call[0] for call in calls] == ["delete"]
    assert calls[0][1][1] == statistics.ISSUE_BACKFILL_FAILED


def test_interval_backfill_rewrites_recent_refresh_window(monkeypatch) -> None:
    imported = []
    start_calls = []

    async def noop_async(*_args, **_kwargs):
        return None

    class FakeStatisticData:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeStatisticMetaData:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    recorder_models = types.ModuleType("homeassistant.components.recorder.models")
    recorder_models.StatisticData = FakeStatisticData
    recorder_models.StatisticMetaData = FakeStatisticMetaData
    recorder_models.StatisticMeanType = types.SimpleNamespace(
        ARITHMETIC="arithmetic",
        NONE="none",
    )
    recorder_statistics = types.ModuleType("homeassistant.components.recorder.statistics")

    def fake_import_statistics(_hass, metadata, rows):
        imported.append((metadata, rows))

    recorder_statistics.async_import_statistics = fake_import_statistics
    monkeypatch.setitem(
        sys.modules,
        "homeassistant.components.recorder.models",
        recorder_models,
    )
    monkeypatch.setitem(
        sys.modules,
        "homeassistant.components.recorder.statistics",
        recorder_statistics,
    )
    monkeypatch.setattr(
        statistics.dt_util,
        "utcnow",
        lambda: dt.datetime(2026, 6, 28, 13, 30, tzinfo=dt.UTC),
    )

    async def statistic_starts(_hass, statistic_ids, start, *, require_sum=False):
        start_calls.append((set(statistic_ids), start, require_sum))
        return {
            statistic_id: {
                "state": 100.0,
                "sum": 1000.0,
                "start": start - dt.timedelta(hours=1),
            }
            for statistic_id in statistic_ids
        }

    class Client:
        async def async_get_historical_interval_meter_stands(self, *_args, **_kwargs):
            return [
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=dt.datetime(2026, 6, 24, 14, 30, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=101.0,
                    grid_kwh_total=101.0,
                    solar_kwh_total=21.0,
                    total_kwh=122.0,
                    raw_grid_kwh_total=101.0,
                    grid_price_gross_eur_per_kwh=0.35,
                    solar_price_gross_eur_per_kwh=0.25,
                    total_cost_total_gross_eur=40.6,
                ),
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=dt.datetime(2026, 6, 28, 12, 30, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=110.0,
                    grid_kwh_total=110.0,
                    solar_kwh_total=25.0,
                    total_kwh=135.0,
                    raw_grid_kwh_total=110.0,
                    grid_price_gross_eur_per_kwh=0.35,
                    solar_price_gross_eur_per_kwh=0.25,
                    total_cost_total_gross_eur=44.75,
                ),
            ]

    coordinator = types.SimpleNamespace(
        api_status="ok",
        client=Client(),
        config_entry=types.SimpleNamespace(options={}),
        data={},
    )

    monkeypatch.setattr(statistics, "_async_statistic_starts", statistic_starts)
    monkeypatch.setattr(statistics, "_meter_id_from_entity_registry", lambda _hass: "meter_1")
    monkeypatch.setattr(statistics, "async_delete_issue", noop_async)

    result = asyncio.run(
        statistics.async_backfill_statistics(
            object(),
            coordinator,
            days=0,
            recent_refresh_hours=96,
            history_granularity=statistics.HISTORY_GRANULARITY_QUARTER_HOUR,
            import_statistics=True,
        )
    )

    rewrite_start = dt.datetime(2026, 6, 24, 14, 0, tzinfo=dt.UTC)
    assert result == {"meter_1": 2}
    assert any(call[1] == rewrite_start and call[2] is True for call in start_calls)
    assert not any(
        call[1] == dt.datetime(2026, 6, 28, 12, 0, 0, 1, tzinfo=dt.UTC)
        for call in start_calls
    )
    assert imported
    imported_statistic_ids = {item[0].kwargs["statistic_id"] for item in imported}
    assert "sensor.astra_grid_energy" in imported_statistic_ids


def test_interval_backfill_uses_current_reading_when_recorder_baseline_missing(
    monkeypatch,
) -> None:
    captured = {}
    current = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 6, 28, 13, 30, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=110.0,
        grid_kwh_total=110.0,
        solar_kwh_total=25.0,
        total_kwh=135.0,
        raw={"source": "browser_proxy"},
    )

    class Client:
        async def async_get_historical_interval_meter_stands(self, *_args, **kwargs):
            captured.update(kwargs)
            return [
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=dt.datetime(2026, 6, 28, 12, 30, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=109.0,
                    grid_kwh_total=109.0,
                    solar_kwh_total=24.5,
                    total_kwh=133.5,
                )
            ]

    coordinator = types.SimpleNamespace(
        api_status="browser_proxy",
        client=Client(),
        config_entry=types.SimpleNamespace(options={}),
        data={"meter_1": current},
    )

    async def no_baseline(*_args, **_kwargs):
        return None

    async def noop_async(*_args, **_kwargs):
        return None

    monkeypatch.setattr(statistics, "_async_interval_start_baseline", no_baseline)
    monkeypatch.setattr(statistics, "async_delete_issue", noop_async)

    result = asyncio.run(
        statistics.async_backfill_statistics(
            object(),
            coordinator,
            days=0,
            recent_refresh_hours=96,
            history_granularity=statistics.HISTORY_GRANULARITY_QUARTER_HOUR,
            import_statistics=False,
        )
    )

    assert result == {"meter_1": 1}
    assert captured["start_baseline"] is None
    assert captured["end_template"] is current


def test_historical_backfill_non_deferred_error_keeps_repair_issue(monkeypatch) -> None:
    calls = []

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class Client:
        async def async_get_historical_meter_stands(self, _start, _end):
            raise astra_api.AstraApiError("network down")

    coordinator = types.SimpleNamespace(
        client=Client(),
        config_entry=types.SimpleNamespace(options={}),
    )

    monkeypatch.setattr(statistics, "async_create_issue", create_issue)
    monkeypatch.setattr(statistics, "async_delete_issue", delete_issue)

    result = asyncio.run(
        statistics.async_backfill_statistics(
            object(),
            coordinator,
            days=1,
            recent_refresh_hours=0,
            history_granularity=statistics.HISTORY_GRANULARITY_MONTHLY,
            import_statistics=True,
        )
    )

    assert result == {}
    assert [call[0] for call in calls] == ["create"]
    assert calls[0][1][1] == statistics.ISSUE_BACKFILL_FAILED


def test_coordinator_deferred_update_creates_warning_issue(monkeypatch) -> None:
    calls = []

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result == {}
    assert coordinator.api_status == "deferred"
    assert [call[0] for call in calls] == ["delete", "create"]
    assert calls[0][1][1] == astra_coordinator.ISSUE_API_UNAVAILABLE
    assert calls[1][1][1] == astra_coordinator.ISSUE_API_DEFERRED
    assert calls[1][2]["severity"] == "warning"


def test_coordinator_deferred_update_checks_web_session_status(monkeypatch) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()
    calls = []

    async def web_status():
        calls.append("web")
        coordinator.web_session_status = {"status": "ok"}

    coordinator._async_update_web_session_status = web_status

    assert asyncio.run(coordinator._async_update_data()) == {}
    assert calls == ["web"]
    assert coordinator.web_session_status == {"status": "ok"}


def test_browser_proxy_payload_maps_current_web_widget_values() -> None:
    readings = browser_proxy.parse_browser_proxy_payload(
        {
            "ok": True,
            "source": "astra_web_widget",
            "fetched_at": "2026-06-27T15:50:00+02:00",
            "meter": {
                "meter_id": "TEST_TOTAL_0",
                "raw_meter_id": "TEST_TOTAL/0",
                "timestamp": "2026-06-27T15:45:00+02:00",
                "total_kwh": 5664.484,
                "grid_kwh": 4847.262,
                "raw_grid_kwh": 4821.448,
                "solar_kwh": 817.222,
                "current_year_total_kwh": 2579.655,
                "current_year_grid_kwh": 2076.757,
                "current_year_solar_kwh": 493.796,
            },
        },
        grid_price_net=0.294,
        solar_price_net=0.21,
        tax_rate=0.19,
    )

    reading = readings[0]
    assert reading.meter_id == "TEST_TOTAL_0"
    assert reading.raw_meter_id == "TEST_TOTAL/0"
    assert reading.grid_kwh_total == 4847.262
    assert reading.raw_grid_kwh_total == 4821.448
    assert reading.solar_kwh_total == 817.222
    assert reading.total_kwh == 5664.484
    assert reading.current_year_grid_kwh == 2076.757
    assert reading.current_year_solar_kwh == 493.796
    assert reading.grid_price_gross_eur_per_kwh == pytest.approx(0.34986)
    assert reading.raw["source"] == "browser_proxy"


def test_browser_proxy_payload_preserves_zero_raw_grid_total() -> None:
    readings = browser_proxy.parse_browser_proxy_payload(
        {
            "ok": True,
            "meter": {
                "meter_id": "meter-1",
                "timestamp": "2026-06-20T12:00:00+00:00",
                "grid_kwh": 0,
                "solar_kwh": 5,
                "total_kwh": 5,
                "raw_grid_kwh": 0,
            },
        }
    )

    assert readings[0].unsmoothed_grid_kwh_total == 0.0


def test_coordinator_deferred_update_uses_browser_proxy_fallback(monkeypatch) -> None:
    calls = []

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response checksum mismatch")

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=dt.datetime(2026, 6, 27, 15, 45, tzinfo=ZoneInfo("Europe/Berlin")),
                power_w=None,
                imported_kwh_total=4847.262,
                grid_kwh_total=4847.262,
                solar_kwh_total=817.222,
                total_kwh=5664.484,
                raw={"source": "browser_proxy", "proxy_source": "astra_web_widget"},
            )
        ]

    async def recorder_states(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)
    monkeypatch.setattr(
        astra_coordinator,
        "_meter_id_from_entity_registry",
        lambda _hass: "TEST_TOTAL_0",
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result["TEST_TOTAL_0"].total_kwh == 5664.484
    assert coordinator.api_status == "browser_proxy"
    assert coordinator.last_successful_source == "browser_proxy"
    assert coordinator.browser_proxy_status["status"] == "ok"
    assert [call[0] for call in calls] == ["delete", "delete", "delete"]


def test_coordinator_browser_proxy_does_not_replace_newer_live_cumulative_state(
    monkeypatch,
) -> None:
    """A cached browser stand must not create a reset/spike in HA history."""
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response checksum mismatch")

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=dt.datetime(2026, 6, 27, 15, 45, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=90.0,
                grid_kwh_total=90.0,
                solar_kwh_total=10.0,
                total_kwh=100.0,
                raw={"source": "browser_proxy", "proxy_source": "astra_web_widget"},
            )
        ]

    monkeypatch.setattr(astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings)
    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    async def recorder_states(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()
    coordinator.data = {
        "TEST_TOTAL_0": astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0",
            meter_name="Astra Energy Meter",
            timestamp=dt.datetime(2026, 6, 27, 16, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=120.0,
            grid_kwh_total=120.0,
            solar_kwh_total=20.0,
            total_kwh=140.0,
        )
    }
    coordinator._async_update_web_session_status = lambda: asyncio.sleep(0)

    result = asyncio.run(coordinator._async_update_data())

    assert result["TEST_TOTAL_0"].grid_kwh_total == 120.0
    assert result["TEST_TOTAL_0"].total_kwh == 140.0


def test_monotonic_reading_keeps_old_new_old_new_sequence_monotonic() -> None:
    """A stale fallback stand must not create a reset between live readings."""
    readings = [
        astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0", meter_name="meter", timestamp=dt.datetime(2026, 10, 11, 19, tzinfo=dt.UTC),
            power_w=None, imported_kwh_total=6118.145, grid_kwh_total=6118.145,
            solar_kwh_total=1365.572, total_kwh=7483.717,
        ),
        astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0", meter_name="meter", timestamp=dt.datetime(2026, 10, 11, 22, tzinfo=dt.UTC),
            power_w=None, imported_kwh_total=5795.351, grid_kwh_total=5795.351,
            solar_kwh_total=1265.22008803521, total_kwh=7060.57108803521,
            raw={"source": "recorder_fallback"},
        ),
        astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0", meter_name="meter", timestamp=dt.datetime(2026, 10, 11, 23, tzinfo=dt.UTC),
            power_w=None, imported_kwh_total=6120.815, grid_kwh_total=6120.815,
            solar_kwh_total=1365.572, total_kwh=7486.387,
        ),
    ]

    normalized = []
    previous = None
    for reading in readings:
        current = astra_api.monotonic_reading(reading, previous)
        normalized.append(current)
        previous = current

    assert [reading.grid_kwh_total for reading in normalized] == [6118.145] * 2 + [6120.815]
    assert [reading.total_kwh for reading in normalized] == pytest.approx(
        [7483.717, 7483.717, 7486.387]
    )


def test_monotonic_reading_rejects_late_stale_sample_with_larger_counter() -> None:
    """A delayed provider response must not inflate the public counter."""
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 10, 12, 12, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6100.0,
        grid_kwh_total=6100.0,
        solar_kwh_total=1300.0,
        total_kwh=7400.0,
    )
    stale = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 10, 12, 8, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6426.0,
        grid_kwh_total=6426.0,
        solar_kwh_total=1400.0,
        total_kwh=7826.0,
    )

    accepted = astra_api.monotonic_reading(stale, previous)

    assert accepted is previous
    assert accepted.total_kwh == 7400.0
    assert accepted.timestamp == dt.datetime(2026, 10, 12, 12, tzinfo=dt.UTC)


def test_coordinator_rejects_browser_proxy_catchup_without_elapsed_time(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=None,
                power_w=None,
                imported_kwh_total=4849.144,
                grid_kwh_total=4849.144,
                solar_kwh_total=817.222,
                total_kwh=5666.366,
                raw={"source": "browser_proxy"},
            )
        ]

    async def recorder_states(*_args, **_kwargs):
        return {}

    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Astra Energy Meter",
        timestamp=None,
        power_w=None,
        imported_kwh_total=4704.49785211269,
        grid_kwh_total=4704.49785211269,
        solar_kwh_total=699.399147887309,
        total_kwh=5403.897,
        raw={"source": "recorder_fallback"},
    )

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)
    monkeypatch.setattr(
        astra_coordinator,
        "_meter_id_from_entity_registry",
        lambda _hass: "TEST_TOTAL_0",
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
                astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0,
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()
    coordinator.data = {"TEST_TOTAL_0": previous}

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result == {"TEST_TOTAL_0": previous}
    assert coordinator.api_status == "deferred"
    assert coordinator.browser_proxy_status["status"] == "rejected"
    assert "implausible cumulative jump" in coordinator.browser_proxy_status["message"]


def test_coordinator_rejected_browser_proxy_startup_uses_recorder_fallback(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=dt.datetime(2026, 6, 27, 16, 45, tzinfo=ZoneInfo("Europe/Berlin")),
                power_w=None,
                imported_kwh_total=4849.144,
                grid_kwh_total=4849.144,
                solar_kwh_total=817.222,
                total_kwh=5666.366,
                raw={"source": "browser_proxy"},
            )
        ]

    async def recorder_states(*_args, **_kwargs):
        return {
            "sensor.astra_grid_energy": 4704.49785211269,
            "sensor.astra_solar_energy": 699.399147887309,
            "sensor.astra_total_energy": 5403.897,
        }

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)
    monkeypatch.setattr(
        astra_coordinator,
        "_meter_id_from_entity_registry",
        lambda _hass: "TEST_TOTAL_0",
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
                astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0,
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result["TEST_TOTAL_0"].grid_kwh_total == 4704.49785211269
    assert result["TEST_TOTAL_0"].solar_kwh_total == 699.399147887309
    assert result["TEST_TOTAL_0"].total_kwh == 5403.897
    assert result["TEST_TOTAL_0"].raw == {"source": "recorder_fallback"}
    assert coordinator.api_status == "deferred"
    assert coordinator.last_successful_source == "recorder"
    assert coordinator.last_successful_at is None
    assert coordinator.browser_proxy_status["status"] == "rejected"


def test_coordinator_rejects_timestamped_browser_recovery_from_recorder_baseline(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=astra_coordinator.dt_util.utcnow(),
                power_w=None,
                imported_kwh_total=4849.144,
                grid_kwh_total=4849.144,
                solar_kwh_total=817.222,
                total_kwh=5666.366,
                raw={"source": "browser_proxy", "proxy_source": "astra_web_widget"},
            )
        ]

    async def recorder_states(*_args, **_kwargs):
        return {
            "sensor.astra_grid_energy": 4704.49785211269,
            "sensor.astra_solar_energy": 699.399147887309,
            "sensor.astra_total_energy": 5403.897,
        }

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
                astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0,
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result == {}
    assert coordinator.api_status == "deferred"
    assert coordinator.last_successful_source is None
    assert coordinator.browser_proxy_status["status"] == "rejected"


def test_coordinator_rejected_browser_proxy_refreshes_old_recorder_fallback(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    async def proxy_readings(*_args, **_kwargs):
        return [
            astra_api.AstraMeterReading(
                meter_id="TEST_TOTAL_0",
                meter_name="Astra Energy Meter",
                timestamp=dt.datetime(2026, 6, 27, 16, 45, tzinfo=ZoneInfo("Europe/Berlin")),
                power_w=None,
                imported_kwh_total=4850.0,
                grid_kwh_total=4850.0,
                solar_kwh_total=817.0,
                total_kwh=5667.0,
                raw={"source": "browser_proxy"},
            )
        ]

    async def recorder_states(*_args, **_kwargs):
        return {
            "sensor.astra_grid_energy": 4761.335545,
            "sensor.astra_solar_energy": 1093.928558,
            "sensor.astra_total_energy": 5494.828,
        }

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)
    monkeypatch.setattr(
        astra_coordinator,
        "_meter_id_from_entity_registry",
        lambda _hass: "TEST_TOTAL_0",
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
                astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0,
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()
    coordinator.data = {
        "TEST_TOTAL_0": astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0",
            meter_name="Astra Energy Meter",
            timestamp=None,
            power_w=None,
            imported_kwh_total=4704.49785211269,
            grid_kwh_total=4704.49785211269,
            solar_kwh_total=699.399147887309,
            total_kwh=5403.897,
            raw={"source": "recorder_fallback"},
        )
    }

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result["TEST_TOTAL_0"].grid_kwh_total == pytest.approx(4761.335545)
    assert result["TEST_TOTAL_0"].solar_kwh_total == pytest.approx(733.492455)
    assert result["TEST_TOTAL_0"].total_kwh == pytest.approx(5494.828)
    assert coordinator.api_status == "deferred"
    assert coordinator.last_successful_source == "recorder"
    assert coordinator.browser_proxy_status["status"] == "rejected"


def test_coordinator_deferred_update_keeps_deferred_when_browser_proxy_fails(
    monkeypatch,
) -> None:
    calls = []

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def proxy_readings(*_args, **_kwargs):
        raise browser_proxy.AstraBrowserProxyError("Astra browser session is logged out")

    async def recorder_states(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "_async_recorder_baseline_states", recorder_states)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    assert asyncio.run(coordinator._async_update_data()) == {}
    assert coordinator.api_status == "deferred"
    assert coordinator.browser_proxy_status["status"] == "error"
    assert calls[-1][1][1] == astra_coordinator.ISSUE_API_DEFERRED


def test_coordinator_does_not_turn_proxy_token_rejection_into_mobile_reauth(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def proxy_readings(*_args, **_kwargs):
        raise astra_coordinator.AstraBrowserProxyAuthError(
            "Astra browser proxy unauthorized"
        )

    async def delete_issue(*_args, **_kwargs):
        return None

    async def create_issue(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        astra_coordinator, "async_fetch_browser_proxy_readings", proxy_readings
    )
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_BROWSER_PROXY_ENABLED: True,
                astra_coordinator.CONF_BROWSER_PROXY_URL: "http://proxy.example.test",
            }
        ),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    assert asyncio.run(coordinator._async_update_data()) == {}
    assert coordinator.api_status == "deferred"
    assert coordinator.browser_proxy_status["status"] == "unauthorized"


def test_coordinator_deferred_startup_uses_recorder_fallback(monkeypatch) -> None:
    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraDeferredDataError("Astra response is too short")

    async def delete_issue(*_args, **_kwargs):
        return None

    async def recorder_states(_hass, statistic_ids):
        assert "sensor.astra_grid_energy" in statistic_ids
        return {
            "sensor.astra_grid_energy": 4818.731,
            "sensor.astra_solar_energy": 1059.83525104396,
            "sensor.astra_total_energy": 5608.202,
            "sensor.astra_grid_energy_cost_total": 1686.0,
        }

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(
        astra_coordinator,
        "_meter_id_from_entity_registry",
        lambda _hass: "TEST_TOTAL_0",
    )
    monkeypatch.setattr(
        astra_coordinator,
        "_async_recorder_baseline_states",
        recorder_states,
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={
                astra_coordinator.CONF_GRID_PRICE_NET: 0.294,
                astra_coordinator.CONF_SOLAR_PRICE_NET: 0.21,
                astra_coordinator.CONF_TAX_RATE: 0.19,
            }
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())
    reading = result["TEST_TOTAL_0"]

    assert coordinator.api_status == "deferred"
    assert coordinator.last_successful_source == "recorder"
    assert reading.grid_kwh_total == 4818.731
    assert reading.solar_kwh_total == pytest.approx(789.471)
    assert reading.total_kwh == 5608.202
    assert reading.grid_cost_total_gross_eur == 1686.0
    assert reading.solar_cost_total_gross_eur == pytest.approx(197.2888)


def test_coordinator_update_uses_recorder_max_after_backfill(monkeypatch) -> None:
    class Client:
        async def async_get_meters(self):
            return [
                astra_api.AstraMeterReading(
                    meter_id="TEST_TOTAL_0",
                    meter_name="Strom",
                    timestamp=dt.datetime(2026, 6, 26, 8, 0, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=5447.612756,
                    grid_kwh_total=5447.612756,
                    solar_kwh_total=1227.592521,
                    total_kwh=6675.205277,
                )
            ]

    async def delete_issue(*_args, **_kwargs):
        return None

    async def recorder_states(_hass, _statistic_ids):
        return {
            "sensor.astra_grid_energy": 5594.919615,
            "sensor.astra_solar_energy": 1329.130662,
            "sensor.astra_total_energy": 6924.050277,
        }

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(
        astra_coordinator,
        "_async_recorder_baseline_states",
        recorder_states,
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()
    coordinator.data = {
        "TEST_TOTAL_0": astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0",
            meter_name="Strom",
            timestamp=dt.datetime(2026, 6, 26, 7, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=5523.159996,
            grid_kwh_total=5523.159996,
            solar_kwh_total=1279.350281,
            total_kwh=6802.510277,
        )
    }

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())
    reading = result["TEST_TOTAL_0"]

    assert reading.grid_kwh_total == pytest.approx(5594.919615)
    assert reading.solar_kwh_total == pytest.approx(1329.130662)
    assert reading.total_kwh == pytest.approx(6924.050277)


def test_recorder_baseline_accepts_plausible_elapsed_catchup() -> None:
    assert astra_coordinator._max_statistic_states(
        {
            "sensor.astra_total_energy": [
                {"start": 1782630000.0, "state": 5494.828},
                {"start": 1782712800.0, "state": 5688.105},
            ],
        }
    ) == {
        "sensor.astra_total_energy": 5688.105,
    }


def test_coordinator_rejects_implausible_current_provider_data_after_stale_fallback(
    monkeypatch,
) -> None:
    class Client:
        async def async_get_meters(self):
            return [
                astra_api.AstraMeterReading(
                    meter_id="TEST_TOTAL_0",
                    meter_name="Strom VGB",
                    timestamp=dt.datetime(2026, 6, 28, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=4865.128,
                    grid_kwh_total=4865.128,
                    solar_kwh_total=822.977,
                    total_kwh=5688.105,
                    grid_price_gross_eur_per_kwh=0.34986,
                    solar_price_gross_eur_per_kwh=0.2499,
                    raw={"action": "get_mtr_lzs"},
                )
            ]

    async def delete_issue(*_args, **_kwargs):
        return None

    async def recorder_states(_hass, _statistic_ids):
        return {}

    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(
        astra_coordinator,
        "_async_recorder_baseline_states",
        recorder_states,
    )

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0}
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()
    coordinator.data = {
        "TEST_TOTAL_0": astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0",
            meter_name="Strom VGB",
            timestamp=None,
            power_w=None,
            imported_kwh_total=4761.33554541505,
            grid_kwh_total=4761.33554541505,
            solar_kwh_total=733.492454584946,
            total_kwh=5494.828,
            raw={"source": "recorder_fallback"},
        )
    }

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status
    coordinator._deferred_failures = 4
    coordinator._deferred_backoff_until = None

    result = asyncio.run(coordinator._async_update_data())
    reading = result["TEST_TOTAL_0"]

    assert coordinator.api_status == "deferred"
    assert coordinator.last_successful_source is None
    assert coordinator.last_successful_at is None
    assert coordinator._deferred_failures == 4
    assert coordinator._deferred_backoff_until is None
    assert reading.raw == {"source": "recorder_fallback"}
    assert reading.grid_kwh_total == pytest.approx(4761.33554541505)
    assert reading.solar_kwh_total == pytest.approx(733.492454584946)
    assert reading.total_kwh == pytest.approx(5494.828)


def test_coordinator_still_rejects_implausible_recorder_fallback_recovery(
    monkeypatch,
) -> None:
    calls = []

    class Client:
        async def async_get_meters(self):
            return [
                astra_api.AstraMeterReading(
                    meter_id="TEST_TOTAL_0",
                    meter_name="Strom VGB",
                    timestamp=dt.datetime(2026, 6, 28, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=9761.33554541505,
                    grid_kwh_total=9761.33554541505,
                    solar_kwh_total=5733.492454584946,
                    total_kwh=15494.828,
                    raw={"action": "get_mtr_lzs"},
                )
            ]

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    async def recorder_states(_hass, _statistic_ids):
        return {}

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(
        astra_coordinator,
        "_async_recorder_baseline_states",
        recorder_states,
    )

    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=4761.33554541505,
        grid_kwh_total=4761.33554541505,
        solar_kwh_total=733.492454584946,
        total_kwh=5494.828,
        raw={"source": "recorder_fallback"},
    )
    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0}
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(hours=1),
    )
    coordinator.client = Client()
    coordinator.data = {"TEST_TOTAL_0": previous}

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result == {"TEST_TOTAL_0": previous}
    assert coordinator.api_status == "deferred"
    assert coordinator.last_error["type"] == "AstraDeferredDataError"
    assert calls[1][1][1] == astra_coordinator.ISSUE_API_DEFERRED


def test_recorder_fallback_recovery_rejects_consistent_untimestamped_catchup() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=5795.351,
        grid_kwh_total=5795.351,
        solar_kwh_total=1265.220088,
        total_kwh=7060.571088,
        raw={"source": "recorder_fallback"},
    )
    reading = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=6109.155,
        grid_kwh_total=6109.155,
        solar_kwh_total=1265.220088,
        total_kwh=7374.375088,
    )

    assert not astra_coordinator._is_recorder_fallback_recovery(reading, previous)
    assert astra_coordinator._live_jump_limit(
        reading,
        previous,
        max_average_kw=50.0,
        elapsed_hours=None,
    ) == 50.0


def test_recorder_fallback_recovery_rejects_missing_source_or_foreign_meter() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=5795.351,
        grid_kwh_total=5795.351,
        solar_kwh_total=1265.220088,
        total_kwh=7060.571088,
        raw={"source": "recorder_fallback"},
    )
    missing_source = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=None,
        grid_kwh_total=None,
        solar_kwh_total=1265.220088,
        total_kwh=7374.375088,
    )
    foreign_meter = astra_api.AstraMeterReading(
        meter_id="OTHER_METER",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=6109.155,
        grid_kwh_total=6109.155,
        solar_kwh_total=1265.220088,
        total_kwh=7374.375088,
    )

    assert not astra_coordinator._is_recorder_fallback_recovery(
        missing_source, previous
    )
    assert not astra_coordinator._is_recorder_fallback_recovery(
        foreign_meter, previous
    )


def test_browser_proxy_live_jump_is_capped_even_with_stale_provider_timestamp() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 10, 11, 23, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6100.0,
        grid_kwh_total=6100.0,
        solar_kwh_total=1300.0,
        total_kwh=7400.0,
        raw={"source": "browser_proxy", "fetched_at": "2026-10-12T00:00:00+00:00"},
    )
    reading = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 10, 12, 8, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6426.0,
        grid_kwh_total=6426.0,
        solar_kwh_total=1400.0,
        total_kwh=7826.0,
        raw={
            "source": "browser_proxy",
            "proxy_source": "astra_web_widget",
            "fetched_at": "2026-10-12T01:00:00+00:00",
        },
    )

    assert astra_coordinator._live_jump_limit(
        reading, previous, max_average_kw=50.0, elapsed_hours=9.0
    ) == 50.0


def test_browser_proxy_allows_corroborated_long_gap_catchup() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 9, 1, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6100.0,
        grid_kwh_total=6100.0,
        solar_kwh_total=1300.0,
        total_kwh=7400.0,
        raw={"source": "browser_proxy", "fetched_at": "2026-09-01T00:00:00+00:00"},
    )
    reading = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 9, 15, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=6426.0,
        grid_kwh_total=6426.0,
        solar_kwh_total=1400.0,
        total_kwh=7826.0,
        raw={"source": "browser_proxy", "fetched_at": "2026-09-15T00:00:00+00:00"},
    )

    assert astra_coordinator._live_jump_limit(
        reading, previous, max_average_kw=50.0, elapsed_hours=336.0
    ) == pytest.approx(16800.0)


def test_recorder_fallback_recovery_rejects_stale_and_future_browser_data() -> None:
    now = astra_coordinator.dt_util.utcnow()
    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom VGB",
        timestamp=None,
        power_w=None,
        imported_kwh_total=5795.351,
        grid_kwh_total=5795.351,
        solar_kwh_total=1265.220088,
        total_kwh=7060.571088,
        raw={"source": "recorder_baseline"},
    )

    def reading(timestamp: dt.datetime) -> astra_api.AstraMeterReading:
        return astra_api.AstraMeterReading(
            meter_id="TEST_TOTAL_0",
            meter_name="Strom VGB",
            timestamp=timestamp,
            power_w=None,
            imported_kwh_total=6109.155,
            grid_kwh_total=6109.155,
            solar_kwh_total=1265.220088,
            total_kwh=7374.375088,
            raw={"source": "browser_proxy", "proxy_source": "astra_web_widget"},
        )

    # A browser widget stand has no interval provenance. Even a fresh-looking
    # timestamp must not authorize a large recorder-baseline recovery.
    assert not astra_coordinator._is_recorder_fallback_recovery(
        reading(now), previous
    )
    assert not astra_coordinator._is_recorder_fallback_recovery(
        reading(now - dt.timedelta(days=14, minutes=1)), previous
    )
    assert not astra_coordinator._is_recorder_fallback_recovery(
        reading(now + dt.timedelta(minutes=6)), previous
    )
    # An elapsed-hours value from a previous mobile success must not turn a
    # stale recorder recovery into the large startup allowance.
    assert astra_coordinator._live_jump_limit(
        reading(now - dt.timedelta(days=14, minutes=1)),
        previous,
        max_average_kw=50.0,
        elapsed_hours=100.0,
    ) == 50.0


def test_coordinator_deferred_update_rejects_implausible_live_jump(monkeypatch) -> None:
    calls = []

    class Client:
        async def async_get_meters(self):
            return [
                astra_api.AstraMeterReading(
                    meter_id="TEST_TOTAL_0",
                    meter_name="Strom",
                    timestamp=dt.datetime(2026, 6, 26, 9, 13, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=5715.925977,
                    grid_kwh_total=5715.925977,
                    solar_kwh_total=1411.2463,
                    total_kwh=7127.172277,
                )
            ]

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    async def recorder_states(_hass, _statistic_ids):
        return {}

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)
    monkeypatch.setattr(
        astra_coordinator,
        "_async_recorder_baseline_states",
        recorder_states,
    )

    previous = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL_0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 26, 8, 58, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=5523.159996,
        grid_kwh_total=5523.159996,
        solar_kwh_total=1279.350281,
        total_kwh=6802.510277,
    )
    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(
            options={astra_coordinator.CONF_MAX_INTERVAL_AVERAGE_KW: 50.0}
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()
    coordinator.data = {"TEST_TOTAL_0": previous}
    coordinator.last_successful_source = "mobile"
    coordinator._last_mobile_success_at = astra_coordinator.dt_util.utcnow() - dt.timedelta(
        minutes=5
    )

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    result = asyncio.run(coordinator._async_update_data())

    assert result == {"TEST_TOTAL_0": previous}
    assert coordinator.api_status == "deferred"
    assert coordinator.last_error["type"] == "AstraDeferredDataError"
    assert [call[0] for call in calls] == ["delete", "create"]
    assert calls[1][1][1] == astra_coordinator.ISSUE_API_DEFERRED


def test_coordinator_non_deferred_update_keeps_repair_issue(monkeypatch) -> None:
    calls = []

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class Client:
        async def async_get_meters(self):
            raise astra_api.AstraApiError("network down")

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = Client()

    async def web_status():
        coordinator.web_session_status = {"status": "disabled"}

    coordinator._async_update_web_session_status = web_status

    with pytest.raises(RuntimeError, match="network down"):
        asyncio.run(coordinator._async_update_data())

    assert coordinator.api_status == "error"
    assert [call[0] for call in calls] == ["create"]
    assert calls[0][1][1] == astra_coordinator.ISSUE_API_UNAVAILABLE


def test_coordinator_only_requests_reauth_for_auth_errors(monkeypatch) -> None:
    calls = []

    async def create_issue(*args, **kwargs):
        calls.append(("create", args, kwargs))

    async def delete_issue(*args, **kwargs):
        calls.append(("delete", args, kwargs))

    class AuthClient:
        async def async_get_meters(self):
            raise astra_api.AstraInvalidCredentialsError(
                "Invalid password=not-real-password"
            )

    monkeypatch.setattr(astra_coordinator, "async_create_issue", create_issue)
    monkeypatch.setattr(astra_coordinator, "async_delete_issue", delete_issue)

    coordinator = astra_coordinator.AstraEnergyCoordinator(
        hass=object(),
        entry=types.SimpleNamespace(options={}),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
        update_interval=dt.timedelta(minutes=15),
    )
    coordinator.client = AuthClient()

    with pytest.raises(RuntimeError, match="Invalid"):
        asyncio.run(coordinator._async_update_data())

    assert coordinator.api_status == "invalid_auth"
    assert coordinator.last_error["message"] == "Invalid <redacted>"
    assert calls[0][0] == "create"
    assert calls[0][1][1] == astra_coordinator.ISSUE_API_AUTH

    class NetworkClient:
        async def async_get_meters(self):
            raise astra_api.AstraNetworkError("network down")

    coordinator.client = NetworkClient()
    with pytest.raises(RuntimeError, match="network down"):
        asyncio.run(coordinator._async_update_data())

    assert coordinator.api_status == "unavailable"
    assert calls[-1][1][1] == astra_coordinator.ISSUE_API_UNAVAILABLE


def test_interval_sanitizer_rejects_negative_values() -> None:
    sanitized, report = astra_api._sanitize_interval_points(
        [
            {
                "timestamp": dt.datetime(2026, 6, 15, 0, 15, tzinfo=dt.UTC),
                "total_kwh": -1.0,
                "solar_kwh": 0.0,
                "grid_kwh": -1.0,
                "raw_grid_kwh": -1.0,
                "unsmoothed_total_kwh": -1.0,
                "unsmoothed_solar_kwh": 0.0,
                "unsmoothed_grid_kwh": -1.0,
            },
            {
                "timestamp": dt.datetime(2026, 6, 15, 0, 30, tzinfo=dt.UTC),
                "total_kwh": 10.0,
                "solar_kwh": 0.0,
                "grid_kwh": 10.0,
            },
        ],
        max_average_kw=20.0,
    )

    assert sanitized[0]["valid"] is False
    assert sanitized[0]["unsmoothed_total_kwh"] == 0.0
    assert sanitized[0]["unsmoothed_grid_kwh"] == 0.0
    assert sanitized[1]["valid"] is True
    assert report["total_kwh_negative_rejected"] == 1
    assert report["raw_grid_kwh_negative_rejected"] == 1


def test_daily_interval_clamps_solar_to_total() -> None:
    points = astra_api._daily_interval_values_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_lvb_lbl_14h": "00:15",
                    "_lvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_lvb_vll_14h": "1.0;0.0;2.0;2.0;0.0",
                }
            ],
        },
        dt.date(2026, 6, 15),
    )

    assert points[0]["total_kwh"] == 1.0
    assert points[0]["solar_kwh"] == 1.0
    assert points[0]["grid_kwh"] == 0.0


def test_interval_sanitizer_reallocates_solar_overflow_without_export() -> None:
    start = dt.datetime(2026, 6, 21, 0, 15, tzinfo=dt.UTC)
    raw_points = [
        {
            "timestamp": start,
            "total_kwh": 1.0,
            "solar_kwh": 3.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 1.0,
            "unsmoothed_solar_kwh": 3.0,
            "unsmoothed_grid_kwh": 0.0,
        },
        {
            "timestamp": start + dt.timedelta(minutes=15),
            "total_kwh": 5.0,
            "solar_kwh": 0.0,
            "grid_kwh": 5.0,
            "unsmoothed_total_kwh": 5.0,
            "unsmoothed_solar_kwh": 0.0,
            "unsmoothed_grid_kwh": 5.0,
        },
    ]

    sanitized, report = astra_api._sanitize_interval_points(
        raw_points,
        max_average_kw=50.0,
    )

    assert report["solar_kwh_clamped_to_total"] == 1
    assert report["solar_kwh_overflow_reallocated"] == 1
    assert [point["solar_kwh"] for point in sanitized] == [1.0, 2.0]
    assert [point["grid_kwh"] for point in sanitized] == [0.0, 3.0]
    assert all(0.0 <= point["solar_kwh"] <= point["total_kwh"] for point in sanitized)


def test_interval_sanitizer_clips_unallocatable_solar_overflow() -> None:
    start = dt.datetime(2026, 6, 21, 0, 15, tzinfo=dt.UTC)
    raw_points = [
        {
            "timestamp": start,
            "total_kwh": 1.0,
            "solar_kwh": 2.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 1.0,
            "unsmoothed_solar_kwh": 2.0,
            "unsmoothed_grid_kwh": 0.0,
        },
        {
            "timestamp": start + dt.timedelta(minutes=15),
            "total_kwh": 0.0,
            "solar_kwh": 1.0,
            "grid_kwh": 0.0,
            "unsmoothed_total_kwh": 0.0,
            "unsmoothed_solar_kwh": 1.0,
            "unsmoothed_grid_kwh": 0.0,
        },
    ]

    sanitized, report = astra_api._sanitize_interval_points(
        raw_points,
        max_average_kw=50.0,
    )

    assert report["solar_kwh_clamped_to_total"] == 2
    assert report["solar_kwh_overflow_clipped"] == 1
    assert [point["solar_kwh"] for point in sanitized] == [1.0, 0.0]
    assert [point["grid_kwh"] for point in sanitized] == [0.0, 0.0]
    assert all(0.0 <= point["solar_kwh"] <= point["total_kwh"] for point in sanitized)


def test_interval_split_invariants_clip_partially_allocatable_solar_overflow() -> None:
    points = [
        {"total_kwh": 1.0, "solar_kwh": 10.0},
        {"total_kwh": 1.0, "solar_kwh": 0.0},
    ]
    report: dict[str, int] = {}

    astra_api._enforce_interval_split_invariants(points, report)

    assert points == [
        {"total_kwh": 1.0, "solar_kwh": 1.0},
        {"total_kwh": 1.0, "solar_kwh": 1.0},
    ]
    assert report["solar_kwh_overflow_reallocated"] == 1
    assert report["solar_kwh_overflow_clipped"] == 1


def test_interval_split_invariants_tolerate_tiny_solar_overflow_share() -> None:
    points = [
        {"total_kwh": 0.0, "solar_kwh": 1e-200},
        {"total_kwh": 1e-200, "solar_kwh": 0.0},
    ]
    report: dict[str, int] = {}

    astra_api._enforce_interval_split_invariants(points, report)

    assert points == [
        {"total_kwh": 0.0, "solar_kwh": 0.0},
        {"total_kwh": 1e-200, "solar_kwh": 0.0},
    ]
    assert report["solar_kwh_overflow_reallocated"] == 1


def test_overview_metrics_derive_grid_and_keep_raw_grid() -> None:
    metrics = astra_api._overview_metrics_from_payload(
        {
            "auth": "1",
            "data": [
                {"v01": "str_mtr_vbo_vb_strom_gesbez", "v02": "2432.418", "v03": "kWh"},
                {"v01": "str_mtr_vbo_vb_strom_t1", "v02": "1605.326", "v03": "kWh"},
                {"v01": "str_mtr_vbo_strom_t2", "v02": "286.016", "v03": "kWh"},
                {"v01": "str_mtr_vbo_vmco_strom_pv", "v02": "0.161", "v03": "t"},
                {"v01": "str_mtr_vbo_autarkiegrad", "v02": "11.759", "v03": "%"},
            ],
        }
    )

    assert metrics["current_year_total_kwh"] == 2432.418
    assert metrics["current_year_raw_grid_kwh"] == 1605.326
    assert metrics["current_year_solar_kwh"] == 286.016
    assert metrics["current_year_grid_kwh"] == 2146.402
    assert metrics["pv_co2_savings_t"] == 0.161
    assert metrics["autarky_percent"] == 11.759


def test_overview_metrics_fall_back_to_raw_grid() -> None:
    metrics = astra_api._overview_metrics_from_payload(
        {
            "auth": "1",
            "data": [
                "bad",
                {"v01": "str_mtr_vbo_vb_strom_t1", "v02": "1605.326", "v03": "kWh"},
                {"v01": "ignored", "v02": "", "v03": "kWh"},
            ],
        }
    )

    assert metrics["current_year_grid_kwh"] == 1605.326


def test_monthly_metrics_derive_grid_from_total_minus_solar() -> None:
    metrics = astra_api._monthly_metrics_from_payload(
        {
            "auth": "1",
            "data": [
                {
                    "_hvb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug,Batterie-Bezug",
                    "_hvb_vll": (
                        "423.591,406.371;"
                        "402.801,376.63;"
                        "20.79,29.741;"
                        "0,0;"
                        "0,0"
                    ),
                }
            ],
        },
        0,
    )

    assert metrics["current_month_total_kwh"] == 423.591
    assert metrics["current_month_raw_grid_kwh"] == 402.801
    assert metrics["current_month_solar_kwh"] == 20.79
    assert metrics["current_month_grid_kwh"] == 402.801


def test_monthly_metrics_empty_and_pv_fallback() -> None:
    assert astra_api._monthly_metrics_from_payload({"data": []}, 0) == {}
    assert astra_api._monthly_metrics_from_payload({"data": [{}]}, 0) == {}
    assert astra_api._monthly_metrics_from_payload(
        {
            "data": [
                {
                    "_vb_ttl": "Gesamtbezug,Netzbezug,Objektbezug,PV-Bezug",
                    "_vb_vll": "10.0;9.0;0.0;1.0",
                }
            ],
        },
        0,
    )["current_month_solar_kwh"] == 1.0
    raw_only = astra_api._monthly_metrics_from_payload(
        {
            "data": [
                {
                    "_vb_ttl": "Netzbezug",
                    "_vb_vll": "9.0",
                }
            ],
        },
        0,
    )
    assert raw_only["current_month_grid_kwh"] == 9.0
    assert astra_api._monthly_metrics_from_payload(
        {
            "data": [
                {
                    "_vb_ttl": "Gesamtbezug",
                    "_vb_vll": "9.0",
                }
            ],
        },
        1,
    ) == {}


def test_monthly_metrics_are_cached_for_slow_provider() -> None:
    client = object.__new__(astra_api.AstraClient)
    client._monthly_metrics_cache = {}
    calls = 0

    async def get_json(_action: str, **_params: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "data": [
                {
                    "_vb_ttl": "Gesamtbezug,Netzbezug",
                    "_vb_vll": ",".join(["10.0"] * 12) + ";" + ",".join(["9.0"] * 12),
                }
            ]
        }

    client._get_json = get_json
    first = asyncio.run(client._read_monthly_metrics())
    second = asyncio.run(client._read_monthly_metrics())

    assert first == second
    assert calls == 1


def test_interval_point_reading_uses_cumulative_totals() -> None:
    reading = astra_api._reading_from_interval_point(
        {
            "timestamp": dt.datetime(2026, 6, 19, 0, 15, tzinfo=dt.UTC),
            "label": "00:15",
            "total_kwh": 10.0,
            "grid_kwh": 7.0,
            "solar_kwh": 3.0,
            "raw_grid_kwh": 9.0,
        },
        {"total": 110.0, "grid": 87.0, "solar": 23.0},
        template=astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=None,
            power_w=None,
            imported_kwh_total=None,
            raw_meter_id="raw_1",
            legacy_meter_id="legacy_1",
        ),
        grid_price_net=0.294,
        grid_price_gross=0.35,
        solar_price_net=0.21,
        solar_price_gross=0.25,
        tax_rate=0.19,
        period_totals={
            "current_month_grid_kwh": 7.0,
            "current_month_solar_kwh": 3.0,
            "current_month_total_kwh": 10.0,
            "current_month_raw_grid_kwh": 9.0,
            "current_month_grid_cost_gross_eur": 2.45,
            "current_month_solar_cost_gross_eur": 0.75,
            "current_month_total_cost_gross_eur": 3.2,
            "current_year_grid_kwh": 70.0,
            "current_year_solar_kwh": 30.0,
            "current_year_total_kwh": 100.0,
            "current_year_raw_grid_kwh": 90.0,
            "current_year_grid_cost_gross_eur": 24.5,
            "current_year_solar_cost_gross_eur": 7.5,
            "current_year_total_cost_gross_eur": 32.0,
        },
    )

    assert reading.meter_id == "meter_1"
    assert reading.grid_kwh_total == 87.0
    assert reading.solar_kwh_total == 23.0
    assert reading.total_kwh == 110.0
    assert reading.unsmoothed_grid_kwh_total == 87.0
    assert reading.raw_grid_kwh_total is None
    assert reading.grid_price_net_eur_per_kwh == 0.294
    assert reading.grid_price_gross_eur_per_kwh == 0.35
    assert reading.solar_price_net_eur_per_kwh == 0.21
    assert reading.tax_rate == 0.19
    assert reading.grid_cost_total_gross_eur == 30.45
    assert reading.solar_cost_total_gross_eur == 5.75
    assert reading.total_cost_total_gross_eur == 36.2
    assert reading.current_month_total_kwh == 10.0
    assert reading.current_month_total_cost_gross_eur == 3.2
    assert reading.current_year_raw_grid_kwh == 90.0
    assert reading.current_year_total_cost_gross_eur == 32.0
    assert reading.power_w == 40000.0
    assert reading.raw["grid_source"] == "derived_total_minus_solar"
    assert reading.raw["period_totals"]["current_year_total_kwh"] == 100.0


def test_interval_period_totals_use_interval_start_period() -> None:
    month_totals: dict[tuple[int, int], dict[str, float]] = {}
    year_totals: dict[int, dict[str, float]] = {}

    first = astra_api._update_interval_period_totals(
        {
            "timestamp": dt.datetime(2026, 7, 1, 0, 0, tzinfo=dt.UTC),
            "total_kwh": 1.0,
            "grid_kwh": 0.75,
            "solar_kwh": 0.25,
            "raw_grid_kwh": 0.8,
        },
        month_totals,
        year_totals,
        grid_price_gross=0.35,
        solar_price_gross=0.25,
    )
    second = astra_api._update_interval_period_totals(
        {
            "timestamp": dt.datetime(2026, 7, 1, 0, 15, tzinfo=dt.UTC),
            "total_kwh": 2.0,
            "grid_kwh": 1.5,
            "solar_kwh": 0.5,
            "raw_grid_kwh": 1.6,
        },
        month_totals,
        year_totals,
        grid_price_gross=0.35,
        solar_price_gross=0.25,
    )

    assert first["current_month_total_kwh"] == 1.0
    assert first["current_month_raw_grid_kwh"] == 0.8
    assert first["current_month_total_cost_gross_eur"] == 0.325
    assert second["current_month_total_kwh"] == 3.0
    assert second["current_year_grid_cost_gross_eur"] == 0.7875


def test_reading_with_metrics_adds_prices_costs_and_raw_payload() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
        grid_price_net=0.294,
        solar_price_net=0.21,
        tax_rate=0.19,
    )
    reading = client._reading_with_metrics(
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=None,
            power_w=None,
            imported_kwh_total=100.0,
            raw={},
        ),
        overview_values={"current_year_grid_kwh": 10.0, "current_year_solar_kwh": 2.0},
        monthly_values={"current_month_grid_kwh": 1.0, "current_month_solar_kwh": 0.5},
    )

    assert reading.grid_price_gross_eur_per_kwh == 0.34986
    assert reading.solar_price_gross_eur_per_kwh == 0.2499
    assert reading.grid_cost_total_gross_eur == 34.986
    assert reading.current_month_total_cost_gross_eur == 0.4749
    assert reading.current_year_total_cost_gross_eur == 3.9984
    assert reading.raw["tariff"]["tax_rate"] == 0.19


def test_latest_reading_by_month_uses_latest_timestamp() -> None:
    older = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 6, 1, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=1.0,
    )
    newer = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 6, 2, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=2.0,
    )
    missing = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=None,
        power_w=None,
        imported_kwh_total=3.0,
    )

    assert astra_api._latest_reading_by_month([older, missing, newer]) == {
        dt.date(2026, 6, 1): newer
    }


def test_statistics_rows_align_interval_end_timestamps_to_hour() -> None:
    readings = [
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 19, 0, 15, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=101.0,
            grid_kwh_total=101.0,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 19, 0, 45, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=103.0,
            grid_kwh_total=103.0,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=104.0,
            grid_kwh_total=104.0,
        ),
    ]

    rows = statistics._statistics_rows(
        readings,
        "grid_kwh_total",
        align_to_hour=True,
    )

    assert rows == [
        {
            "start": dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
            "state": 104.0,
            "sum": 3.0,
        }
    ]


def test_statistics_import_rows_drop_lower_state_and_sum() -> None:
    rows = [
        {
            "start": dt.datetime(2026, 6, 25, 22, 0, tzinfo=dt.UTC),
            "state": 5372.272762,
            "sum": 556.530751,
        },
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5524.0,
            "sum": 4983.754385,
        },
    ]

    assert statistics._nondecreasing_statistics_rows(
        rows,
        value_attr="grid_kwh_total",
        state_start=5523.159996,
        sum_start=4982.914381,
    ) == [
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5524.0,
            "sum": 4983.754385,
        },
    ]


def test_statistics_import_rows_drop_implausible_sum_spike() -> None:
    rows = [
        {
            "start": dt.datetime(2026, 6, 25, 22, 0, tzinfo=dt.UTC),
            "state": 5600.0,
            "sum": 5450.0,
        },
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5011.0,
            "sum": 5011.0,
        },
    ]

    assert statistics._nondecreasing_statistics_rows(
        rows,
        value_attr="grid_kwh_total",
        state_start=5010.0,
        sum_start=5010.0,
        previous_start=dt.datetime(2026, 6, 25, 21, 0, tzinfo=dt.UTC),
        max_hourly_delta=50.0,
    ) == [
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5011.0,
            "sum": 5011.0,
        },
    ]


def test_statistics_rows_apply_sum_offset_without_changing_state() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 0, 15, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=4784.3,
                grid_kwh_total=4784.3,
            )
        ],
        "grid_kwh_total",
        sum_start=4774.064,
    )

    assert rows == [
        {
            "start": dt.datetime(2026, 6, 19, 0, 15, tzinfo=dt.UTC),
            "state": 4784.3,
            "sum": 4774.064,
        }
    ]


def test_statistic_import_bounds_use_aligned_buckets() -> None:
    readings = [
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4816.99,
            grid_kwh_total=4816.99,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 24, 20, 15, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4817.2,
            grid_kwh_total=4817.2,
        ),
    ]

    assert statistics._statistic_import_bounds(
        readings,
        "grid_kwh_total",
        align_to_hour=True,
    ) == (
        dt.datetime(2026, 6, 24, 19, 0, tzinfo=dt.UTC),
        dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
    )


def test_statistic_start_for_sum_channel_skips_null_sum_rows() -> None:
    rows = [
        {
            "start": dt.datetime(2026, 6, 24, 17, 0, tzinfo=dt.UTC),
            "state": 4815.742,
            "sum": 4275.496384846102,
        },
        {
            "start": dt.datetime(2026, 6, 24, 18, 0, tzinfo=dt.UTC),
            "state": 4815.742,
            "sum": None,
        },
    ]

    assert statistics._statistic_start_from_rows(rows, require_sum=True) == {
        "state": 4815.742,
        "sum": 4275.496384846102,
        "start": dt.datetime(2026, 6, 24, 17, 0, tzinfo=dt.UTC),
    }
    assert statistics._statistic_start_from_rows(rows, require_sum=False) == {
        "state": 4815.742,
        "start": dt.datetime(2026, 6, 24, 18, 0, tzinfo=dt.UTC),
    }


def test_readings_after_existing_start_rebases_to_recorder_state() -> None:
    readings = [
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4812.0,
            grid_kwh_total=4812.0,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4813.5,
            grid_kwh_total=4813.5,
        ),
    ]

    rebased = statistics._readings_after_existing_start(
        readings,
        "grid_kwh_total",
        existing_start=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
        existing_state=4818.731,
        align_to_hour=True,
    )

    assert len(rebased) == 1
    assert rebased[0].timestamp == dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC)
    assert rebased[0].grid_kwh_total == pytest.approx(4820.231)
    assert readings[1].grid_kwh_total == 4813.5


def test_interval_start_baseline_uses_recorder_without_fresh_coordinator_data(monkeypatch) -> None:
    async def statistic_starts(_hass, _statistic_ids, _start, *, require_sum=False):
        assert require_sum is False
        return {
            "sensor.astra_grid_energy": {
                "state": 4772.637,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
            "sensor.astra_solar_energy": {
                "state": 762.957,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
            "sensor.astra_total_energy": {
                "state": 5535.594,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
        }

    monkeypatch.setattr(statistics, "_async_statistic_starts", statistic_starts)
    monkeypatch.setattr(statistics, "_meter_id_from_entity_registry", lambda _hass: "meter_1")
    coordinator = types.SimpleNamespace(
        data={},
        config_entry=types.SimpleNamespace(options={}),
    )

    baseline = asyncio.run(
        statistics._async_interval_start_baseline(
            object(),
            coordinator,
            dt.datetime(2026, 6, 20, 18, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 25, 16, 0, tzinfo=dt.UTC),
        )
    )

    assert baseline is not None
    assert baseline.meter_id == "meter_1"
    assert baseline.timestamp == dt.datetime(2026, 6, 21, 0, 0, tzinfo=dt.UTC)
    assert baseline.grid_kwh_total == 4772.637
    assert baseline.solar_kwh_total == 762.957
    assert baseline.total_kwh == 5535.594
    assert baseline.raw["source"] == "recorder_interval_start_baseline"


def test_recent_overlap_rows_keep_existing_recorder_sum() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=4816.99,
                grid_kwh_total=4816.99,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 24, 21, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=4818.731,
                grid_kwh_total=4818.731,
            ),
        ],
        "grid_kwh_total",
        align_to_hour=True,
        state_start=4815.742,
        sum_start=4275.496384846102,
        max_hourly_delta=50.0,
    )

    assert rows == [
        {
            "start": dt.datetime(2026, 6, 24, 19, 0, tzinfo=dt.UTC),
            "state": 4816.99,
            "sum": pytest.approx(4276.744384846102),
        },
        {
            "start": dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
            "state": 4818.731,
            "sum": pytest.approx(4278.485384846102),
        },
    ]


def test_statistics_rows_rebaseline_after_provider_rollback() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=200.0,
                grid_kwh_total=200.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=150.0,
                grid_kwh_total=150.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 2, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=175.0,
                grid_kwh_total=175.0,
            ),
        ],
        "grid_kwh_total",
    )

    # 200 -> 150 is a documented late revision, so the row is emitted with a
    # re-baselined state and the sum only grows by the following increase.
    assert [row["state"] for row in rows] == [200.0, 150.0, 175.0]
    assert [row["sum"] for row in rows] == [0.0, 0.0, 25.0]


def test_statistics_rows_aggregate_rebalanced_rollbacks_in_one_warning(caplog) -> None:
    caplog.set_level(logging.WARNING)

    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=200.0,
                grid_kwh_total=200.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=150.0,
                grid_kwh_total=150.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 2, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=175.0,
                grid_kwh_total=175.0,
            ),
        ],
        "grid_kwh_total",
    )

    messages = [record.getMessage() for record in caplog.records]
    assert [row["state"] for row in rows] == [200.0, 150.0, 175.0]
    assert [row["sum"] for row in rows] == [0.0, 0.0, 25.0]
    assert messages == [
        (
            "Adjusted Astra statistic rows attr=grid_kwh_total negative=0 rollback=0 "
            "rebalanced=1 spike=0"
        )
    ]
    assert all("previous=" not in message and "current=" not in message for message in messages)


def test_statistics_rows_skip_existing_recorder_state_rollbacks() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 21, 16, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=-380.0,
                grid_kwh_total=-380.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 21, 17, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=0.9,
                grid_kwh_total=0.9,
            ),
        ],
        "grid_kwh_total",
        state_start=899.0,
        sum_start=899.0,
    )

    assert rows == []


def test_statistics_rows_resume_after_gap_without_resetting_sum() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 28, 14, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=4869.496,
                grid_kwh_total=4869.496,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 28, 15, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=4870.884,
                grid_kwh_total=4870.884,
            ),
        ],
        "grid_kwh_total",
        state_start=4870.488635076522,
        sum_start=134.9578995426582,
        max_hourly_delta=50.0,
    )

    # The first reading sits 0.99 kWh below the recorder state, which is a
    # plausible revision: it re-baselines without adding energy, and the sum
    # still only grows.
    assert rows == [
        {
            "start": dt.datetime(2026, 6, 28, 14, 0, tzinfo=dt.UTC),
            "state": 4869.496,
            "sum": pytest.approx(134.9578995426582),
        },
        {
            "start": dt.datetime(2026, 6, 28, 15, 0, tzinfo=dt.UTC),
            "state": 4870.884,
            "sum": pytest.approx(136.34589954265812),
        },
    ]


def test_statistics_rows_resume_after_overlap_exceeds_existing_state() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 24, 21, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=5598.5,
                grid_kwh_total=5598.5,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=5609.0,
                grid_kwh_total=5609.0,
            ),
        ],
        "grid_kwh_total",
        state_start=5608.2,
        sum_start=5416.9,
        max_hourly_delta=50.0,
    )

    assert rows == [
        {
            "start": dt.datetime(2026, 6, 24, 21, 0, tzinfo=dt.UTC),
            "state": 5598.5,
            "sum": pytest.approx(5416.9),
        },
        {
            "start": dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC),
            "state": 5609.0,
            "sum": pytest.approx(5427.4),
        },
    ]


def test_statistics_rows_recover_after_a_rejected_rollback() -> None:
    """A skipped implausible drop must still move the baseline.

    The old code left `previous_total` at the stale, higher value, so every
    later reading was rejected against it and the channel stayed frozen after
    one glitched sample.
    """
    readings = [
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 19, hour, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=total,
            grid_kwh_total=total,
        )
        for hour, total in enumerate([10000.0, 10010.0, 5.0, 15.0, 25.0])
    ]

    rows = statistics._statistics_rows(readings, "grid_kwh_total", max_hourly_delta=50.0)

    # 10000 -> 10010 is a normal increase, 10010 -> 5 is rejected as a reset, and
    # the readings after it are emitted again against the new baseline. The two
    # post-reset deltas are real consumption, which is why the sum reaches 30 and
    # not 10: the reset sample itself contributed nothing.
    assert [row["state"] for row in rows] == [10000.0, 10010.0, 15.0, 25.0]
    assert [row["sum"] for row in rows] == [0.0, 10.0, 20.0, 30.0]


def test_statistics_rows_revision_keeps_sum_monotonic() -> None:
    """The review acceptance case: 100.0, 100.5, 95.0, 95.4 -> sum 0.9, state 95.4."""
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, hour, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=total,
                grid_kwh_total=total,
            )
            for hour, total in enumerate([100.0, 100.5, 95.0, 95.4])
        ],
        "grid_kwh_total",
    )

    assert rows[-1]["state"] == pytest.approx(95.4)
    assert rows[-1]["sum"] == pytest.approx(0.9)
    assert [row["sum"] for row in rows] == sorted(row["sum"] for row in rows)


def test_statistics_rows_skip_implausible_hourly_jump() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 21, 15, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=1000.0,
                grid_kwh_total=1000.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 21, 16, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=1380.0,
                grid_kwh_total=1380.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 21, 17, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=1001.0,
                grid_kwh_total=1001.0,
            ),
        ],
        "grid_kwh_total",
        max_hourly_delta=50.0,
    )

    assert [row["state"] for row in rows] == [1000.0, 1001.0]
    assert [row["sum"] for row in rows] == [0.0, 1.0]


def test_statistics_rows_omit_provider_rollback_after_existing_spike() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 22, 14, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                solar_kwh_total=1109.27510315664,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 22, 15, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                solar_kwh_total=763.589,
            ),
        ],
        "solar_kwh_total",
        sum_start=1109.2751031566356,
        state_start=1109.2751031566356,
        max_hourly_delta=50.0,
    )

    assert rows == [
        {
            "start": dt.datetime(2026, 6, 22, 14, 0, tzinfo=dt.UTC),
            "state": pytest.approx(1109.27510315664),
            "sum": pytest.approx(1109.2751031566356),
        },
    ]


def test_statistics_rows_skip_missing_timestamp_or_value() -> None:
    assert (
        statistics._statistics_rows(
            [
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=None,
                    power_w=None,
                    imported_kwh_total=None,
                    grid_kwh_total=100.0,
                )
            ],
            "grid_kwh_total",
        )
        == []
    )
    assert (
        statistics._statistics_rows(
            [
                astra_api.AstraMeterReading(
                    meter_id="meter_1",
                    meter_name="Main meter",
                    timestamp=dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
                    power_w=None,
                    imported_kwh_total=None,
                    grid_kwh_total=None,
                )
            ],
            "grid_kwh_total",
        )
        == []
    )


def test_statistics_rows_skip_missing_timestamp_or_value_mixed_input() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                grid_kwh_total=100.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 19, 2, 0, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                grid_kwh_total=None,
            ),
        ],
        "grid_kwh_total",
    )

    assert len(rows) == 1
    assert rows[0]["state"] == 100.0


def test_interval_hour_start_handles_exact_hour() -> None:
    assert astra_api._interval_hour_start(dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC)) == (
        dt.datetime(2026, 6, 19, 0, 0, tzinfo=dt.UTC)
    )
    assert astra_api._interval_hour_start(dt.datetime(2026, 6, 19, 1, 15, tzinfo=dt.UTC)) == (
        dt.datetime(2026, 6, 19, 1, 0, tzinfo=dt.UTC)
    )


def test_statistics_ids_match_suggested_entity_ids() -> None:
    """The historical fallback still matches the suggested object ids.

    On a single-meter entry the object id is unchanged, so the statistic id the
    importer falls back to is the same one the sensor suggests.
    """
    descriptions = {d.key: d for d in astra_sensor.SENSOR_DESCRIPTIONS}
    for channel, object_id in {
        "imported_energy": "astra_grid_energy",
        "solar_energy": "astra_solar_energy",
        "total_energy": "astra_total_energy",
        "current_month_total_cost": "astra_current_month_total_cost",
        "current_year_total_energy": "astra_current_year_total_energy",
        "grid_price": "astra_grid_energy_price",
    }.items():
        assert f"sensor.{descriptions[channel].key}" == f"sensor.{channel}"
        assert (
            astra_coordinator._statistic_id_for(object(), "meter_1a2b3c4d", channel)
            == f"sensor.{object_id}"
        )


def test_unsmoothed_diagnostic_sensors_are_not_imported_to_recorder_statistics() -> None:
    assert "unsmoothed_imported_energy" not in statistics.STATISTIC_CHANNELS
    assert "unsmoothed_solar_energy" not in statistics.STATISTIC_CHANNELS
    assert "unsmoothed_total_energy" not in statistics.STATISTIC_CHANNELS


def test_lifetime_cost_total_sensors_are_imported_to_recorder_statistics() -> None:
    assert statistics.STATISTIC_CHANNELS["grid_energy_cost_total"].value_attr == (
        "grid_cost_total_gross_eur"
    )
    assert statistics.STATISTIC_CHANNELS["solar_energy_cost_total"].value_attr == (
        "solar_cost_total_gross_eur"
    )
    assert statistics.STATISTIC_CHANNELS["total_energy_cost_total"].value_attr == (
        "total_cost_total_gross_eur"
    )


def test_lifetime_cost_total_sensors_keep_state_class_for_existing_statistics() -> None:
    cost_descriptions = {
        description.key: description
        for description in astra_sensor.SENSOR_DESCRIPTIONS
        if description.key
        in {"grid_energy_cost_total", "solar_energy_cost_total", "total_energy_cost_total"}
    }

    assert set(cost_descriptions) == {
        "grid_energy_cost_total",
        "solar_energy_cost_total",
        "total_energy_cost_total",
    }
    assert all(
        description.state_class == astra_sensor.SensorStateClass.TOTAL
        for description in cost_descriptions.values()
    )


def test_deferred_recorder_fallback_total_sensors_remain_available() -> None:
    reading = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=None,
        power_w=None,
        imported_kwh_total=5523.159996,
        grid_kwh_total=5523.159996,
        solar_kwh_total=1279.350281,
        total_kwh=6802.510277,
        grid_cost_total_gross_eur=1932.3328,
        raw={"source": "recorder_fallback"},
    )
    coordinator = types.SimpleNamespace(
        data={"meter": reading},
        api_status="deferred",
    )
    descriptions = {description.key: description for description in astra_sensor.SENSOR_DESCRIPTIONS}

    energy_sensor = astra_sensor.AstraEnergySensor(
        coordinator,
        "meter",
        descriptions["imported_energy"],
    )
    cost_sensor = astra_sensor.AstraEnergySensor(
        coordinator,
        "meter",
        descriptions["grid_energy_cost_total"],
    )
    price_sensor = astra_sensor.AstraEnergySensor(
        coordinator,
        "meter",
        descriptions["grid_price"],
    )

    assert energy_sensor.native_value == pytest.approx(5523.159996)
    assert cost_sensor.native_value == pytest.approx(1932.3328)
    assert energy_sensor.available is True
    assert cost_sensor.available is True
    assert price_sensor.available is True


def test_sensor_device_name_and_object_id_are_unique_per_meter() -> None:
    def reading(meter_id, raw_meter_id):
        return astra_api.AstraMeterReading(
            meter_id=meter_id,
            meter_name="Astra Energy Meter",
            timestamp=dt.datetime(2026, 6, 20, 12, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=1.0,
            grid_kwh_total=1.0,
            raw={"raw_meter_id": raw_meter_id},
            raw_meter_id=raw_meter_id,
        )

    first_id = "meter_1a2b3c4d"
    second_id = "meter_9f2c14e5"

    single = types.SimpleNamespace(data={first_id: reading(first_id, "SN-A")}, api_status="ok")
    pair = types.SimpleNamespace(
        data={
            first_id: reading(first_id, "SN-A"),
            second_id: reading(second_id, "SN-B"),
        },
        api_status="ok",
    )
    descriptions = {d.key: d for d in astra_sensor.SENSOR_DESCRIPTIONS}

    single_sensor = astra_sensor.AstraEnergySensor(
        single, first_id, descriptions["imported_energy"]
    )
    first_sensor = astra_sensor.AstraEnergySensor(
        pair, first_id, descriptions["imported_energy"]
    )
    second_sensor = astra_sensor.AstraEnergySensor(
        pair, second_id, descriptions["imported_energy"]
    )

    # A single meter keeps the historical object id so existing entity ids and
    # statistic ids do not move.
    assert single_sensor._attr_suggested_object_id == "astra_grid_energy"
    assert first_sensor._attr_suggested_object_id == "astra_grid_energy_2b3c4d"
    assert second_sensor._attr_suggested_object_id == "astra_grid_energy_2c14e5"
    assert first_sensor._attr_suggested_object_id != second_sensor._attr_suggested_object_id

    # The name is derived from the meter id, because the provider serial is
    # absent on recorder fallback readings and must not rename the device.
    assert single_sensor.device_info["name"] == "Astra Energy Meter 2b3c4d"
    assert first_sensor.device_info["name"] == "Astra Energy Meter 2b3c4d"
    assert second_sensor.device_info["name"] == "Astra Energy Meter 2c14e5"
    assert first_sensor.device_info["name"] != second_sensor.device_info["name"]
    assert first_sensor.device_info["serial_number"] == "SN-A"
    assert second_sensor.device_info["serial_number"] == "SN-B"


def test_statistic_id_falls_back_to_the_historical_object_id(monkeypatch) -> None:
    # Without an entity registry (this test environment) the historical id is
    # the only safe answer; the registry lookup is exercised by Home Assistant.
    assert (
        astra_coordinator._statistic_id_for(object(), "meter_a", "imported_energy")
        == "sensor.astra_grid_energy"
    )


def test_statistic_id_of_an_unregistered_second_meter_does_not_take_the_first_id() -> None:
    assert (
        astra_coordinator._statistic_id_for(
            object(), "meter_1a2c14e5", "imported_energy", multi_meter=True
        )
        == "sensor.astra_grid_energy_2c14e5"
    )


def test_diagnostics_redact_credentials_written_into_the_status_dict() -> None:
    """The status dict is published verbatim, so the URL inside it must be clean."""
    coordinator = types.SimpleNamespace(
        setup_state="ready",
        last_update_success=True,
        last_error=None,
        api_status="ok",
        response_class=None,
        last_successful_source="browser_proxy",
        last_successful_at=None,
        deferred_failures=0,
        deferred_backoff_until=None,
        transient_failures=0,
        web_session_status={"status": "disabled"},
        browser_proxy_status={"status": "ok", "url": "http://proxy:secret@10.0.0.5:43104"},
        data={},
    )
    entry = types.SimpleNamespace(
        version=2,
        minor_version=1,
        data={},
        options={},
        runtime_data=coordinator,
    )

    payload = asyncio.run(astra_diagnostics.async_get_config_entry_diagnostics(None, entry))

    # The redaction happens where the status is recorded; the diagnostics payload
    # must not contain the raw value even if a caller stores it.
    assert "secret" not in json.dumps(payload)


def test_diagnostics_redact_proxy_credentials_and_report_setup_state() -> None:
    raw_reading = astra_api.AstraMeterReading(
        meter_id="meter_a",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 20, 12, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=12.5,
        grid_kwh_total=12.5,
    )
    coordinator = types.SimpleNamespace(
        setup_state="ready",
        last_update_success=True,
        last_error=None,
        api_status="ok",
        response_class=None,
        last_successful_source="mobile",
        last_successful_at=dt.datetime(2026, 6, 20, 12, 0, tzinfo=dt.UTC),
        deferred_failures=0,
        deferred_backoff_until=None,
        transient_failures=2,
        web_session_status={"status": "disabled"},
        browser_proxy_status={"status": "disabled"},
        data={"meter_a": raw_reading},
    )
    entry = types.SimpleNamespace(
        version=2,
        minor_version=1,
        data={
            "username": "user@example.test",
            "password": "secret",
            "browser_proxy_url": "http://proxy:secret@10.0.0.5:43104",
        },
        options={
            "browser_proxy_url": "http://proxy:secret@10.0.0.5:43104",
            "poll_interval": 3600,
        },
        runtime_data=coordinator,
    )

    payload = asyncio.run(astra_diagnostics.async_get_config_entry_diagnostics(None, entry))
    serialized = json.dumps(payload)

    assert payload["entry"]["version"] == 2
    assert payload["entry"]["minor_version"] == 1
    assert payload["setup_state"] == "ready"
    assert payload["transient_failures"] == 2
    assert payload["entry"]["data"]["browser_proxy_url"] == "http://10.0.0.5:43104"
    assert payload["entry"]["options"]["browser_proxy_url"] == "http://10.0.0.5:43104"
    assert "secret" not in serialized
    assert payload["entry"]["data"]["password"] == "**REDACTED**"


def test_api_status_sensor_is_unavailable_before_first_update() -> None:
    coordinator = types.SimpleNamespace(
        api_status="unknown",
        config_entry=types.SimpleNamespace(entry_id="entry"),
    )
    description = next(
        description
        for description in astra_sensor.COORDINATOR_SENSOR_DESCRIPTIONS
        if description.key == "api_status"
    )

    sensor = astra_sensor.AstraCoordinatorSensor(coordinator, description)

    assert sensor.native_value is None


def test_last_successful_source_enum_covers_runtime_sources() -> None:
    description = next(
        description
        for description in astra_sensor.COORDINATOR_SENSOR_DESCRIPTIONS
        if description.key == "last_successful_source"
    )

    assert {"mobile", "recorder", "browser_proxy"}.issubset(set(description.options))


def test_diagnostic_status_enums_cover_fallback_states() -> None:
    descriptions = {
        description.key: description
        for description in astra_sensor.COORDINATOR_SENSOR_DESCRIPTIONS
    }
    assert {
        "unknown",
        "browser_proxy",
        "deferred",
        "invalid_auth",
        "unavailable",
        "protocol_error",
    }.issubset(
        set(descriptions["api_status"].options)
    )
    assert {"not_configured", "login_required", "invalid_response", "no_data"}.issubset(
        set(descriptions["web_session_status"].options)
    )
    assert {"idle", "unauthorized", "rejected"}.issubset(
        set(descriptions["browser_proxy_status"].options)
    )


def test_deferred_provider_total_sensors_remain_unavailable() -> None:
    reading = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=None,
        power_w=None,
        imported_kwh_total=5523.159996,
        grid_kwh_total=5523.159996,
        solar_kwh_total=1279.350281,
        total_kwh=6802.510277,
        raw={"source": "mobile"},
    )
    coordinator = types.SimpleNamespace(
        data={"meter": reading},
        api_status="deferred",
    )
    description = next(
        description
        for description in astra_sensor.SENSOR_DESCRIPTIONS
        if description.key == "imported_energy"
    )

    sensor = astra_sensor.AstraEnergySensor(coordinator, "meter", description)

    assert sensor.available is False


def test_ok_total_sensors_remain_available() -> None:
    reading = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 26, 10, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=5523.159996,
        grid_kwh_total=5523.159996,
        solar_kwh_total=1279.350281,
        total_kwh=6802.510277,
        raw={"source": "mobile"},
    )
    coordinator = types.SimpleNamespace(
        data={"meter": reading},
        api_status="ok",
    )
    description = next(
        description
        for description in astra_sensor.SENSOR_DESCRIPTIONS
        if description.key == "imported_energy"
    )

    energy_sensor = astra_sensor.AstraEnergySensor(coordinator, "meter", description)

    assert energy_sensor.available is True


def test_monotonic_reading_repairs_observed_provider_split_rollback() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 21, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=4784.3,
        grid_kwh_total=4784.3,
        solar_kwh_total=748.839,
        total_kwh=5533.139,
        grid_price_gross_eur_per_kwh=0.34986,
        solar_price_gross_eur_per_kwh=0.2499,
        grid_cost_total_gross_eur=1673.8352,
        solar_cost_total_gross_eur=187.1349,
        total_cost_total_gross_eur=1860.9701,
    )
    provider = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=4783.599,
        grid_kwh_total=4783.599,
        solar_kwh_total=763.589,
        total_kwh=5547.188,
        grid_price_gross_eur_per_kwh=0.34986,
        solar_price_gross_eur_per_kwh=0.2499,
        raw={"action": "get_mtr_lzs"},
    )

    repaired = astra_api.monotonic_reading(provider, previous)

    assert repaired.grid_kwh_total == 4784.3
    assert repaired.imported_kwh_total == 4784.3
    assert repaired.solar_kwh_total == 763.589
    assert repaired.total_kwh == 5547.889
    assert repaired.grid_cost_total_gross_eur == 1673.8352
    assert repaired.solar_cost_total_gross_eur == 190.8209
    assert repaired.total_cost_total_gross_eur == 1864.6561
    assert repaired.raw["monotonic_repair"]["provider_grid_kwh_total"] == 4783.599


def test_monotonic_reading_does_not_reprice_lifetime_cost_on_tariff_change() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 21, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        grid_price_gross_eur_per_kwh=0.30,
        grid_cost_total_gross_eur=30.0,
        solar_price_gross_eur_per_kwh=0.20,
        solar_cost_total_gross_eur=4.0,
        total_cost_total_gross_eur=34.0,
    )
    provider = replace(
        previous,
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        grid_price_gross_eur_per_kwh=0.50,
        grid_cost_total_gross_eur=50.0,
        solar_price_gross_eur_per_kwh=0.40,
        solar_cost_total_gross_eur=8.0,
        total_cost_total_gross_eur=58.0,
    )

    current = astra_api.monotonic_reading(provider, previous)

    assert current.grid_cost_total_gross_eur == 30.0
    assert current.solar_cost_total_gross_eur == 4.0
    assert current.total_cost_total_gross_eur == 34.0


def test_monotonic_reading_charges_only_positive_delta_at_current_tariff() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 21, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        grid_price_gross_eur_per_kwh=0.30,
        grid_cost_total_gross_eur=30.0,
        solar_price_gross_eur_per_kwh=0.20,
        solar_cost_total_gross_eur=4.0,
        total_cost_total_gross_eur=34.0,
    )
    provider = replace(
        previous,
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        imported_kwh_total=102.0,
        grid_kwh_total=102.0,
        solar_kwh_total=21.0,
        total_kwh=123.0,
        grid_price_gross_eur_per_kwh=0.50,
        grid_cost_total_gross_eur=51.0,
        solar_price_gross_eur_per_kwh=0.40,
        solar_cost_total_gross_eur=8.4,
        total_cost_total_gross_eur=59.4,
    )

    current = astra_api.monotonic_reading(provider, previous)

    assert current.grid_cost_total_gross_eur == 31.0
    assert current.solar_cost_total_gross_eur == 4.4
    assert current.total_cost_total_gross_eur == 35.4


def test_monotonic_reading_preserves_cost_baseline_on_counter_reset() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 21, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        grid_price_gross_eur_per_kwh=0.30,
        grid_cost_total_gross_eur=30.0,
        solar_price_gross_eur_per_kwh=0.20,
        solar_cost_total_gross_eur=4.0,
        total_cost_total_gross_eur=34.0,
    )
    provider = replace(
        previous,
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        imported_kwh_total=90.0,
        grid_kwh_total=90.0,
        solar_kwh_total=19.0,
        total_kwh=109.0,
        grid_price_gross_eur_per_kwh=0.50,
        grid_cost_total_gross_eur=45.0,
        solar_price_gross_eur_per_kwh=0.40,
        solar_cost_total_gross_eur=7.6,
        total_cost_total_gross_eur=52.6,
    )

    current = astra_api.monotonic_reading(provider, previous)

    assert current.grid_kwh_total == 100.0
    assert current.solar_kwh_total == 20.0
    assert current.grid_cost_total_gross_eur == 30.0
    assert current.solar_cost_total_gross_eur == 4.0
    assert current.total_cost_total_gross_eur == 34.0


def test_monotonic_reading_keeps_consistent_provider_reading() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=10.0,
        grid_kwh_total=10.0,
        solar_kwh_total=5.0,
        total_kwh=15.0,
    )

    assert astra_api.monotonic_reading(provider, None) is provider


def test_monotonic_reading_advances_same_month_context_when_fallback_omits_it() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 27, 12, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        raw_grid_kwh_total=110.0,
        grid_price_gross_eur_per_kwh=0.35,
        solar_price_gross_eur_per_kwh=0.25,
        current_month_grid_kwh=40.0,
        current_month_solar_kwh=10.0,
        current_month_total_kwh=50.0,
        current_month_raw_grid_kwh=45.0,
        autarky_percent=20.0,
        pv_co2_savings_t=0.1,
    )
    fallback = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 28, 12, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=103.0,
        grid_kwh_total=103.0,
        solar_kwh_total=21.5,
        total_kwh=124.5,
        raw_grid_kwh_total=114.0,
        grid_price_gross_eur_per_kwh=0.35,
        solar_price_gross_eur_per_kwh=0.25,
        raw={"source": "browser_proxy"},
    )

    repaired = astra_api.monotonic_reading(fallback, previous)

    assert repaired.current_month_grid_kwh == 43.0
    assert repaired.current_month_solar_kwh == 11.5
    assert repaired.current_month_total_kwh == 54.5
    assert repaired.current_month_raw_grid_kwh == 49.0
    assert repaired.current_month_grid_cost_gross_eur == 15.05
    assert repaired.current_month_solar_cost_gross_eur == 2.875
    assert repaired.current_month_total_cost_gross_eur == 17.925
    assert repaired.autarky_percent == 20.0
    assert repaired.pv_co2_savings_t == 0.1
    assert repaired.raw["period_context_repair"]["same_month"] is True


def test_monotonic_reading_does_not_carry_month_context_across_month_boundary() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        # 23:45 on June 30 in Europe/Berlin is 21:45 UTC.
        timestamp=dt.datetime(2026, 6, 30, 21, 45, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        current_month_grid_kwh=40.0,
        current_month_solar_kwh=10.0,
        current_month_total_kwh=50.0,
        current_year_grid_kwh=400.0,
        current_year_solar_kwh=100.0,
        current_year_total_kwh=500.0,
    )
    fallback = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 30, 22, 15, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=101.0,
        grid_kwh_total=101.0,
        solar_kwh_total=20.5,
        total_kwh=121.5,
    )

    repaired = astra_api.monotonic_reading(fallback, previous)

    assert repaired.current_month_grid_kwh is None
    assert repaired.current_month_solar_kwh is None
    assert repaired.current_month_total_kwh is None
    assert repaired.current_year_grid_kwh == 401.0
    assert repaired.current_year_solar_kwh == 100.5
    assert repaired.current_year_total_kwh == 501.5


def test_monotonic_reading_uses_provider_local_year_boundary() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        # Jan 1 00:30 Berlin, still the same provider-local year as current.
        timestamp=dt.datetime(2025, 12, 31, 23, 30, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        current_year_grid_kwh=40.0,
        current_year_solar_kwh=10.0,
        current_year_total_kwh=50.0,
    )
    current = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2025, 12, 31, 23, 45, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=101.0,
        grid_kwh_total=101.0,
        solar_kwh_total=20.5,
        total_kwh=121.5,
    )

    repaired = astra_api.monotonic_reading(current, previous)

    assert repaired.current_year_grid_kwh == 41.0
    assert repaired.current_year_solar_kwh == 10.5
    assert repaired.current_year_total_kwh == 51.5


def test_period_cost_repair_preserves_explicit_zero_cost() -> None:
    reading = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 1, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        grid_price_gross_eur_per_kwh=0.35,
        current_month_grid_kwh=0.0,
        current_month_grid_cost_gross_eur=0.0,
    )

    repaired = astra_api._reading_with_period_costs(reading)

    assert repaired.current_month_grid_cost_gross_eur == 0.0


def test_recorder_baseline_repairs_restart_provider_split_rollback() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 22, 13, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=4783.599,
        grid_kwh_total=4783.599,
        solar_kwh_total=763.589,
        total_kwh=5547.188,
        grid_price_gross_eur_per_kwh=0.34986,
        solar_price_gross_eur_per_kwh=0.2499,
    )
    baseline = astra_coordinator._baseline_reading_from_statistics(
        provider,
        {
            "sensor.astra_grid_energy": 4784.3,
            "sensor.astra_solar_energy": 748.839,
            "sensor.astra_total_energy": 5533.139,
        },
    )

    assert baseline is not None
    repaired = astra_api.monotonic_reading(provider, baseline)

    assert repaired.grid_kwh_total == pytest.approx(4784.3)
    assert repaired.solar_kwh_total == pytest.approx(763.589)
    assert repaired.total_kwh == pytest.approx(5547.889)
    assert repaired.raw["monotonic_repair"]["provider_grid_kwh_total"] == 4783.599
    assert repaired.raw["monotonic_repair"]["previous_grid_kwh_total"] == 4784.3


def test_recorder_baseline_preserves_cost_across_restart_and_tariff_change() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 22, 13, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=100.0,
        grid_kwh_total=100.0,
        solar_kwh_total=20.0,
        total_kwh=120.0,
        grid_price_gross_eur_per_kwh=0.50,
        solar_price_gross_eur_per_kwh=0.40,
        grid_cost_total_gross_eur=50.0,
        solar_cost_total_gross_eur=8.0,
        total_cost_total_gross_eur=58.0,
    )
    baseline = astra_coordinator._baseline_reading_from_statistics(
        provider,
        {
            "sensor.astra_grid_energy": 100.0,
            "sensor.astra_solar_energy": 20.0,
            "sensor.astra_total_energy": 120.0,
            "sensor.astra_grid_energy_cost_total": 30.0,
            "sensor.astra_solar_energy_cost_total": 4.0,
            "sensor.astra_total_energy_cost_total": 34.0,
        },
    )

    assert baseline is not None
    repaired = astra_api.monotonic_reading(provider, baseline)

    assert baseline.grid_cost_total_gross_eur == 30.0
    assert baseline.solar_cost_total_gross_eur == 4.0
    assert baseline.total_cost_total_gross_eur == 34.0
    assert repaired.grid_cost_total_gross_eur == 30.0
    assert repaired.solar_cost_total_gross_eur == 4.0
    assert repaired.total_cost_total_gross_eur == 34.0


def test_recorder_baseline_returns_none_without_statistics() -> None:
    reading = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=None,
        power_w=None,
        imported_kwh_total=None,
    )

    assert astra_coordinator._baseline_reading_from_statistics(reading, {}) is None


def test_recorder_baseline_uses_maximum_state_when_latest_is_polluted() -> None:
    assert astra_coordinator._max_statistic_states(
        {
            "sensor.astra_grid_energy": [
                {"state": 4784.3},
                {"state": 4783.599},
            ],
            "sensor.astra_solar_energy": [
                {"state": 748.839},
                {"state": 763.589},
            ],
            "sensor.astra_total_energy": [
                {"state": 5533.139},
                {"state": 5547.188},
            ],
        }
    ) == {
        "sensor.astra_grid_energy": 4784.3,
        "sensor.astra_solar_energy": 763.589,
        "sensor.astra_total_energy": 5547.188,
    }


def test_recorder_baseline_ignores_observed_one_hour_astra_spike() -> None:
    assert astra_coordinator._max_statistic_states(
        {
            "sensor.astra_grid_energy": [
                {"start": 1782565200000, "state": 4704.49785211269},
                {"start": 1782568800000, "state": 4849.144},
            ],
            "sensor.astra_solar_energy": [
                {"start": 1782565200000, "state": 699.399147887309},
                {"start": 1782568800000, "state": 817.222},
            ],
            "sensor.astra_total_energy": [
                {"start": 1782565200000, "state": 5403.897},
                {"start": 1782568800000, "state": 5666.366},
            ],
        }
    ) == {
        "sensor.astra_grid_energy": 4704.49785211269,
        "sensor.astra_solar_energy": 699.399147887309,
        "sensor.astra_total_energy": 5403.897,
    }


def test_recorder_baseline_ignores_observed_long_gap_catchup_spike() -> None:
    assert astra_coordinator._max_statistic_states(
        {
            "sensor.astra_total_energy": [
                {"start": 1781456400.0, "state": 5403.8969999999972},
                {"start": 1782565200.0, "state": 5403.897},
                {"start": 1782568800.0, "state": 5666.366},
            ],
        }
    ) == {
        "sensor.astra_total_energy": 5403.897,
    }


def test_recorder_baseline_logs_repeated_implausible_rows_once(caplog) -> None:
    caplog.set_level(logging.WARNING)

    assert astra_coordinator._max_statistic_states(
        {
            "sensor.astra_total_energy": [
                {"start": 1781456400.0, "state": 5403.8969999999972},
                {"start": 1782565200.0, "state": 5403.897},
                {"start": 1782568800.0, "state": 5666.366},
                {"start": 1782572400.0, "state": 5800.0},
            ],
        }
    ) == {
        "sensor.astra_total_energy": 5403.897,
    }

    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        (
            "Ignoring implausible Astra recorder baseline rows "
            "statistic=sensor.astra_total_energy count=2"
        )
    ]
    assert all("previous=" not in message and "current=" not in message for message in messages)


def test_recorder_baseline_rejects_implausible_polluted_counter_jump() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 22, 13, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=4783.599,
        grid_kwh_total=4783.599,
        solar_kwh_total=763.589,
        total_kwh=5547.188,
    )
    baseline = astra_coordinator._baseline_reading_from_statistics(
        provider,
        {
            "sensor.astra_grid_energy": 4784.3,
            "sensor.astra_solar_energy": 1109.27510315664,
            "sensor.astra_total_energy": 5892.87410315664,
        },
    )

    assert baseline is not None
    repaired = astra_api.monotonic_reading(provider, baseline)

    assert repaired.grid_kwh_total == pytest.approx(4784.3)
    assert repaired.solar_kwh_total == pytest.approx(763.589)
    assert repaired.total_kwh == pytest.approx(5547.889)


def test_recorder_baseline_holds_large_consistent_provider_rollback() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 25, 22, 31, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=5296.932767,
        grid_kwh_total=5296.932767,
        solar_kwh_total=1120.833126,
        total_kwh=6417.765893,
        grid_price_gross_eur_per_kwh=0.34986,
        solar_price_gross_eur_per_kwh=0.2499,
    )
    baseline = astra_coordinator._baseline_reading_from_statistics(
        provider,
        {
            "sensor.astra_grid_energy": 5523.159996,
            "sensor.astra_solar_energy": 1279.350281,
            "sensor.astra_total_energy": 6802.510277,
        },
    )

    assert baseline is not None
    repaired = astra_api.monotonic_reading(provider, baseline)

    assert repaired.grid_kwh_total == pytest.approx(5523.159996)
    assert repaired.solar_kwh_total == pytest.approx(1279.350281)
    assert repaired.total_kwh == pytest.approx(6802.510277)
    assert repaired.raw["monotonic_repair"]["provider_grid_kwh_total"] == pytest.approx(
        5296.932767
    )


def test_recorder_baseline_derives_small_grid_rollback_from_cost_statistics() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="TEST_TOTAL/0",
        meter_name="Strom",
        timestamp=dt.datetime(2026, 6, 22, 13, 0, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=4783.599,
        grid_kwh_total=4783.599,
        solar_kwh_total=763.589,
        total_kwh=5547.188,
        grid_price_gross_eur_per_kwh=0.34986,
        solar_price_gross_eur_per_kwh=0.2499,
    )
    baseline = astra_coordinator._baseline_reading_from_statistics(
        provider,
        {
            "sensor.astra_grid_energy": 4783.599,
            "sensor.astra_grid_energy_cost_total": 1673.8352,
            "sensor.astra_solar_energy": 763.589,
            "sensor.astra_solar_energy_cost_total": 277.2078,
            "sensor.astra_total_energy": 5547.188,
        },
    )

    assert baseline is not None
    repaired = astra_api.monotonic_reading(provider, baseline)

    assert repaired.grid_kwh_total == pytest.approx(4784.3)
    assert repaired.solar_kwh_total == pytest.approx(763.589)
    assert repaired.total_kwh == pytest.approx(5547.889)


def test_monotonic_reading_keeps_consistent_split_total_without_previous() -> None:
    provider = astra_api.AstraMeterReading(
        meter_id="meter",
        meter_name="Astra Energy Meter",
        timestamp=dt.datetime(2026, 6, 22, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=10.0,
        grid_kwh_total=10.0,
        solar_kwh_total=5.0,
        total_kwh=14.0,
    )

    repaired = astra_api.monotonic_reading(provider, None)

    assert repaired.grid_kwh_total == 10.0
    assert repaired.solar_kwh_total == 5.0
    assert repaired.total_kwh == 15.0


def test_statistics_channels_include_historical_derived_metrics() -> None:
    for channel in (
        "raw_grid_energy",
        "grid_price",
        "solar_price",
        "tax_rate",
        "autarky",
        "pv_co2_savings",
    ):
        assert channel in statistics.STATISTIC_CHANNELS


def test_quarter_hour_statistics_skip_partial_period_metrics() -> None:
    channels = statistics.STATISTIC_CHANNELS

    assert "imported_energy" in channels
    assert "solar_energy" in channels
    assert "total_energy" in channels
    assert "grid_price" in channels
    assert "current_month_total_energy" not in channels
    assert "current_month_total_cost" not in channels
    assert "current_year_total_energy" not in channels
    assert "current_year_total_cost" not in channels


def test_period_and_unsmoothed_entities_do_not_opt_into_recorder_statistics() -> None:
    descriptions = {description.key: description for description in astra_sensor.SENSOR_DESCRIPTIONS}
    for key in (
        "unsmoothed_imported_energy",
        "unsmoothed_solar_energy",
        "unsmoothed_total_energy",
        "current_month_grid_energy",
        "current_month_solar_energy",
        "current_month_total_energy",
        "current_month_grid_cost",
        "current_month_solar_cost",
        "current_month_total_cost",
        "current_year_grid_energy",
        "current_year_solar_energy",
        "current_year_total_energy",
        "current_year_raw_grid_energy",
        "current_year_grid_cost",
        "current_year_solar_cost",
        "current_year_total_cost",
    ):
        assert descriptions[key].state_class is None
        assert key not in statistics.STATISTIC_CHANNELS


def test_measurement_statistics_are_not_sum_statistics() -> None:
    assert not statistics.STATISTIC_CHANNELS["grid_price"].has_sum
    assert statistics.STATISTIC_CHANNELS["grid_price"].has_mean


def test_sum_statistics_rows_allow_period_resets() -> None:
    rows = statistics._statistics_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 30, 23, 45, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                current_month_total_kwh=400.0,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 7, 1, 0, 15, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                current_month_total_kwh=0.5,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 7, 1, 0, 30, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                current_month_total_kwh=0.8,
            ),
        ],
        "current_month_total_kwh",
        allow_reset=True,
    )

    assert [row["state"] for row in rows] == [400.0, 0.5, 0.8]
    assert [row["sum"] for row in rows] == [0.0, 0.5, 0.8]


def test_state_and_mean_statistics_rows_shape_values() -> None:
    rows = statistics._statistics_point_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 6, 30, 23, 45, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                current_month_total_kwh=400.0,
                tax_rate=0.19,
            ),
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 7, 1, 0, 15, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                current_month_total_kwh=0.5,
                tax_rate=0.19,
            ),
        ],
        "current_month_total_kwh",
        row_key="state",
        align_to_hour=True,
    )
    tax_rows = statistics._statistics_point_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 7, 1, 0, 15, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                tax_rate=0.19,
            )
        ],
        "tax_rate",
        row_key="state",
        value_multiplier=100.0,
    )
    mean_rows = statistics._statistics_point_rows(
        [
            astra_api.AstraMeterReading(
                meter_id="meter_1",
                meter_name="Main meter",
                timestamp=dt.datetime(2026, 7, 1, 0, 15, tzinfo=dt.UTC),
                power_w=None,
                imported_kwh_total=None,
                tax_rate=0.19,
            )
        ],
        "tax_rate",
        row_key="mean",
        value_multiplier=100.0,
    )
    missing_timestamp = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=None,
        power_w=None,
        imported_kwh_total=None,
        current_month_total_kwh=999.0,
        tax_rate=0.19,
    )
    missing_value = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 7, 1, 0, 30, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=None,
        current_month_total_kwh=None,
        tax_rate=None,
    )

    assert [row["state"] for row in rows] == [400.0, 0.5]
    assert all(row["sum"] is None for row in rows)
    assert tax_rows[0]["state"] == 19.0
    assert mean_rows[0]["mean"] == 19.0
    assert "state" not in mean_rows[0]
    assert (
        statistics._statistics_point_rows(
            [missing_timestamp], "current_month_total_kwh", row_key="state"
        )
        == []
    )
    assert (
        statistics._statistics_point_rows([missing_value], "current_month_total_kwh", row_key="state")
        == []
    )
    assert statistics._statistics_point_rows([missing_timestamp], "tax_rate", row_key="mean") == []
    assert statistics._statistics_point_rows([missing_value], "tax_rate", row_key="mean") == []


def test_statistics_helpers_shape_batches_and_sparse_rows() -> None:
    class FakeStatisticData:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    start = dt.datetime(2026, 7, 1, tzinfo=dt.UTC)

    assert statistics._batches([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert statistics._statistic_data(
        FakeStatisticData,
        {"start": start, "state": 1.0, "sum": None},
    ).kwargs == {"start": start, "state": 1.0, "sum": None}
    assert statistics._statistic_data(
        FakeStatisticData,
        {"start": start, "mean": 19.0},
    ).kwargs == {"start": start, "mean": 19.0}


class FakeResponse:
    def __init__(
        self,
        text: str,
        status: int = 200,
        content_type: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._text = text
        self._raw = text.encode("utf-8")
        self.status = status
        self.headers = dict(headers or {})
        if content_type:
            self.headers["Content-Type"] = content_type

    async def __aenter__(self):
        return self

    async def __aexit__(self, _exc_type, _exc, _tb):
        return False

    async def text(self, *_args, **_kwargs) -> str:
        return self._text

    async def read(self) -> bytes:
        return self._raw

    def get_encoding(self) -> str:
        return "utf-8"


class FakeSession:
    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[tuple[tuple, dict]] = []

    def post(self, *_args, **_kwargs):
        self.calls.append((_args, _kwargs))
        if self.error is not None:
            raise self.error
        return self.response


class EndpointSession:
    def __init__(self, responses: dict[str, list[FakeResponse]]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def post(self, url, **_kwargs):
        self.calls.append(url)
        return self.responses[url].pop(0)


class FakeGetSession:
    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


def _verified_response(
    body: str,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> FakeResponse:
    return FakeResponse(body + astra_api._md5(body), status=status, headers=headers)


def test_post_raw_at_url_wraps_unreachable_api() -> None:
    client = astra_api.AstraClient(
        FakeSession(error=OSError("network down")),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(astra_api.AstraApiError, match="network down"):
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))


def test_post_raw_at_url_reports_http_errors() -> None:
    client = astra_api.AstraClient(
        FakeSession(response=_verified_response("nope", status=500)),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(astra_api.AstraApiError, match="Astra HTTP 500"):
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))


@pytest.mark.parametrize("status", [429, 503])
def test_post_raw_at_url_preserves_bounded_retry_after(status: int) -> None:
    client = astra_api.AstraClient(
        FakeSession(
            response=_verified_response(
                "busy", status=status, headers={"Retry-After": "600"}
            )
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(astra_api.AstraRateLimitError) as raised:
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))
    assert raised.value.status == status
    assert raised.value.retry_after == astra_api._MAX_RETRY_AFTER_SECONDS


def test_retry_after_malformed_header_is_ignored() -> None:
    response = _verified_response(
        "busy", status=429, headers={"Retry-After": "later, maybe"}
    )
    client = astra_api.AstraClient(
        FakeSession(response=response),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(astra_api.AstraRateLimitError) as raised:
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))
    assert raised.value.retry_after is None


def test_retry_after_date_and_invalid_numeric_values(monkeypatch) -> None:
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 6, 20, 12, 0, tzinfo=tz)

    monkeypatch.setattr(astra_api, "datetime", FixedDateTime)
    monkeypatch.setattr(
        astra_api,
        "parsedate_to_datetime",
        lambda _value: FixedDateTime(2026, 6, 20, 12, 0, 2),
    )
    assert astra_api._retry_after_seconds(
        types.SimpleNamespace(headers={"Retry-After": "date"})
    ) == 2
    assert astra_api._retry_after_seconds(
        types.SimpleNamespace(headers={"Retry-After": "-1"})
    ) is None
    assert astra_api._retry_after_seconds(
        types.SimpleNamespace(headers={"Retry-After": "NaN"})
    ) is None


def test_rate_limit_does_not_probe_the_next_mobile_endpoint() -> None:
    first_url = "https://limited.example.test/csandroid.php"
    second_url = "https://other.example.test/csios.php"
    session = EndpointSession(
        {
            first_url: [_verified_response("busy", status=429, headers={"Retry-After": "2"})],
            second_url: [_verified_response("12345")],
        }
    )
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url=f"{first_url},{second_url}",
    )

    with pytest.raises(astra_api.AstraRateLimitError):
        asyncio.run(client._post_action("auth_login", s_sid="sid"))
    assert session.calls == [first_url]


def test_rate_limit_request_cancellation_is_not_swallowed() -> None:
    client = astra_api.AstraClient(
        FakeSession(error=asyncio.CancelledError()),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))


def test_post_raw_at_url_uses_bounded_request_timeout() -> None:
    session = FakeSession(response=_verified_response("ok"))
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    assert asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"})) == "ok"
    assert session.calls[0][1]["timeout"] == astra_api.DEFAULT_REQUEST_TIMEOUT


def test_post_raw_at_url_rejects_short_and_bad_checksum_responses() -> None:
    short_client = astra_api.AstraClient(
        FakeSession(response=FakeResponse("short")),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraProtocolError, match="too short"):
        asyncio.run(short_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    html_client = astra_api.AstraClient(
        FakeSession(
            response=FakeResponse(
                "<html><body>login page without checksum suffix</body></html>"
            )
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraProtocolError, match="HTML response"):
        asyncio.run(html_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    json_client = astra_api.AstraClient(
        FakeSession(
            response=FakeResponse(
                '{"auth": "1", "data": [], "message": "missing checksum suffix"}'
            )
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    assert asyncio.run(json_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"})) == (
        '{"auth": "1", "data": [], "message": "missing checksum suffix"}'
    )

    text_client = astra_api.AstraClient(
        FakeSession(response=FakeResponse("service unavailable without checksum suffix")),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraProtocolError, match="plain text response"):
        asyncio.run(text_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    checksum_client = astra_api.AstraClient(
        FakeSession(response=FakeResponse("body" + "0" * 32)),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraProtocolError, match="checksum"):
        asyncio.run(checksum_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))


def test_post_action_falls_back_between_mobile_endpoints() -> None:
    bad_url = "https://bad.example.test/csandroid.php"
    good_url = "https://good.example.test/csios.php"
    session = EndpointSession(
        {
            bad_url: [FakeResponse("")],
            good_url: [
                _verified_response("12345"),
                _verified_response(json.dumps({"auth": "1"})),
            ],
        }
    )
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url=f"{bad_url},{good_url}",
    )

    result = asyncio.run(client._post_action("auth_login", s_sid="sid"))

    assert json.loads(result) == {"auth": "1"}
    assert session.calls == [bad_url, good_url, good_url]


def test_post_action_reports_sanitized_deferred_response_metadata() -> None:
    first_url = "https://bad.example.test/csandroid.php"
    second_url = "https://also-bad.example.test/csios.php"
    session = EndpointSession(
        {
            first_url: [FakeResponse("")],
            second_url: [FakeResponse("")],
        }
    )
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url=f"{first_url},{second_url}",
    )
    client._base_urls = [first_url, second_url]

    with pytest.raises(astra_api.AstraDeferredDataError) as raised:
        asyncio.run(client._post_action("get_mtr_akt", s_sid="sid"))

    message = str(raised.value)
    assert "Astra action get_mtr_akt" in message
    assert "trying 2 endpoint(s)" in message
    assert "response_bytes=0" in message
    assert "secret" not in message
    assert "sid" not in message


def test_deferred_response_metadata_uses_wire_bytes_and_safe_content_type() -> None:
    client = astra_api.AstraClient(
        FakeSession(
            response=FakeResponse("ä", content_type="application/json; secret=value")
        ),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    with pytest.raises(astra_api.AstraDeferredDataError) as raised:
        asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    message = str(raised.value)
    assert "response_bytes=2" in message
    assert "content_type=json" in message
    assert "secret=value" not in message


def test_safe_content_type_uses_fixed_labels() -> None:
    assert astra_api._safe_content_type(types.SimpleNamespace(headers={"Content-Type": "text/html"})) == "html"
    assert astra_api._safe_content_type(types.SimpleNamespace(headers={"Content-Type": "text/plain"})) == "text"
    assert astra_api._safe_content_type(types.SimpleNamespace(headers={"Content-Type": "image/png"})) == "other"
    assert astra_api._safe_content_type(types.SimpleNamespace(headers={})) == "unknown"


def test_post_action_preserves_auth_rejection_over_later_endpoint_failure() -> None:
    first_url = "https://auth.example.test/csandroid.php"
    second_url = "https://network.example.test/csios.php"

    class AuthThenNetworkSession:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def post(self, url, **_kwargs):
            self.calls.append(url)
            if url == first_url:
                return _verified_response("unauthorized", status=401)
            raise OSError("network down")

    session = AuthThenNetworkSession()
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="not-real-password",
        base_url=f"{first_url},{second_url}",
    )
    client._authenticated = True

    with pytest.raises(astra_api.AstraSessionExpiredError):
        asyncio.run(client._post_action("auth_login", s_sid="sid"))

    assert session.calls == [first_url]
    assert client._authenticated is False


def test_login_stores_overview_rows_and_clears_them_on_failure() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    async def login_ok(*_args, **_kwargs):
        return json.dumps(
            {
                "auth": "1",
                "immo_sel": "4^1",
                "data": [
                    {
                        "v01": "str_mtr_vbo_vb_strom_gesbez",
                        "v02": "10.5",
                        "v03": "kWh",
                    }
                ],
            }
        )

    client._post_action = login_ok
    asyncio.run(client.async_login())
    assert client._login_overview == {
        "data": [
            {
                "v01": "str_mtr_vbo_vb_strom_gesbez",
                "v02": "10.5",
                "v03": "kWh",
            }
        ]
    }

    async def login_failed(*_args, **_kwargs):
        return json.dumps({"auth": "0"})

    client._post_action = login_failed
    with pytest.raises(astra_api.AstraInvalidCredentialsError):
        asyncio.run(client.async_login())
    assert client._login_overview is None


def test_login_overview_rows_are_consumed_once() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._login_overview = {
        "data": [
            {"v01": "str_mtr_vbo_vb_strom_gesbez", "v02": "12.5", "v03": "kWh"},
            {"v01": "str_mtr_vbo_strom_t2", "v02": "2.5", "v03": "kWh"},
            {"v01": "str_mtr_vbo_autarkiegrad", "v02": "20", "v03": "%"},
        ]
    }
    calls: list[str] = []

    async def fake_get_json(action, **_overrides):
        calls.append(action)
        return {"data": []}

    client._get_json = fake_get_json

    metrics = asyncio.run(client._read_overview_metrics())
    assert calls == []
    assert metrics["current_year_total_kwh"] == 12.5
    assert metrics["current_year_solar_kwh"] == 2.5
    assert metrics["current_year_grid_kwh"] == 10.0
    assert metrics["autarky_percent"] == 20.0
    assert client._login_overview is None
    assert client._overview_metrics_cache is not None

    assert asyncio.run(client._read_overview_metrics()) == metrics
    assert calls == []

    client._overview_metrics_cache = None
    assert asyncio.run(client._read_overview_metrics()) == {}
    assert calls == ["get_mtr_vb_overview"]


def test_overview_metrics_cache_expires_at_year_boundary() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._overview_metrics_cache = (
        2020,
        dt.datetime.now(dt.UTC),
        {"current_year_total_kwh": 1.0},
    )
    calls: list[str] = []

    async def fake_get_json(action, **_overrides):
        calls.append(action)
        return {"data": []}

    client._get_json = fake_get_json

    assert asyncio.run(client._read_overview_metrics()) == {}
    assert calls == ["get_mtr_vb_overview"]


def test_live_refresh_skips_energy_balance_when_meter_rows_have_split() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )
    client._authenticated = True
    calls: list[str] = []

    def reading(*, solar: float | None):
        return astra_api.AstraMeterReading(
            meter_id="meter",
            meter_name="Meter",
            timestamp=None,
            power_w=None,
            imported_kwh_total=100.0,
            grid_kwh_total=80.0,
            solar_kwh_total=solar,
            total_kwh=100.0,
            raw_grid_kwh_total=80.0,
        )

    async def latest_stand():
        calls.append("lzs")
        return [reading(solar=20.0)]

    async def energy_balance():
        calls.append("eb")
        return {}

    async def overview():
        calls.append("overview")
        return {}

    async def monthly():
        calls.append("monthly")
        return {}

    client._read_latest_meter_stands = latest_stand
    client._read_energy_balance_values = energy_balance
    client._read_overview_metrics = overview
    client._read_monthly_metrics = monthly

    readings = asyncio.run(client.async_get_meters())
    assert readings[0].solar_kwh_total == 20.0
    assert calls == ["lzs", "overview", "monthly"]

    calls.clear()

    async def latest_stand_without_solar():
        calls.append("lzs")
        return [reading(solar=None)]

    client._read_latest_meter_stands = latest_stand_without_solar
    asyncio.run(client.async_get_meters())
    assert calls == ["lzs", "overview", "monthly", "eb"]


def test_login_reports_protocol_and_auth_errors() -> None:
    protocol_client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    async def bad_json(*_args, **_kwargs):
        return "not-json"

    protocol_client._post_action = bad_json
    with pytest.raises(astra_api.AstraProtocolError, match="not JSON"):
        asyncio.run(protocol_client.async_login())

    auth_client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    async def auth_failed(*_args, **_kwargs):
        return json.dumps({"auth": "0"})

    auth_client._post_action = auth_failed
    with pytest.raises(astra_api.AstraAuthError, match="authentication failed"):
        asyncio.run(auth_client.async_login())


def test_login_preserves_safe_provider_reason_without_credentials() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )

    async def auth_failed(*_args, **_kwargs):
        return json.dumps(
            {
                "auth": "0",
                "message": "Invalid password=not-real-password for user@example.test",
            }
        )

    client._post_action = auth_failed
    with pytest.raises(astra_api.AstraInvalidCredentialsError) as raised:
        asyncio.run(client.async_login())

    assert "Invalid" in str(raised.value)
    assert "not-real-password" not in str(raised.value)
    assert "user@example.test" not in str(raised.value)


def test_error_text_sanitizer_redacts_compound_credential_fields() -> None:
    message = (
        "access_token=access-value refresh_token=refresh-value "
        'browser_proxy_token=proxy-value "access_token":"quoted-value" '
        '"refresh_token": "quoted-refresh"'
    )

    sanitized = astra_api._sanitize_error_text(message)

    assert "access-value" not in sanitized
    assert "refresh-value" not in sanitized
    assert "proxy-value" not in sanitized
    assert "quoted-value" not in sanitized
    assert "quoted-refresh" not in sanitized

    assert "xy" not in astra_api._sanitize_error_text("provider said xy", ("xy",))
    for authorization in (
        "Authorization: Bearer abc123",
        '"Authorization":"Bearer abc123"',
        "'Authorization': 'Bearer abc123'",
    ):
        assert "abc123" not in astra_api._sanitize_error_text(authorization)


def test_login_without_explicit_auth_status_is_protocol_error() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )

    async def malformed(*_args, **_kwargs):
        return json.dumps({"message": "temporary backend response"})

    client._post_action = malformed
    with pytest.raises(astra_api.AstraProtocolError, match="valid auth status"):
        asyncio.run(client.async_login())


def test_authenticated_endpoint_distinguishes_expired_session() -> None:
    client = astra_api.AstraClient(
        object(),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )
    client._authenticated = True

    async def expired(*_args, **_kwargs):
        return json.dumps({"auth": "0", "error": "session expired"})

    client._post_action = expired
    with pytest.raises(astra_api.AstraSessionExpiredError, match="session expired"):
        asyncio.run(client._get_json("get_mtr_lzs"))
    assert client._authenticated is False


def test_mobile_request_classifies_network_http_and_auth_failures() -> None:
    network_client = astra_api.AstraClient(
        FakeSession(error=OSError("network down")),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraNetworkError):
        asyncio.run(network_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    http_client = astra_api.AstraClient(
        FakeSession(response=_verified_response("server error", status=503)),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )
    with pytest.raises(astra_api.AstraHttpError):
        asyncio.run(http_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

    auth_client = astra_api.AstraClient(
        FakeSession(response=_verified_response("unauthorized", status=401)),
        username="user@example.test",
        password="not-real-password",
        base_url="https://example.test",
    )
    auth_client._authenticated = True
    with pytest.raises(astra_api.AstraSessionExpiredError):
        asyncio.run(auth_client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))
    assert auth_client._authenticated is False


def test_unauthenticated_http_auth_status_is_not_stored_credential_rejection() -> None:
    for status in (401, 403):
        client = astra_api.AstraClient(
            FakeSession(response=_verified_response("unauthorized", status=status)),
            username="user@example.test",
            password="not-real-password",
            base_url="https://example.test",
        )

        with pytest.raises(astra_api.AstraHttpError, match=f"Astra HTTP {status}"):
            asyncio.run(client._post_raw_at_url("https://example.test", {"s_action": "get_ts"}))

        assert client._authenticated is False


def test_reporting_error_payload() -> None:
    payload = reporting.error_payload(RuntimeError("boom"))
    assert payload["type"] == "RuntimeError"
    assert payload["message"] == "boom"
    assert "timestamp" in payload


def test_reporting_deferred_payload_exposes_safe_transport_metadata() -> None:
    error = astra_api.AstraDeferredDataError(
        "Astra action get_mtr_akt returned deferred data after trying 2 endpoint(s): "
        "Astra response is too short; http_status=200; response_bytes=0; content_type=html"
    )
    payload = reporting.error_payload(error)
    assert payload["type"] == "AstraDeferredDataError"
    assert payload["http_status"] == "200"
    assert payload["response_bytes"] == "0"
    assert payload["content_type"] == "html"
    assert payload["endpoint_attempts"] == "2"
    assert payload["deferred_reason"] == "empty_or_untrusted_payload"


def test_reporting_count_summary() -> None:
    assert reporting.summarize_counts({"b": 2, "a": 1}) == "a: 1, b: 2"
    assert reporting.summarize_counts({}) == "no readings"


def test_web_graph_parser_and_classifier() -> None:
    html = (
        '<area TITLE="Gesamtbezug ist 100,50 kWh um 21.06.2026 12:15:00">'
        '<area TITLE="Gesamtbezug ist 0,50 kWh um 21.06.2026 12:15:00">'
    )

    points = web_session.parse_graph_points(html)

    assert len(points) == 1
    assert points[0].cumulative_kwh == 100.5
    assert points[0].interval_kwh == 0.5
    assert web_session.classify_web_response(html, len(points)) == ("ok", None)


def test_web_graph_parser_skips_unusable_values() -> None:
    assert web_session.parse_graph_points(
        '<area TITLE="Gesamtbezug ist - kWh um 21.06.2026 12:15:00">'
    ) == []
    assert web_session.parse_graph_points(
        '<area TITLE="Gesamtbezug ist -1,00 kWh um 21.06.2026 12:15:00">'
    ) == []


@pytest.mark.parametrize(
    ("html", "status"),
    [
        ('<form><div class="g-recaptcha"></div></form>', "login_required"),
        ("Ihre session ist abgelaufen", "expired"),
        ("", "invalid_response"),
        ("<html>no graph data here</html>", "no_data"),
    ],
)
def test_web_response_classifier_reports_actionable_states(html: str, status: str) -> None:
    classified, message = web_session.classify_web_response(html, 0)

    assert classified == status
    if status != "invalid_response":
        assert message


def test_web_session_check_reports_missing_configuration() -> None:
    status = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(),
            session_id="",
            cookie="",
        )
    )

    assert status.status == "not_configured"
    assert asdict(status)["status"] == "not_configured"


def test_web_session_check_reports_incomplete_configuration() -> None:
    missing_session = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(),
            session_id="",
            cookie="sid=secret",
        )
    )
    assert missing_session.status == "missing_session_id"

    missing_cookie = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(),
            session_id="abc",
            cookie="",
            graph_id="test_graph",
        )
    )
    assert missing_cookie.status == "missing_cookie"

    missing_graph = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(),
            session_id="abc",
            cookie="sid=secret",
            graph_id="",
        )
    )
    assert missing_graph.status == "missing_graph_id"


def test_web_session_check_reports_unreachable_and_logged_out() -> None:
    unreachable = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(error=OSError("network down")),
            session_id="abc",
            cookie="sid=secret",
            graph_id="test_graph",
        )
    )
    assert unreachable.status == "unreachable"
    assert "network down" in unreachable.message

    logged_out = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(response=FakeResponse('<form action="csloginw.php">Passwort</form>')),
            session_id="abc",
            cookie="sid=secret",
            graph_id="test_graph",
        )
    )
    assert logged_out.status == "login_required"


def test_web_session_check_reports_http_errors() -> None:
    status = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(response=FakeResponse("server error", status=503)),
            session_id="abc",
            cookie="sid=secret",
            graph_id="test_graph",
        )
    )

    assert status.status == "unreachable"
    assert status.message == "Astra web graph returned HTTP 503"
    assert status.response_bytes == len("server error")


def test_web_session_check_classifies_rejected_stored_session() -> None:
    status = asyncio.run(
        web_session.async_check_web_session(
            FakeGetSession(response=FakeResponse("unauthorized", status=401)),
            session_id="session-id",
            cookie="sid=not-real-cookie",
            graph_id="test_graph",
        )
    )

    assert status.status == "login_required"
    assert "HTTP 401" in status.message
    assert "not-real-cookie" not in status.message


def test_browser_proxy_errors_redact_token_like_values() -> None:
    with pytest.raises(browser_proxy.AstraBrowserProxyError) as raised:
        browser_proxy.parse_browser_proxy_payload(
            {"ok": False, "error": "token=not-real-token"}
        )

    assert "not-real-token" not in str(raised.value)
    assert "<redacted>" in str(raised.value)

    with pytest.raises(browser_proxy.AstraBrowserProxyAuthError):
        browser_proxy.parse_browser_proxy_payload({"ok": False, "error": "unauthorized"})


def test_browser_proxy_uses_long_but_bounded_timeout() -> None:
    class JsonResponse(FakeResponse):
        async def json(self, **_kwargs):
            return {"ok": False, "error": "unauthorized"}

    session = FakeGetSession(response=JsonResponse("{}"))
    with pytest.raises(browser_proxy.AstraBrowserProxyAuthError):
        asyncio.run(
            browser_proxy.async_fetch_browser_proxy_readings(
                session,
                url="http://proxy.example.test:43104",
                token="dummy-token",
            )
        )
    assert session.calls[0][1]["timeout"] == browser_proxy.DEFAULT_BROWSER_PROXY_REQUEST_TIMEOUT
    assert browser_proxy.DEFAULT_BROWSER_PROXY_REQUEST_TIMEOUT == 60


def test_web_session_check_reports_valid_cookie_session() -> None:
    html = (
        '<area TITLE="Gesamtbezug ist 100,50 kWh um 21.06.2026 12:15:00">'
        '<area TITLE="Gesamtbezug ist 0,50 kWh um 21.06.2026 12:15:00">'
    )
    session = FakeGetSession(response=FakeResponse(html))

    status = asyncio.run(
        web_session.async_check_web_session(
            session,
            session_id="abc",
            cookie="sid=secret",
            graph_id="test_graph",
        )
    )

    assert status.status == "ok"
    assert status.point_count == 1
    assert session.calls[0][1]["headers"]["Cookie"] == "sid=secret"


def test_nonnegative_delta_clamps_meter_rollback() -> None:
    assert astra_api._nonnegative_delta(10.5, 10.0) == pytest.approx(0.5)
    assert astra_api._nonnegative_delta(9.5, 10.0) == 0.0
    assert astra_api._nonnegative_delta(None, 10.0) is None
    assert astra_api._nonnegative_delta(10.0, None) is None


def test_statistics_import_rows_drop_lower_sum_with_rising_state() -> None:
    rows = [
        {
            "start": dt.datetime(2026, 6, 25, 22, 0, tzinfo=dt.UTC),
            "state": 5525.0,
            "sum": 4980.0,
        },
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5526.0,
            "sum": 4984.0,
        },
    ]

    assert statistics._nondecreasing_statistics_rows(
        rows,
        value_attr="grid_kwh_total",
        state_start=5524.0,
        sum_start=4983.0,
    ) == [
        {
            "start": dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
            "state": 5526.0,
            "sum": 4984.0,
        },
    ]


def test_elapsed_statistic_hours_falls_back_without_datetimes() -> None:
    assert statistics._elapsed_statistic_hours(None, dt.datetime(2026, 6, 25, tzinfo=dt.UTC)) == 1.0
    assert statistics._elapsed_statistic_hours(dt.datetime(2026, 6, 25, tzinfo=dt.UTC), None) == 1.0
    assert statistics._elapsed_statistic_hours(
        dt.datetime(2026, 6, 25, 21, 0, tzinfo=dt.UTC),
        dt.datetime(2026, 6, 25, 23, 0, tzinfo=dt.UTC),
    ) == 2.0


def test_statistic_bucket_is_none_for_incomplete_readings() -> None:
    without_value = astra_api.AstraMeterReading(
        meter_id="meter_1",
        meter_name="Main meter",
        timestamp=dt.datetime(2026, 6, 24, 20, 15, tzinfo=dt.UTC),
        power_w=None,
        imported_kwh_total=None,
        grid_kwh_total=None,
    )

    assert statistics._statistic_bucket(
        without_value,
        "grid_kwh_total",
        align_to_hour=True,
    ) is None


def test_readings_after_existing_start_skips_gaps_and_matching_state() -> None:
    readings = [
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4812.0,
            grid_kwh_total=4812.0,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 24, 23, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=None,
            grid_kwh_total=None,
        ),
        astra_api.AstraMeterReading(
            meter_id="meter_1",
            meter_name="Main meter",
            timestamp=dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC),
            power_w=None,
            imported_kwh_total=4813.5,
            grid_kwh_total=4813.5,
        ),
    ]

    kept = statistics._readings_after_existing_start(
        readings,
        "grid_kwh_total",
        existing_start=dt.datetime(2026, 6, 24, 20, 0, tzinfo=dt.UTC),
        existing_state=4812.0,
        align_to_hour=True,
    )

    assert [reading.timestamp for reading in kept] == [
        dt.datetime(2026, 6, 25, 5, 0, tzinfo=dt.UTC),
    ]
    assert kept[0].grid_kwh_total == 4813.5


def test_statistic_start_from_rows_without_usable_rows() -> None:
    assert statistics._statistic_start_from_rows([]) == {}
    assert statistics._statistic_start_from_rows(
        [{"start": dt.datetime(2026, 6, 24, 17, 0, tzinfo=dt.UTC), "state": None, "sum": None}]
    ) == {}


def _interval_baseline_with_states(monkeypatch, states: dict) -> object:
    async def statistic_starts(_hass, _statistic_ids, _start, *, require_sum=False):
        return states

    monkeypatch.setattr(statistics, "_async_statistic_starts", statistic_starts)
    monkeypatch.setattr(statistics, "_meter_id_from_entity_registry", lambda _hass: "meter_1")
    coordinator = types.SimpleNamespace(
        data={},
        config_entry=types.SimpleNamespace(options={}),
    )
    return asyncio.run(
        statistics._async_interval_start_baseline(
            object(),
            coordinator,
            dt.datetime(2026, 6, 20, 18, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 25, 16, 0, tzinfo=dt.UTC),
        )
    )


def test_interval_start_baseline_derives_total_from_grid_and_solar(monkeypatch) -> None:
    baseline = _interval_baseline_with_states(
        monkeypatch,
        {
            "sensor.astra_grid_energy": {
                "state": 4772.637,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
            "sensor.astra_solar_energy": {
                "state": 762.957,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
        },
    )

    assert baseline is not None
    assert baseline.total_kwh == pytest.approx(5535.594)
    assert baseline.grid_kwh_total == 4772.637


def test_interval_start_baseline_derives_grid_from_total_and_solar(monkeypatch) -> None:
    baseline = _interval_baseline_with_states(
        monkeypatch,
        {
            "sensor.astra_solar_energy": {
                "state": 762.957,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
            "sensor.astra_total_energy": {
                "state": 5535.594,
                "start": dt.datetime(2026, 6, 20, 23, 0, tzinfo=dt.UTC),
            },
        },
    )

    assert baseline is not None
    assert baseline.grid_kwh_total == pytest.approx(4772.637)
    assert baseline.total_kwh == 5535.594


def test_interval_start_baseline_is_none_without_recorder_states(monkeypatch) -> None:
    assert _interval_baseline_with_states(monkeypatch, {}) is None


def test_post_action_serializes_timestamp_and_action_pairs() -> None:
    """Concurrent callers must not overlap provider requests."""

    class SlowSession:
        def __init__(self) -> None:
            self.active = 0
            self.max_active = 0

        def post(self, _url, **_kwargs):
            session = self

            class Response(FakeResponse):
                async def __aenter__(self):
                    session.active += 1
                    session.max_active = max(session.max_active, session.active)
                    await asyncio.sleep(0)
                    return self

                async def __aexit__(self, exc_type, exc, tb):
                    session.active -= 1
                    return await super().__aexit__(exc_type, exc, tb)

            return Response(_verified_response("123")._text)

    session = SlowSession()
    client = astra_api.AstraClient(
        session,
        username="user@example.test",
        password="secret",
        base_url="https://example.test",
    )

    async def run_pair() -> None:
        await asyncio.gather(
            client._post_action("first", value="1"),
            client._post_action("second", value="2"),
        )

    asyncio.run(run_pair())
    assert session.max_active == 1


def test_large_recorder_recovery_rejects_browser_widget_spike() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter", meter_name="meter", timestamp=None, power_w=None,
        imported_kwh_total=5795.0, grid_kwh_total=5795.0,
        solar_kwh_total=1265.0, total_kwh=7060.0,
        raw={"source": "recorder_fallback"},
    )
    reading = astra_api.AstraMeterReading(
        meter_id="meter", meter_name="meter", timestamp=dt.datetime.now(dt.UTC), power_w=None,
        imported_kwh_total=6119.0, grid_kwh_total=6119.0,
        solar_kwh_total=1366.0, total_kwh=7485.0,
        raw={"source": "browser_proxy", "proxy_source": "astra_web_widget"},
    )
    assert astra_coordinator._is_recorder_fallback_recovery(reading, previous) is False


def test_large_recorder_recovery_accepts_validated_interval_source() -> None:
    previous = astra_api.AstraMeterReading(
        meter_id="meter", meter_name="meter", timestamp=None, power_w=None,
        imported_kwh_total=5795.0, grid_kwh_total=5795.0,
        solar_kwh_total=1265.0, total_kwh=7060.0,
        raw={"source": "recorder_fallback"},
    )
    reading = astra_api.AstraMeterReading(
        meter_id="meter", meter_name="meter", timestamp=dt.datetime.now(dt.UTC), power_w=None,
        imported_kwh_total=6119.0, grid_kwh_total=6119.0,
        solar_kwh_total=1366.0, total_kwh=7485.0,
        raw={"action": "get_mtr_eb", "interval_total_kwh": 1.0},
    )
    assert astra_coordinator._is_recorder_fallback_recovery(reading, previous) is True
