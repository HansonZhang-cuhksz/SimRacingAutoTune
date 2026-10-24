# Progress Log

Append-only. Newest entries at the bottom of each section, newest section last.

Format: what landed, what it means, what is next, what is blocked.

---

## 2026-10-25 — Project start

### Landed

- **Research and design.** Three design documents written from a full prior-art and technical survey: the optimization track (`docs/RESEARCH_AND_PLAN.md`), the assistant track (`docs/MECHANIC_ASSISTANT_DESIGN.md`), and the competitive teardown reference (`docs/TEARDOWN_PLAN.md`).
- **Architecture diagrams.** `docs/architecture.html`, a self-contained page covering the six layers, the tuning loop, the car response model, the evidence gate and the phase roadmap.
- **Canonical plan.** `PLAN.md` with phases P0-P6, exit gates, live status table and open questions.
- **Operating contract.** `AGENTS.md` with ten numbered non-negotiable requirements, the environment facts, and the rules for adding requirements later.
- **Decisions.** `docs/decisions/ADR-0001-build-from-scratch.md` records the decision to build from first principles rather than reverse engineer the commercial product, and why.
- **Environment.** Conda env `ACAutoTune` created with Python 3.12; dependencies installed (numpy, scipy, pandas, scikit-learn, optuna, pymoo, matplotlib, pydantic, pyyaml, httpx, rich, jinja2, pytest, pywin32). `environment.yml` and `pyproject.toml` pin the same set so the env is reproducible from the repo.
- **Competitive reference tooling.** `tools/teardown/capture_proxy.py`, a local OpenAI-compatible endpoint that records what a desktop app sends, tested end to end.

### Key findings that shaped the design

- Assetto Corsa setup files are INI, not JSON, and their values are **click indices** into ranges the car declares in its own `setup.ini`. This is why the tool can be generic across all cars, and why index-space validation is a hard requirement rather than a nicety.
- The game's embedded Python is **3.3** (`python33.zip` in the install root), so any in-game companion code is isolated under `bridge/` and written to that constraint.
- The car physics may ship as loose `data/*.ini` or as a packed `data.acd` obfuscated with a key derived from the car's folder name.
- A car that understeers and a driver who turns in early produce the same trace. Separating them needs at least four laps *and* variation in lap pace. This becomes the evidence gate, and it is the feature the commercial competitor does not obviously have.

### Next

- P0: package skeleton, path discovery, the car/track/setup file-format layer, telemetry ingest, and the response-feature extractor.
- Read the results of the two install surveys (Assetto Corsa content and user data) and fold them into the P0 design.

### Open questions

- Q1: can an Assetto Corsa session be started and laps restarted unattended? No source found; every measurement path assumes a human starts the session.
- Q2: does the local install ship a telemetry app with a usable export format?
- Q3: which car and track will be the reference case for calibrating the surrogate?
- Q4: is `data.acd` present for the cars on this install?
