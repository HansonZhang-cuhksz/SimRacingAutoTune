# ADR-0071 — Catalog car and track names on startup

## Context

In Assetto Corsa's installation folder (`content/cars` and `content/tracks`), official DLC and later game content folders carry an internal prefix: `ks_` (e.g. `ks_ferrari_488_gt3`, `ks_alfa_romeo_4c`, `ks_barcelona`, `ks_brands_hatch`, `ks_silverstone`). Base game content lacks this prefix (`bmw_z4_gt3`, `imola`, `magione`, `monza`, `spa`).

In the local web interface (`src/acautotune/web/server.py` and `page.html`), the car and track dropdowns previously read raw folder names on demand whenever `/api/cars` and `/api/tracks` were requested. This produced three problems:

1. **Inconsistent names.** The options in the dropdowns presented raw directory names where some options carried the `ks_` prefix and others did not.
2. **Unaligned alphabetical sorting.** Alphabetical sorting by raw folder name placed cars like the Abarth 595, Alfa Romeo 4C, Audi R8, and Ferrari 488 under "K" (`ks_...`) instead of under their manufacturer names, and tracks like Barcelona and Silverstone under "K" instead of "B" and "S".
3. **Repeated disk scans on demand.** Every page visit or refresh rescanned `content/cars` and `content/tracks` from disk.

The underlying Assetto Corsa engine and file system (such as `race.ini`, setup folders under `Documents/Assetto Corsa/setups/<car>/<track>`, and `data.acd` archives) strictly require the exact folder ID (`ks_barcelona`, `ks_alfa_romeo_4c`). Attempting to rename folders or pass stripped IDs directly to the simulator causes session launch and telemetry bridge failures.

## Decision

Introduce a shared `Catalog` (`src/acautotune/ac/catalog.py`) that reads and caches the available cars and tracks on application and server startup.

1. **Load once on startup.** When the server starts (`server.main()`), it loads all playable cars (via `list_cars_with_physics`) and tracks (via `list_tracks`) and stores the cached `Catalog`. On this machine, loading all 98 cars and 22 tracks takes approximately 50 milliseconds.
2. **Align display names.**
   - Car display names are read from each car's `ui/ui_car.json` (`name` and `brand`), ensuring real manufacturer and model names (e.g. `BMW Z4 GT3`, `Ferrari 488 GT3`, `Alfa Romeo 4C`) without internal prefixes.
   - Track display names are read from each track's `ui/ui_track.json` or its primary layout UI configuration, normalizing suffixes (e.g. `Barcelona GP`, `Brands Hatch GP`, `Silverstone GP`, `Magione`).
   - Suffixes and names are stripped of any `ks_` prefix for fallbacks.
   - Cars and tracks are sorted alphabetically by their aligned human display name.
3. **Preserve game IDs in dropdown values.** In the web user interface (`src/acautotune/web/page.html`), `<option value="${id}">${name}</option>` displays the clean aligned name while submitting the canonical game ID in `select.value`.
4. **Tolerant resolution.** The `Catalog` provides `resolve_car(query)` and `resolve_track(query)` so requests specifying a canonical ID, an ID without `ks_` prefix, or an aligned display name all resolve reliably to the canonical folder ID required by the game.

## Consequences

- The web UI car and track dropdowns display clean, consistent human-readable names sorted in natural alphabetical order, with no `ks_` prefixes.
- Loading happens upfront on startup once rather than on every HTTP request.
- All game-facing references (`race.ini`, setups directories, telemetry channels) continue to use the exact directory IDs required by Assetto Corsa.
