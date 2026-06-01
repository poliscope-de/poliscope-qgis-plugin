# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Poliscope QGIS Plugin integrates municipal planning data from German council information systems (Ratsinformationssysteme) into QGIS. It provides semantic and keyword search, focus regions with new-results tracking, and bookmarking for council meetings, proposals, and documents.

**Requirements:** QGIS 3.0+, Python 3.7+, valid Poliscope API key

## Architecture

### Core Components

- **`poliscope_plugin.py`** — Main plugin class (`PoliscopePlugin`). Handles QGIS integration, UI event binding, and coordinates between API and UI. Contains three tabs: Fokusregionen, Suche, Merkliste.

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

### TLS / Certificate Trust

`requests` validates server certificates against its bundled `certifi` store, which ignores the OS trust store. In networks with a TLS-inspecting proxy, the handshake fails with `CERTIFICATE_VERIFY_FAILED` before any request reaches the API — and the old key check misreported this as an invalid key.

`PoliscopeAPI.__init__` mounts an `_OSTrustAdapter` that injects an SSLContext reading the OS trust store: **truststore** (vendored in `_vendor/`, used on Python ≥ 3.10, delegates to the native CryptoAPI/Security framework like a browser) with a fallback to the stdlib default context (which on Windows also loads the system ROOT store). The enterprise CA is picked up without any user or IT action.

Key validation goes through `PoliscopeAPI.check_key()`, which returns `"ok" | "invalid" | "tls" | "unreachable"` so a network/TLS problem is no longer reported as an invalid key. `openOptions` maps these to distinct user messages.

`_vendor/` is a `sys.path`-inserted vendor dir for pure-Python deps not in the QGIS runtime — see `_vendor/README.md` for provenance and update steps. It is packaged into the release by `build_release.py` (not excluded).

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

UI layout is defined in Qt Designer (`.ui` files). Python code uses `uic.loadUi()` to load them at runtime — never edit `.ui` files by hand. Widget names referenced in Python must match `objectName` in Qt Designer exactly.

### Testing

Tests are in `test/` using QGIS test infrastructure with a mock `QgisInterface` (`qgis_interface.py`). Manual testing in QGIS is required for UI behaviour — reload the plugin via Plugin Reloader, then close and reopen the panel to trigger `run()` fresh.
