# ADR-0081 — Native Desktop GUI and Codebase Consolidation on Launch Branch

## Context

1. **Native Desktop GUI vs. Browser Web UI**:
   In ADR-0052, the GUI was created as a local web app served on `127.0.0.1:8471`. While functional, running the application in a web browser introduced web-specific failure modes (such as browser JavaScript execution stalls, tab freezing, loopback port collisions, and cross-browser CSS rendering inconsistencies).
   The user explicitly requested building a local native desktop GUI (not a web UI) that maintains full feature parity with the web UI while operating entirely within a standalone desktop window without requiring an external browser.

2. **Branch Isolation and Codebase Consolidation**:
   As the project evolved through 80 sequential ADRs, active production systems (car and track catalog, setup parameter parsers, physics priors, telemetry ingest, staged global optimizer, and the Gemma 4 31B mechanic assistant) were developed alongside earlier research prototypes and teardown tools.
   The user requested creating a new `launch` branch, building the native local GUI, and organizing and consolidating the active codebase structure.

## Decision

1. **Native Desktop GUI (`src/acautotune/gui/`)**:
   - Implemented a desktop GUI using Python's standard `tkinter` and `ttk` libraries, requiring zero external dependencies and running natively on Windows.
   - Designed with an authentic dark motorsport theme (`#0d1117`, `#161b22`, `#21262d`, accent cyan/blue `#388bfd`, green `#3fb950`).
   - Achieved 100% feature parity with the previous web UI:
     - **Header**: Car and track selection dropdowns populated dynamically from the game's catalog (`Catalog.load`).
     - **One-Click Staged Global Optimizer**: Dedicated "Find optimal setup" action with live stage tracking, counted laps display, best lap scoreboard, certificate status, and real-time setup change notification and stint progress text.
     - **Setup Profile Manager**: Discovers `last.ini` (active), `autotune-result.ini` (optimal), and custom saved setups; allows inspecting, editing, saving as new setups, and applying directly to the game's `last.ini`.
     - **Setup Parameter Inspector**: Tabbed parameter editor (`TYRES`, `SUSPENSIONS`, `ALIGNMENT`, `DAMPERS`, `ELECTRONICS`, `AERO`, `GEARS`, `OTHER`), enforcing strict car-defined physical ranges and click-index validity (`param.is_legal(val)`).
     - **AI Mechanic Assistant Sidebar**: Real-time conversation panel powered by NVIDIA NIM (`google/gemma-4-31b-it`), complete with streaming token updates, session reset, tool-call tracking, and thinking indicator.

2. **CLI Entry Point Integration**:
   - Configured `acautotune gui` in `src/acautotune/cli.py` to launch the native desktop GUI by default.
   - Preserved `--web` flag (`acautotune gui --web`) to start the loopback web server for backward compatibility when browser access is needed.

3. **Codebase Consolidation**:
   - Organized active modules cleanly: `ac/`, `agent/`, `gui/`, `web/`, `optimization/`, `diagnosis/`, `reference/`, `telemetry/`, and in-game `bridge/`.
   - Verified that all core unit test suites pass completely on the `launch` branch.

## Consequences

- The user can run `acautotune gui` directly to open a native desktop application with no browser required.
- All setup parameter edits are validated against the car's own `setup.ini` declarations before writing, satisfying Rule R1 and Rule R2.
- Real-time setup change notifications, rule book diagnoses, and stint history remain continuously visible during background optimization runs.
