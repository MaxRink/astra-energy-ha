from __future__ import annotations

import ast
from pathlib import Path


def test_unload_callbacks_do_not_register_task_cancel_directly() -> None:
    """Task.cancel returns bool, which Home Assistant may try to schedule."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "async_on_unload":
            continue
        assert node.args, "async_on_unload callback is missing"
        callback = node.args[0]
        assert not (
            isinstance(callback, ast.Attribute) and callback.attr == "cancel"
        ), "Wrap Task.cancel so the unload callback returns None"


def test_import_statistics_registers_scheduled_backfill() -> None:
    """Configured historical imports must run without manual service calls."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")

    assert "async_track_time_interval" in source
    assert "CONF_IMPORT_STATISTICS" in source
    assert "_async_run_configured_backfill" in source
    assert "max(entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL), 3600)" in source
    assert "_async_background_initial_refresh(coordinator)" in source
    assert "_cancel_initial_refresh" in source
    assert "_cancel_initial_backfill" in source


def test_migration_moves_legacy_default_poll_interval() -> None:
    """Existing entries created with the old default must migrate to hourly polling."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    migrate = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_migrate_entry"
    )
    body = ast.get_source_segment(source, migrate)

    assert "_LEGACY_DEFAULT_POLL_INTERVAL = 900" in source
    assert "options[CONF_POLL_INTERVAL] = DEFAULT_POLL_INTERVAL" in body
    assert "version=CONFIG_ENTRY_VERSION" in body
    # The old in-setup rewrite must be gone: it ran on every start and could not
    # be tested or rolled back.
    assert "_normalize_entry_options" not in source
    setup = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_setup_entry"
    )
    assert "async_migrate_entry" not in ast.get_source_segment(source, setup)


def test_backfill_service_accepts_days_alias() -> None:
    """Manual recovery should accept the short alias used by operators."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")

    assert 'vol.Optional("days")' in source
    assert "days = call.data.get(" in source
    assert "CONF_BACKFILL_DAYS" in source
    assert "_service_value(" not in source
    assert "_async_background_backfill" not in source
    assert "hass.async_create_task(_async_backfill_history(hass, call))" in source


def test_config_flow_shares_option_schema_and_validates_with_login() -> None:
    """Data and options flows must keep one set of option validators."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "config_flow.py"
    ).read_text(encoding="utf-8")

    assert "def _options_schema_fields(" in source
    assert "fields.update(_options_schema_fields(defaults))" in source
    assert "vol.Schema(_options_schema_fields(defaults or {}))" in source
    assert "step=" not in source
    assert "unit=" not in source
    assert "await client.async_login()" in source
    assert "async_get_account_info" not in source


def test_unused_auth_surfaces_are_removed() -> None:
    """Keep the API surface limited to paths used by the integration."""
    api_source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "api.py"
    ).read_text(encoding="utf-8")
    web_source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "web_session.py"
    ).read_text(encoding="utf-8")

    for name in (
        "AstraAccountInfo",
        "AstraApiNotDocumentedError",
        "_last_login_payload",
        "async_get_account_info",
        "self._base_url =",
        "def _post_raw(",
    ):
        assert name not in api_source
    assert "def as_dict(" not in web_source
    assert "AstraWebSessionError" not in web_source


def test_options_flow_auto_reloads_config_entry() -> None:
    """Options changes should not require a Home Assistant restart."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "config_flow.py"
    ).read_text(encoding="utf-8")

    assert "class AstraEnergyOptionsFlow(config_entries.OptionsFlowWithReload):" in source
    assert "data_schema=_options_schema(defaults)" in source
    assert "data_schema=_data_schema(dict(self._config_entry.options))" not in source
    # A rejected proxy URL must re-render the form instead of saving the entry.
    assert "errors[CONF_BROWSER_PROXY_URL] = url_error" in source


def test_setup_treats_missing_stored_credentials_as_reauth() -> None:
    """Stale entries must not fail with a KeyError or start an anonymous client."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")

    assert 'entry.data.get(CONF_USERNAME)' in source
    assert 'entry.data.get(CONF_PASSWORD)' in source
    assert "ConfigEntryAuthFailed(" in source
    assert "reauthenticate the integration" in source


def test_background_refresh_leaves_reauth_to_the_coordinator() -> None:
    """DataUpdateCoordinator.async_refresh swallows ConfigEntryAuthFailed and reauths.

    Home Assistant 2026.11 `_async_refresh` handles the auth failure itself
    (`async_start_reauth_if_available`) and only re-raises when
    `raise_on_auth_failed` is set, which `async_refresh` does not do. The old
    handler could therefore never run; the task must only record the outcome.
    """
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "__init__.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "_async_background_initial_refresh"
    )
    body = ast.get_source_segment(source, function)

    assert not any(
        isinstance(handler.type, ast.Name) and handler.type.id == "ConfigEntryAuthFailed"
        for node in ast.walk(function)
        if isinstance(node, ast.Try)
        for handler in node.handlers
    )
    assert "async_start_reauth" not in body
    assert 'coordinator.setup_state = "ready"' in body
    assert 'coordinator.setup_state = "initial_refresh_failed"' in body


def test_reauth_updates_existing_entry_and_handles_removed_entry() -> None:
    """Reauth must target the original entry, including after stale flow context."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "config_flow.py"
    ).read_text(encoding="utf-8")

    assert 'self.context.get("entry_id")' in source
    assert 'self.async_abort(reason="entry_not_found")' in source
    assert "self.async_update_reload_and_abort(entry, data_updates=merged)" in source
    assert "async_entry_for_domain_unique_id" in source
    assert "existing is None or existing.entry_id != entry.entry_id" in source
    assert "existing.entry_id != entry.entry_id" in source
    assert "errors[\"base\"] = \"already_configured\"" in source


def test_reauth_does_not_abort_when_username_belongs_to_same_entry() -> None:
    """Reauth must allow the entry's own unique ID through the duplicate guard."""
    source = (
        Path(__file__).parents[1] / "custom_components" / "astra_energy" / "config_flow.py"
    ).read_text(encoding="utf-8")

    assert source.count("self._abort_if_unique_id_configured()") == 1
    assert "async_update_reload_and_abort(entry, data_updates=merged)" in source


def test_coordinator_publishes_diagnostics_for_unchanged_fallback_readings() -> None:
    """A browser fallback can refresh diagnostics without changing meter values."""
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "astra_energy"
        / "coordinator.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    coordinator = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "AstraEnergyCoordinator"
    )
    init = next(
        node
        for node in coordinator.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    calls = [
        node
        for node in ast.walk(init)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Call)
        and isinstance(node.func.value.func, ast.Name)
        and node.func.value.func.id == "super"
    ]
    assert any(
        keyword.arg == "always_update"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for call in calls
        for keyword in call.keywords
    )
