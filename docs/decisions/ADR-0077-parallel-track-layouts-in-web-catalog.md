# ADR-0077 — Parallel Track Layouts in Web UI and Catalog

## Context

In Assetto Corsa, many tracks feature multiple distinct layouts (e.g., Silverstone GP, International, National; Nürburgring GP, GP GT, Sprint; Nordschleife Endurance, Tourist; Monza 1966 Full, Junior, Road; Vallelunga Classic, Club, Extended).

Previously, `_load_tracks()` in `src/acautotune/ac/catalog.py` collapsed multi-layout tracks into a single `TrackEntry`, picking only the first or "best" layout found (e.g., Silverstone only listed GP; Vallelunga only listed the extended circuit; Nordschleife only listed the base circuit). As a result, alternative layouts could not be selected from the Web UI track dropbar, and could only be targeted via manual `--layout` CLI flags.

## Decision

1. **Parallel Layout Discovery in Catalog (`src/acautotune/ac/catalog.py`)**:
   - Update `TrackEntry` to record `id`, `name`, `track_id`, and `layout_id`.
   - For tracks with multiple layouts (`list_layouts()`), generate a `TrackEntry` for each layout in parallel with canonical ID `f"{track_id}/{layout_id}"` and `layout_id=layout`.
   - Read each layout's own metadata from `content/tracks/<track_id>/ui/<layout_id>/ui_track.json` (or `dlc_ui_track.json`). If root content with an AI line also exists, include the root layout as well.
   - For single-layout tracks or DLC stubs without subfolders, keep `id=track_id` and `layout_id=""`.
   - Sort all track entries alphabetically by display name in `catalog.tracks` so all layouts appear directly in parallel in the Web UI `<select id="track">` dropbar.

2. **Index Resolution & Backward Compatibility**:
   - `catalog.tracks_by_id` indexes exact IDs (`f"{track_id}/{layout_id}"`), hyphenated forms (`f"{track_id}-{layout_id}"`), and bare `track_id` (pointing to the primary/default layout of that track).
   - `catalog.resolve_track()` resolves display names, raw IDs, and bare track names seamlessly to the canonical ID.

3. **Server & Worker Integration (`src/acautotune/web/server.py`, `src/acautotune/web/worker.py`)**:
   - Add `_parse_track(track_raw)` to `server.py` to separate any track reference into `(track_id, layout_id)`.
   - Setup profile management (`/api/profiles`, `/api/profile/apply`, `/api/profile/delete`) operates on `paths.setups_root / car / track_id`, because Assetto Corsa keeps setups unified under the base track directory.
   - Session execution (`/api/optimize`, `/api/chat`, `worker.start_global_optimize`, `worker.start_sweep`, `worker.start_agent_chat`) forwards `layout_id` to `cmd_optimize` (`args.layout`) and `SessionRequest` (`CONFIG_TRACK`).
   - `read_track(install_root, track_id, layout_id)` and corner section analysis read the specific layout data and AI line.

## Consequences

- The Web UI `<select id="track">` dropbar lists every layout of every installed track in parallel.
- Selecting any layout launches Assetto Corsa into the exact requested configuration via `race.ini` (`TRACK=track_id`, `CONFIG_TRACK=layout_id`).
- Profile saving and loading remain fully compatible with Assetto Corsa's folder conventions.
- Existing tests and CLI usages expecting bare track IDs continue to resolve seamlessly to the primary layout.
