# Development Plan — SimRacingAutoTune

Status: **active**. Last updated 2026-10-30.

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
- **The reference driver** (`ADR-0006`): the Custom Shaders Patch's custom-AI interface, which lets an external program drive the car and read its state, following the AI racing line the tool already reads. It is what makes the loop runnable without a person at the wheel.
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

### P7 — Structured global setup search

**Goal:** search the full setup vector without exhaustive combinations, using
vehicle-dynamics priors and a certificate that states exactly what the
evidence rules out.

Work:
- Build a finite mixed-variable search space from each car's declared
  parameters and the fitted setup, preserving stored representation and legal
  ranges.
- Generate ordered one-parameter transitions so a multi-parameter candidate is
  still reached through the mechanic's change discipline.
- Add a physics-informed trust-region proposal model, racing with short and
  full stints, and independent finalist validation.
- Record the driver identity and fixed session conditions in every result.
- Produce `best_measured` or `certified_epsilon_optimal`; use the latter only
  when validated lower bounds cover every untested region.

Exit gate: for a finite legal grid, the same fixed driver and conditions, and
an independently validated bound model, the search returns a setup and a
certificate whose epsilon and confidence agree with the measured finalists;
without those bounds it reports the best measured setup and refuses a global
claim.

## Current status

Measured against the goal, not against the activity. The program reads the
game's files, logs and measures a session, holds a mechanic's rule book, drives
the car by itself, prices a change in lap time before it is tried, and talks to
a model that now answers. What it has not yet done is run the loop in the game.

| Phase | State | Note |
|---|---|---|
| P0 | **almost done** | The data layer is landed and tested against the real installation: path discovery, the packed-archive reader, the INI reader, the car model, the setup reader/writer, the track model, the lap-time readers, the telemetry ingest and the in-game bridge. The response features cover the lap accounting, the g figures, the dive and squat, the bottoming, the contacts, the kerb strikes, the wheel lifts, the steady-state balance and the corner-phase attribution -- each named corner is split into its entry, middle and exit, and the understeer is measured in each. The thermal state is the tread spread across each tyre and the middle's excess over its edges, measured per corner. The damper bands are the velocity boundaries the car declares in its own `suspensions.ini`, and the histogram sorts the samples by the rate the travel moves at (`ADR-0013`); it was reproduced from the session on disk. The bridge carries a self-test that the tool runs against the copy installed in the game, so a bridge that cannot write a row is caught before a stint rather than after one, and the game's own telemetry dump is a second ingest path for the laps a session produced. The gate is met. A setup is a document the tool edits rather than one it rebuilds: the file is read as bytes, the one adjustment that changed is changed in it, and it is written back the same file byte for byte, which was checked against the five setup files on this machine. The ride height is kept as the series the lap carries, and the rake the car is running is measured from it. |
| P1 | **partly done, its mechanical half demonstrated** | The rule schema, 25 seed rules with mechanisms, expected signatures, counter-effects and falsifiers, the strict loader and the ordering gate are landed. The rules now name the adjustments the cars themselves declare, after an audit found that 20 of the 51 candidates named something no car has. The per-car filtering and the resolution of a candidate into a signed change are landed. `scripts/check_complaints.py` asks the rule book the whole complaint space -- every symptom it holds, at every phase and every speed regime -- against two cars, one that has the adjustments and one that does not. On the Z4 GT3, 54 of 81 complaints return a change the car can make and 27 decline at the rule book; on the BMW M3 E30, which has 16 adjustments, 8 return a change and 46 match a rule the car cannot take, each with a plain reason such as `bmw_m3_e30 does not have DAMP_FAST_BUMP_LF`. Neither car produced a candidate that vanished without a reason, which is the property "decline cleanly" names. What the gate still asks for is that the plans are checked against a mechanic's judgement, and that needs a mechanic. |
| P2 | **partly done, and demonstrated against a model that answers** | The conversation layer exists and is tested, and it now runs against a model rather than against a description of one. The model reads what the driver said and turns it into the complaint the rule book is keyed on; the complaint is checked against the rule book's own vocabulary; the model is given the tool's measurements as facts and told that a number which is not among them is one it made up. The facts are built in one place (`assistant/facts.py`), so the conversation and the checks that drive it are looking at the same numbers, and what stays out of them is a decision too: a grip that could not be measured is absent rather than zero. The ordering and the atlas's refusals live in one place, so the command that prints a prescription and the conversation that explains it cannot disagree. Every provider on the machine is asked in turn until one answers (`ADR-0017`). The word `apply` is the program's: it asks the app in the game to make the change in the running session and writes the standing instruction through the same writer the loop uses, so the conversation tunes the car and not only explains it. Three checks now measure the half rather than assert it. `scripts/check_intake.py`: 13 of 13 realistic complaints read as the symptom and phase they name, and both vague ones came back as a question rather than a guess. `scripts/check_complaints.py`: 54 of 81 complaints return a change the Z4 GT3 can make, and 46 of 81 on the M3 E30 are declined with a stated reason and none silently. `scripts/check_answers.py`: six of six answers narrated the change the tool decided on and none carried a number the tool had not taken, each saying it had no cost for the change rather than inventing one. Running it live found two defects the tests could not: the intake was given only the latest message, so a clarifying answer arrived with no question attached, and a complaint that stated the phase and the speed was still treated as incomplete because the model offered a question about it. Both are fixed. The route that changes the car is now tested too: what the conversation writes when the driver says `apply` is the change the tool decided on, with the other corner of its axle, in a new file and not in the file the game keeps, with the standing instruction written with it through the same writer the loop uses, and with the app in the running session asked when there is one. Writing that test found that the conversation's route to the car fell over whenever the driver had not named a track, which is the one thing a conversation cannot ask for. The conversation has a third word now (`ADR-0049`): `drive` starts the session again, has the car drive by the game's own autopilot, measures the session it wrote and carries on with the new diagnosis, the new plan and the check of the last change against the session that followed it. The game is started by the program when the conversation is told to drive, so the whole loop needs nobody at the keyboard. Verified on this machine: the conversation started the game, the car drove six laps, and the change prescribed earlier was checked against the session that followed it. Running it live found the other half of the same fault: the conversation prescribed a change from a number the car was not running, because the file the tool read is written when the session ends. The game now publishes the setup it is running and a prescription is made from that (`ADR-0048`), with the published setup carrying the name of the car it belongs to. The run after that found the last fault in the loop: a change made in the running session is in the running session and nowhere else, because a session that starts again takes its setup from the garage. The drive now asks the app to make the standing change again in the session that is about to be driven (`ADR-0050`), and a session whose setup is not known is not recorded at all (`ADR-0051`), because an atlas record is read as evidence and a record of a change the car never ran is not evidence about the change. What the gate still asks for is that the first prescribed change matches an experienced mechanic's answer, which needs a mechanic. |
| P3 | **partly done** | The prediction a rule makes can now be written down as a signature, the measures it names are checked against a second session, and every response is kept in an atlas per car and track with the rule that was tested. The rule is part of the hypothesis: a change that several rules propose is checked against the one that was prescribed, and the tool refuses rather than picking one. The prescription is written to a file, so the check after the next session is made against the prescription that was made. The car's own autopilot drives the laps (`ADR-0010`), so a stint needs nobody at the wheel, and the tool checks the world before it starts one: the app that hands the car over has to be installed and current, and the telemetry bridge has to be the build the tool was written against. Each round runs in a session of its own, so the laps counted are the laps that round drove (`ADR-0016`), and the change of the setup is asked for in the running session, which the game makes and reads back (`ADR-0011`). Every round records the lap time and the pace it was worth, and the search ends by leaving the driver with the fastest setup it measured (`ADR-0018`). A direction in which a change made the car slower is not offered again, however well its mechanism held (`ADR-0021`), and a change that cost more than twice the lap time's own scatter is taken back out of the car before the next round is planned -- by both routes that carry a change, with the other corner of its axle, and with the instruction that asked for it retracted (`ADR-0025`). A round that measured a car the change never reached is not called a result, and a plan that cannot be made carries the reasons. The app that does the driving is run in the test suite, on the game's own Lua engine (`ADR-0020`), and the loop itself is run there too: `reference/rig.py` holds the four calls that touch the game, so a test supplies a rig that hands back a recorded session and the loop's own control flow runs for real -- the baseline, the per-round verification, the writing, the refusals and the report. Four defects in that control flow had been found by reading it in four passes; the tests now cover the endings they were in. A run of several rounds whose rounds differ from each other is run there too, over four sessions cut from one recording, so the setup the driver is left with is shown to be the fastest round's and not the last one's. A session can only be started from the game's own menu: the game offers no way to ask for one from outside, and the dedicated server cannot run the bridge or the app that hands the car to the autopilot (`ADR-0026`). The program presses the button itself now: it reads the screen, finds the Drive button by the game's own picture of it, and clicks it, so a run needs nobody at the keyboard (`ADR-0028`). Every round after the first is restarted by the program itself. The atlas is a record of one car at one track and nothing else: a log that names another car is refused rather than measured, and a log that says nothing is measured and not written down (`ADR-0030`). What it has not done is run the loop in the game: the app and the bridge are in the game and the tool says the car can drive itself, and the stint is waiting for the owner to say when the game may be taken over the screen. |
| P4 | **partly done** | The atlas stores every attempt per car and track: the complaint, the change, the measured response, whether the signature appeared, and the lap-time effect, and it is append-only, so a falsified response is still evidence. The per-car priors are now derived from it: what one step of an adjustment does on this car here, in the symptom it was meant to move and in lap time, counted in the clicks or the steps the car itself declares. The prescription quotes that knowledge beside the rule's own expectation, and a direction in which a change made the car slower is refused (`ADR-0021`). The gate is not met: the second prescription for a car has to be measurably better than the first, and that needs the loop to run. |
| P5 | **partly done** | The time layer works from a lap the car actually drove (`ADR-0022`): the path the reference driver took, the speeds it took it at, and what the car could do under braking and under power, all read out of the log, with the limit that governed the car at each point of the lap. The model adds the car's own aerodynamics, which the log confirms: at 220 km/h the car's tables give 6081 N of downforce and the car carried 6082 N. The corner speeds are scaled by the change in the load, and the braking and the traction are re-solved on the new profile, so that a change of wing or of the ride height is priced in lap time. On the Z4 GT3 at Magione the model gives 71.524 s against a measured 71.532 s, and it says that one click of the rear wing is worth 0.033 s, that the front splitter is worth 0.043 s, and that one mark of rear ride height is worth 0.001 s either way. The ride height is priced through the height tables the car declares, and the unit the setup stores it in is derived from the car's own files rather than assumed (`ADR-0023`). Between two changes in the same stage of the tuning order the model chooses the one it says is worth more, and the order itself is still the gate: a wing worth fifty times a spring is not the change to make while the springs are unsorted. The model's own prediction is scored against the car after the stint that tests it, so a model that is wrong by more than the lap time's own scatter is said to have failed. For what the model cannot price, there is now an instrument that measures it instead: `acautotune grip` reads the sideways force the tyres made over the load they carried with the car's own temperature curve divided out, and `acautotune sweep` drives one adjustment at several values with the car, the track and the reference driver held fixed, then says which value was fastest and whether that clears the scatter of its own points. The pressures are the deliberate gap: the data on disk cannot settle their law (`ADR-0024`), so the sweep is what the first live session runs, and where a sweep found a value clear of its own scatter that value is what the tool proposes for that adjustment (`ADR-0029`). The prediction is scored on every round the loop drives, not only by the command a person runs by hand, and the score is kept with the response so the model can be seen drifting across a run (`ADR-0031`). What the exit gate still asks for is that the time layer chooses correctly on a car and a track it was not built from. |
| P6 | not started | |
| P7 | **started** | The car-derived search space, ordered one-parameter transitions, conditional certificate, staged proposal loop, adaptive Gaussian-process residual model over the physics prior, telemetry evidence gate, artifact writer, and live `optimize --car ... --track ...` command are implemented and tested. The command uses the project's existing reference driving bridge and reports `best_measured` unless a validated, identity-matched sensitivity envelope covers untested regions. The envelope is now generated from the run's own measured evidence by `acautotune envelope` (`ADR-0054`), and sweep records rebuilt into full setups widen that evidence base (`ADR-0055`): pair slopes attributed to every differing axis, leave-one-out refutation, duplicates named. The certificate's driver is settled as the project's reference AI — the game's own autopilot on the player's car — and the stock-opponent reading is declined with its reasons (`ADR-0056`). Certified runs price the unmeasured grid with region-wise bounds — one anchored Lipschitz bound per unmeasured box of the grid, never looser than the single global region, strictly tighter where the binding gaps are interior (`ADR-0058`) — and with a fixed cell partition, which on the study law certifies a 0.620 s epsilon on a grid spanning 1.130 s at 220 of 256 setups measured (`ADR-0060`). Coverage is the caller's decision and the certificate picks its own tolerance, so the chain runs from nothing to a certificate without a deadlock (`ADR-0061`). What remains is empirical, not architectural: a live evidence run. |

### The loop, and where it is broken

The goal is one loop: **diagnose → prescribe one change → drive → verify the
prediction → remember the response.** Where it stands:

| Step | State |
|---|---|
| Measure the session | **done** -- the game's own lap counter decides which laps count, the g figures are sustained peaks, the contacts, the kerb strikes and the wheel lifts are counted, and the pace variation is measured. |
| Diagnose from the measurement | **done** -- the balance, the ride and the braking are classified from the log, and the car-versus-driver gate decides whether a finding belongs to the car or to the driving. |
| Prescribe a change | **done** -- the direction and the amount are resolved against the car's own declaration, a candidate for an adjustment the car does not have is dropped, and a change that cannot be written in the right unit is refused rather than guessed. |
| Write the change | **done** -- one parameter moves by one click, in the driver's own units, refused if it falls outside the range the car declares. |
| Predict a signature | **done** -- every rule candidate names the measures it predicts, the direction each should move, and the measure is one the lap carries. |
| Verify against the measurement | **done** -- the tool checks a prescription against the session that followed it and says confirmed or falsified, and the check is made against the prescription that was written down. |
| Remember the response | **done** -- the atlas keeps every response per car and track, with the rule that was tested, and a change that moved nothing is not offered again in the same direction. A direction in which a change made the car slower is refused as well, however well its mechanism held (`ADR-0021`). Every round also records the lap time and the pace it was measured at. **The first round is kept as a baseline**: it changes nothing, and what it measures is the car as it started, which is the one measurement every later round is compared with. A baseline counts as a round for the lap time's own scatter, and it counts as a run when the fastest setup is chosen -- so a search that never beat where it began says so and writes nothing, rather than handing over a slower file. The loop asks the atlas before it writes a change, so the refusals the prescription makes are not bypassed by the search. |
| Drive the laps by itself | **done** -- the game's own autopilot drives the car round the racing line and the game's own counter decides which laps count. Seventeen laps in a row were measured on the Z4 GT3 at Magione on 27 October 2026. Each round runs in a session of its own, so the laps counted are the laps that round drove (`ADR-0016`). |
| Change the setup between two laps | **built** -- the change is asked for in the running session and the game makes it, with the value read back so that a change that did not take is known (`ADR-0011`). The game records the setup it ran and the log does not, so the check after a round says whether the car really was running the change. It has not been seen in the game: the app and the bridge are in the game and the tool says the car can drive itself, and the stint waits for the owner. |
| Say what the change is worth before it is tried | **done** -- the time layer prices a change of wing or of ride height in lap time from the car's own aerodynamics and a measured lap (`ADR-0022`, `ADR-0023`). On the Z4 GT3 at Magione the model reproduces the measured lap to eight milliseconds, one click of the rear wing is worth 0.033 s, and one mark of rear ride height is worth 0.001 s either way. A change that does not touch the aerodynamics moves nothing in the model, and the model says so. Both the prescription and the loop ask the model before a change is offered or a round is spent on it, and both refuse a change the model says costs more than the lap moves here. |

Two stints were compared by hand in October 2026: read the log, measure the
roll moment, conclude that the front anti-roll bar had gone from mark 4 to
mark 1, and say what it cost. That is the loop above, run by hand. The program
now does every part of it, and the one part that has not been seen in the game
is the change of setup between two laps: the change is asked for in the
running session and the game makes it, and the app that carries the request
and the bridge that carries it are both in the game. The search ends by
leaving the driver with the fastest setup it measured, and not with the last
change it tried.

### An order that was changed

The conversation layer was to come before the verification loop. It no longer
does. The deliverable is a program that finds a setup, and a conversation is
an interface to a program, not the program. A chat that advises a change it
cannot check is the spreadsheet failure the goal rules out. The loop comes
first; the conversation is bolted onto it afterwards.

## Known open questions

| # | Question | Blocks | Resolution path |
|---|---|---|---|
| Q1 | Can an Assetto Corsa session be started and laps restarted unattended? | Full automation of the evaluation loop, and the optimizer | **Answered 2026-10-27** (`ADR-0006`, `ADR-0010`, `ADR-0016`). The session starts unattended once it is running, and the car drives itself: the game's own autopilot follows the racing line and the game's own counter decides which laps count, and seventeen laps in a row were measured on the Z4 GT3 at Magione. The patch's custom-AI interface, which is meant to let an external program drive the car by hand, does not take the car over on this machine, for the Cadillac CT5V Blackwing as well as the Z4 GT3, and it is the game's own autopilot that does the driving. The session restarts on request, and each round runs in a session of its own, so the laps counted are the laps that round drove. What is left to a person is one press: the game waits at its main menu for somebody to press Drive, and the tool says so. |
| Q2 | Does the local AC install ship a telemetry app whose export format we can rely on, or must we define our own? | P0 ingest | **Answered 2026-10-25.** It ships neither a telemetry logger nor a shared-memory reader -- only the tutorial apps `Chat`, `gMeter` and `CarStatus`. The game's own Python API (`acsys.CS`, 73 channels) is the route for physics data, and we write the in-game app. Lap-level data is already on disk in `Progress/Sessions/` and `personalbest.ini`. |
| Q3 | Which car and track should be the reference case for calibrating the surrogate? | P5 | **Answered in practice 2026-10-25.** The driver is using a BMW Z4 GT3 at Magione on Slick Soft at 16 psi cold, and two paired stints on it are already on disk. A stock GT3 at a track with known corner names. |
| Q4 | Is `data.acd` present for the cars on this install, and is the unpacking key reproducible? | P0 car model | **Answered 2026-10-25.** 98 of the 182 car folders carry a `data.acd`; all 98 decode with a key derived from the car's folder name. The other 84 are DLC/UI stubs with no physics and are reported as stubs rather than failures. |
| Q5 | What unit does the game store a setup value in when it differs from the unit the car declares? | Every prescription that touches alignment or the dampers | **Open, and now measured.** On the Z4 GT3 twelve stored values fall outside their declarations, and they fall into two groups that are not the same problem. Four cambers (`CAMBER_LF=RF=-27`, `LR=RR=-13`) are tenths of a degree: dividing by ten lands each uniquely inside the declared range, and the car's measured static camber of −2.84 / −1.62 degrees confirms it (three sources, `ADR-0005`). Eight fast-damper and rebound values are click indices larger than the declaration's own `(MAX−MIN)/STEP` count allows (`DAMP_FAST_REBOUND_LF=38` against 13), and no power of ten lands them inside the range in either representation — so their stored unit is not derivable from the files on this machine. `ENGINE_LIMITER=100` is a third case: legal as its physical value although its declaration says click index. A run names its search domain and leaves these outside it (`ADR-0062`) rather than guessing. The in-game app publishes each adjustment's name, value, range, step and clicks flag, so the stored unit of every adjustment the prescriptions touch is to be read off the game's own answer in a live session — which is the step that needs the game running. |
| Q6 | How does the grip depend on the tyre pressure? | Pricing the first stage of the tuning order, where the search begins | **Answered: not from the logs on disk** (`ADR-0024`). The log carries the pressure, the temperature and the load, but the pressures span 4.4 psi with one pressure holding up to nine tenths of each corner's samples, and the pressure rises as the fuel load falls and the track rubbers in, neither of which is divided out. The temperature, which looked like the obvious confound, accounts for 3 % and is now divided out properly. The answer is a controlled sweep: the same car, track and reference driver, with only the cold pressures changed between stints. `acautotune sweep` is that instrument, and `acautotune grip` is the measure it compares the values by, so the first live session has an experiment to run and not only a change to try. |
