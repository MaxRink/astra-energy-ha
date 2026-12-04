# Changelog

Releases are tagged `v<version>`. Each GitHub release has a zip built with
`tools/build_release.py` (the integration under `custom_components/`).
Entries before 0.1.0-alpha.68 are in the GitHub releases only.

## 0.1.0-alpha.72 - 2026-12-04

First full (not pre-release) release since alpha.67. HACS shows it as an
update to everybody on alpha.67. It contains everything of alpha.68 to
alpha.71; read their upgrade notes below before you update from alpha.67.

### Fixed

- Backfill with more than one meter (counted as the sensors count them): a
  second meter whose sensors are not registered yet no longer writes its
  statistics onto the first meter's statistic ids. It uses the
  `_<last 6 of meter id>` ids, as its sensors do.

### Added

- This changelog.

## 0.1.0-alpha.71 - 2026-12-01 (pre-release)

Acts on the 2026-11-30 review findings (#79).

- Config entries migrate to version 2 once: a legacy 900 s poll interval
  becomes 3600 s. A downgrade to alpha.70 or older afterwards fails to set up
  the entry; take a backup first.
- Devices are named "Astra Energy Meter <last 6 of meter id>" unless renamed.
- Statistics are matched to the registered entity id. Meters added later in a
  multi-meter setup get a `_<suffix>` object id.
- A downward provider counter revision re-baselines instead of being skipped.
  Rollbacks beyond the plausibility guard are still skipped.
- The browser proxy URL has no default any more; saved URLs are kept. The
  options flow rejects an enabled proxy with an empty or invalid URL.
- Transient failures retry with a jittered 5 min to 1 h backoff.
- Diagnostics redact proxy credentials and add `setup_state` and
  `transient_failures`.
- One Astra action is bounded to 45 s across endpoints. A rate limit or auth
  failure stops the rest of a history window; an incomplete window imports
  nothing instead of leaving a hole.

## 0.1.0-alpha.70 - 2026-11-01 (pre-release)

- Matches the current Astra Cockpit login: the mobile API uses the full,
  case-sensitive email address for `s_sid`.
- Reuses the `auth_login` overview rows and caches the slow current-year and
  current-month metrics for six hours.
- Skips the live `get_mtr_eb` request when `get_mtr_lzs` already has the
  total/T1/T2 split. A steady-state hourly poll uses one data action instead
  of four.
- Browser fallback waits for the asynchronous reCAPTCHA callback before it
  captures the session; `/login` reports the real cookie and session state.
- `tools/build_release.py` builds a reproducible HACS release zip.
- Live API documentation in `docs/api-live-2026-11-01.md`.

## 0.1.0-alpha.69 - 2026-10-17 (pre-release)

- Fallback diagnostics publish even when the readings are unchanged.
- The history graph request sends the complete date range, also after a
  route merge.
- Parses the current and the prefixed Astra graph tooltip markup.
- Live browser-proxy session recovery, with the recovery gates restored.

## 0.1.0-alpha.68 - 2026-10-15 (pre-release)

- Rejects uncorroborated browser-widget values as evidence for a large
  recorder-baseline recovery.
- The large recovery path needs timestamped `get_mtr_eb` interval data.
- Browser-proxy health stays observable while provider or browser operations
  run; persistent browser session probes are throttled.
- Normal provider rollback correction is unchanged.
