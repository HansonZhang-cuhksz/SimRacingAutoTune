# Development Plan — SimRacingAutoTune

Status: **active**. Last updated 2026-10-25.

This is the canonical plan. `docs/RESEARCH_AND_PLAN.md` and `docs/MECHANIC_ASSISTANT_DESIGN.md` are the research and design documents behind it; this file is what gets executed and updated.

## Goal

Given a car and a track in Assetto Corsa, produce the fastest setup the car will take on that track, using the reasoning of a race engineer: diagnose the car's behaviour, prescribe one change at a time in a physically correct order, verify the change against a prediction, and remember what the car responded to.

Two products fall out of that, and both are wanted:

- **The assistant** — a natural-language conversation with the driver, grounded in telemetry and a causal knowledge base, that prescribes setup changes.
- **The optimizer** — the lap-time search that ranks candidates and verifies the assistant's proposals against real physics.

## Non-goals

- Not a driving bot or an autopilot as a product. A reference driver is a *tool* for the optimizer, not the deliverable.
- Not a telemetry viewer. Telemetry is an input.
- Not a setup marketplace. Publishing is out of scope until the tool earns trust on a single car and track.

## Principles

Ranked, with the requirement IDs from `AGENTS.md`.

1. **Index space, always** (R1, R2). The car's own files are the only authority.
2. **Measure before you model** (R9). No surrogate is trusted until it has been checked against real telemetry from this machine.
3. **The mechanic's discipline over the searcher's** (R3, R4). One change, right order, hard gate.
4. **The LLM narrates; the mathematics decides** (R5, R6, R7).
5. **Look before you build.** Reference implementations exist for the file formats, the telemetry parsing and the racing-line work.

## Phases

Each phase has an exit gate that can fail. A phase is not done until its gate is met and demonstrable.

### P0 — Foundations and the data layer

**Goal:** the program can find the game, read its files, and read a telemetry export.

Work:
- Package skeleton, `pyproject.toml`, conda environment spec, CLI entry point.
- Path discovery: AC install root, `Documents/Assetto Corsa`, the user's setups folder. Never hardcoded; discovered and overridable by config.
- Car model: read `content/cars/<id>/setup.ini` for the adjustments a car has; read `data/tyres.ini` for `PRESSURE_IDEAL`; support both loose `data/*.ini` and the packed `data.acd`.
- Track model: read `ai/fast_lane.ai` (line, metres, boundaries), `data/sections.ini` (corner names and bounds), `data/map.ini` (world-to-map alignment).
- Setup model: read and write setup INI files in each parameter's own representation (physical value or click index, per the car's declaration), validated against the car's declared ranges.
- Telemetry ingest, in three parts: session records under `Progress/Sessions/` give lap times, sector splits, cut counts, tyre compound and conditions with no driving required; `personalbest.ini` gives personal bests per car and track; the physics channels (slip angles, wheel loads, temperatures, ride height, aero) need our own in-game app, because Assetto Corsa ships no telemetry logger and no shared-memory reader.
- Response features: balance, understeer/oversteer/lockup episodes, corner-phase attribution, thermal state, aero rake, roll, damper zones, braking, driver metrics, bottoming-out.

Exit gate: from one telemetry export, reproduce the episode counts, thermal state, ride-height series and damper histograms, and round-trip a setup file byte-stable.

### P1 — The causal knowledge base

**Goal:** complaints become ordered, applicable plans.

Work:
- Rule schema: symptom, preconditions, mechanism, candidates, expected signature, counter-effects, falsifier.
- Seed rules from the public setup science and the open-source guide chapters: understeer/oversteer matrices, the ordering discipline, tyre-temperature diagnosis, brake bias, diff lock, aero balance, damper zones, layout characteristics.
- The ordering layer, state-dependent, overriding a matching rule.
- Per-car filtering: drop rules for adjustments the car does not have; re-route when an adjustment is at its limit.

Exit gate: 25 canonical complaints each return a valid, applicable, correctly ordered plan for a car that has those adjustments, and decline cleanly for one that does not.

### P2 — The conversation

**Goal:** the driver can describe the car in their own words and get a single, explained next change.

Work:
- Intake: felt language to a structured complaint, with a symptom vocabulary.
- Clarification: ask for the one missing field that changes the diagnosis.
- Grounding: retrieval over the rule set; the LLM selects and narrates, never numbers.
- Capability guard: a rule set filtered to what this car has, within its ranges.
- The evidence gate: car versus driver, decided statistically, with refusals below threshold.

Exit gate: on a scripted complaint set, the first prescribed change matches an experienced mechanic's answer; the assistant refuses to attribute below four laps; it never proposes an adjustment the car lacks.

### P3 — Application and the verification loop

**Goal:** a prescription becomes a tested hypothesis.

Work:
- Write the single change into a new setup file in the user's setups folder, named for its intent.
- Reference-corner selection per complaint.
- Compare the predicted signature against what the car did; confirm or falsify and re-diagnose.
- A session report: what changed, what was predicted, what was measured, what is still open.

Exit gate: after a prescription and the reference corners, the predicted signature is confirmed, or the hypothesis is falsified and the assistant re-diagnoses from another branch.

### P4 — The response atlas

**Goal:** the assistant gets better at this specific car.

Work:
- Per car and track, store every attempt: complaint, change, measured response, whether the signature appeared, lap-time effect.
- Derive per-car priors — what one click of front bar actually does on this car, here.
- Publishing with provenance, if and when the content is trustworthy.

Exit gate: the second prescription for a car is measurably better than the first, and the atlas reproduces known results on a second car.

### P5 — The time layer

**Goal:** when two changes are mechanically valid, the faster one wins.

Work:
- A quasi-static speed-profile evaluator over the reference line, calibrated against telemetry.
- Use it to compare candidate prescriptions, never to override a physical impossibility.
- Multi-objective: lap time against tyre life for race setups.

Exit gate: between two mechanically valid alternatives the time layer chooses correctly, and it never proposes a change the car cannot make.

### P6 — Live capture and reach

**Goal:** remove the human from the data path.

Work:
- Live shared-memory reading, with the shared-memory reader vetted against the file-based path.
- In-game companion (`bridge/`, Python 3.3) for logging and live setup application.
- Competizione support, which has a different setup model.
- A shared atlas, published with provenance.

Exit gate: a full session recorded live matches the file-based path within tolerance.

## Current status

| Phase | State | Note |
|---|---|---|
| P0 | **nearly done** | Path discovery, the packed-archive reader, the INI reader, the car model, the setup reader/writer, the track model, the lap-time readers, the telemetry ingest and the in-game bridge are landed and tested against the real installation. What remains is the response-feature extractor, which needs a real telemetry log to calibrate. |
| P1 | **in progress** | The causal knowledge base: typed rules with the ordering discipline and per-car filtering, being built now. |
| P1 | not started | Rule schema drafted in `docs/MECHANIC_ASSISTANT_DESIGN.md`. |
| P2 | not started | |
| P3 | not started | |
| P4 | not started | |
| P5 | not started | |
| P6 | not started | |

## Known open questions

| # | Question | Blocks | Resolution path |
|---|---|---|---|
| Q1 | Can an Assetto Corsa session be started and laps restarted unattended? | Full automation of the evaluation loop | No source found. Until answered, every measurement path assumes a human starts the session and drives the reference corners. |
| Q2 | Does the local AC install ship a telemetry app whose export format we can rely on, or must we define our own? | P0 ingest | **Answered 2026-10-25.** It ships neither a telemetry logger nor a shared-memory reader -- only the tutorial apps `Chat`, `gMeter` and `CarStatus`. The game's own Python API (`acsys.CS`, 73 channels) is the route for physics data, and we write the in-game app. Lap-level data is already on disk in `Progress/Sessions/` and `personalbest.ini`. |
| Q3 | Which car and track should be the reference case for calibrating the surrogate? | P5 | A stock GT3 at a track with known corner names. Needs the user only to confirm a car they will drive. |
| Q4 | Is `data.acd` present for the cars on this install, and is the unpacking key reproducible? | P0 car model | **Answered 2026-10-25.** 98 of the 182 car folders carry a `data.acd`; all 98 decode with a key derived from the car's folder name. The other 84 are DLC/UI stubs with no physics and are reported as stubs rather than failures. |
