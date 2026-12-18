# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Poliscope QGIS Plugin integrates municipal planning data from German council information systems (Ratsinformationssysteme) into QGIS. It provides semantic and keyword search, focus regions with new-results tracking, and bookmarking for council meetings, proposals, and documents.

**Requirements:** QGIS 3.22+, Python 3.7+, valid Poliscope API key

## Architecture

### Core Components

- **`poliscope_plugin.py`** — Main plugin class (`PoliscopePlugin`). Handles QGIS integration, UI event binding, and coordinates between API and UI. Contains three tabs: Gespeicherte Suchen, Suche, Merkliste. User-facing texts call focus regions "Gespeicherte Suchen" (singular "gespeicherte Suche"); code, widget names and API keep `focusregion`.

- **`api/poliscopeAPI.py`** — API client (`PoliscopeAPI`) and typed data models. Communicates with `api.poliscope.de/v2` using Bearer token auth. Returns `ResultGroup` / `ChunkHit` objects from the vector search API.

- **`ui/`** — Qt widgets loaded from `.ui` files via `uic.loadUi()`. Main dockwidget defined in `poliscope_plugin_dockwidget_base.ui`.

- **`utils/utils.py`** — Static utility methods for coordinate transforms (EPSG:4326), date formatting, score display, breadcrumb building, and SVG rendering.

### Key Patterns

- Settings stored via `QSettings("PoliscopePlugin")` — API key persists in QGIS settings
- Tab-specific state: each tab maintains `results_*` (full result list), `displayedCount_*` (how many shown), separate filter state
- Client-side batching: API returns all results at once; "Mehr laden" reveals next 50 from the cached list
- Coordinate transforms use `QgsCoordinateTransform` between project CRS and EPSG:4326 for API calls

### Data Model

The v2 API uses a grouped result structure:

- `ResultGroup` — one source item (meeting, proposal, or document), contains top 3 `ChunkHit`s and a `ResultContext`
- `ChunkHit` — a matching text chunk with score, text, chunkType, and optional highlights (character offset pairs for keyword matches)
- `ResultContext` — entity name, level, parents[], location, date, and a reference to the source meeting/proposal/document
- `Focusregion` — saved search subscription with team membership, `lastVisit`, and `newResultsCount`
- `Meeting` / `Proposal` — full detail objects returned by `get_meeting()` / `get_proposal()`

### API

Base URL: `https://api.poliscope.de/v2`  
Auth: `Authorization: Bearer {api_key}` header

Key endpoints:
- `GET /search` — semantic/keyword search, returns `ResultGroup[]` + `MapPoint[]`
- `GET /focusregions/{id}/results` — run a saved focus region search
- `POST /focusregions/{id}/visit` — mark visited, resets `newResultsCount`
- `GET /meetings/{id}?detail=full` — full meeting detail including agenda items and documents
- `GET /proposals/{id}?detail=full` — full proposal detail
- `GET /meetings/bookmarked` — user's bookmarked meetings
- `POST /meetings/{id}/bookmark` / `DELETE /meetings/{id}/bookmark` — add/remove bookmark
- `GET /health` — returns `data.minCompatibleClientVersions.qgis-plugin` (minimum compatible plugin version). Like all v2 endpoints, wraps the payload in a `{data, meta}` envelope.

### Version Check

On startup, `get_qgis_plugin_version()` fetches the minimum compatible version from `/v2/health` (`data.minCompatibleClientVersions.qgis-plugin`). It is compared against the local version in `metadata.txt` using semver tuple comparison. If outdated, all three tab lists show `ListWrongPluginVersionErrorWidget` and all refresh buttons are disabled.

### Networking / Proxy / TLS

All HTTP goes through QGIS' network stack: `PoliscopeAPI._request(method, path, params, json)` wraps `QgsBlockingNetworkRequest` (on `QgsNetworkAccessManager`) and returns a `_Response` (`status_code`, `json()`, `text`, `content`, `qt_error`, `error_category`). `requests` is no longer used. The plugin therefore inherits the QGIS settings under Einstellungen → Optionen → Netzwerk: proxy (system proxy/PAC, proxy authentication), SSL exceptions, trusted authorities and the network timeout (QGIS default 60 s; the plugin does not override it). Qt reads the OS certificate store, so the former vendored `truststore` / `_OSTrustAdapter` were removed.

Key validation goes through `PoliscopeAPI.check_key()`, which returns `"ok" | "invalid" | "tls" | "proxy" | "unreachable"` derived from `QNetworkReply.NetworkError` and the HTTP status. Qt error code, HTTP status and error text are always logged under the "Poliscope" tag. `openOptions` maps the status to distinct user messages.

## Development

### Building Resources

Compile Qt resources after modifying `resources.qrc`:
```bash
pyrcc5 resources.qrc -o resources_rc.py
```

### Creating Release ZIP

Run `python build_release.py` from the repo root. The script copies the repo to `../poliscope_qgis_plugin/` (excluding `.git/`, `.claude/`, `.github/`, `.vscode/`, `__pycache__/`, `CLAUDE.md`, `HANDOVER.md`, `build_release.py` itself, `*.pyc`, and similar dev-only files) and packages it as `../poliscope_qgis_plugin.zip` — ready for upload to plugins.qgis.org. If exclusion rules need to change, edit `EXCLUDE_PATTERNS` in `build_release.py`.

Before building, bump `version=` in `metadata.txt` and prepend a one-line entry to the `changelog=` block (keep it generic — no implementation details).

### UI Files

UI layout is defined in Qt Designer (`.ui` files). Python code uses `uic.loadUi()` to load them at runtime. Widget names referenced in Python must match `objectName` in Qt Designer exactly.

Small, targeted edits by hand are fine: changing, adding or removing `<property>` entries (e.g. `enabled`, `checked`, `text`, `toolTip`) on existing widgets. Keep the file's CRLF line endings and indentation, and make sure it is still well-formed XML. Structural changes (new widgets, layout changes, moving items between layouts, grid row/column changes) belong in Qt Designer. Prefer fixing static widget state in the `.ui` over overriding it in Python.

### Testing

**Automated UI check (real QGIS):** `python dev/run_ui_test.py [--query "a||b"] [--project C:/Users/kolja/Documents/Testprojekt.qgz] [--details N] [--api-key-file PATH]` (each query runs twice: all sources and documents only; `--details` = detail dialogs captured per search) starts the installed QGIS LTR (`C:\Program Files\QGIS 3.44.15`, override via `QGIS_BIN`) with a separate profile `poliscope-dev`, loads the plugin straight from this repo via a directory junction, runs `dev/ui_snapshot.py` inside QGIS and exits. Output: screenshots of every tab, the expanded search filters, search results and the detail dialog plus `report.json` (checkbox states, captured `api.search` params, result/chunk types, "Poliscope" log messages) in `dev/out/` (gitignored). Without an API key in the dev profile the search step is skipped. `--api-key-file` imports a key into the dev profile once and deletes the file. Extend `dev/ui_snapshot.py` when a change needs a new scenario. `dev/` is excluded from the release ZIP.

**Reviewing a change visually (do this for every UI-affecting change before calling it done):**
1. Run `python dev/run_ui_test.py --project C:/Users/kolja/Documents/Testprojekt.qgz --query "…"` with queries that exercise the change. The dev profile already holds an API key, so the search step runs.
2. Open the relevant PNGs in `dev/out/` with the Read tool and actually look at them (`search_settings.png`, `search_q<i>_<variant>.png`, `detail_q<i>_<variant>_<n>.png`, `tab<i>_*.png`, `qgis_main_window.png`).
3. Check `dev/out/report.json`: `errors` must be empty; `steps.search[].api_params` shows exactly what was sent to `/search`; `log` holds the plugin's "Poliscope" log lines.
4. If the change needs a state the harness doesn't reach yet (another tab, a dialog, a button), extend `dev/ui_snapshot.py` instead of asking the user to click through it.
5. Show the user the key screenshots in the reply (Markdown image with absolute path).

The harness ends QGIS with `os._exit` on purpose: QGIS 3.44 crashes in `~QgisApp → QgsProject::clear` on a regular shutdown with a loaded project. A QGIS crash dialog after a run therefore means the harness was bypassed or changed, not a plugin bug.

**Unit tests:** run with the QGIS Python from a parent dir that exposes the repo as package `poliscope_qgis_plugin` (e.g. a junction), e.g. `"C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" -m unittest poliscope_qgis_plugin.test.test_poliscope_api_network`. System Python lacks `qgis`.

Tests are in `test/` using QGIS test infrastructure with a mock `QgisInterface` (`qgis_interface.py`). Manual testing in QGIS is required for UI behaviour — reload the plugin via Plugin Reloader, then close and reopen the panel to trigger `run()` fresh.
