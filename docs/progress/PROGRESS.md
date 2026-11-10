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
- Q2: **answered.** The install ships no telemetry logger and no shared-memory reader, only the tutorial apps. The game's own Python API exposes 73 channels, so we write the in-game app. Lap-level data is already on disk.
- Q3: which car and track will be the reference case for calibrating the surrogate?
- Q4: **answered.** 98 of 182 car folders carry a `data.acd` and all 98 decode; the other 84 are DLC/UI stubs.

---

## 2026-10-25 — P0: the data layer

### Landed

- **`paths.py`** — discovery of the install, the user's data folder and Content Manager. The user's data folder is found through the Windows known-folder API, because on this machine the game writes to `OneDrive/ドキュメント/Assetto Corsa`: OneDrive redirection plus a localised folder name. Hardcoding `Documents/Assetto Corsa` would have found nothing.
- **`ac/acd.py`** — a reader for the packed car data archive, including the eight-pass key derivation. Two of the passes divide, and the game's C truncates towards zero where Python floors, so the truncation is implemented explicitly. A wrong key yields noise rather than an error, so the reader refuses to return text that does not decode.
- **`ac/ini.py`** — a strict INI reader. Sections repeat in these files and the repeats mean different things: `[FRONT]` is the default tyre compound and `[FRONT_1]` is another one, so merging them would put a pressure on the wrong axle.
- **`ac/cars.py`** — the car model: the parameter space a car declares, its tyre compounds and their ideal pressures, and the distinction between a car with physics and a DLC stub.
- **Tests** — 16 passing, including integration tests against the real installation.

### Findings that changed the design

- **The value representation is per parameter, not per game.** `SHOW_CLICKS=0` stores the physical value; any other value stores a click index. Established against the user's own saved setups: the CT5V's `PRESSURE_LF` holds 23 psi, which lands on the car's own 30 psi ideal once hot, while the Z4 GT3's `ARB_FRONT` holds the click index 4 for 55 000 N/m. The earlier assumption of "everything is an index" was wrong and has been corrected in `AGENTS.md` (R1, R2, and a new R11) and recorded in `ADR-0002`.
- **180 of 182 cars ship their physics only inside `data.acd`.** All 98 folders that carry an archive decode; the remaining 84 are DLC/UI stubs with no physics, which are now reported as stubs rather than failures.
- **The parameter vocabulary differs per car.** `[GEARS]` on one car, `[GEAR_1]`..`[GEAR_6]` on another, `[DIFF_PRELOAD]` on a third. The tool reads each car's own declaration.
- **The game ships a telemetry logger or shared-memory reader: it does not.** Only the tutorial apps `Chat`, `gMeter` and `CarStatus`. The game's own Python API exposes 73 channels through `acsys.CS` -- per-wheel slip angles, wheel loads, tyre temperatures, camber, toe, ride height, live aero downforce -- which is everything the response features need. So an in-game app we write is the route, and it is a small one.
- **Lap-level data needs no driving at all.** `Progress/Sessions/*.json` carries per-lap times, sector splits, cut counts, tyre compound, ambient and road temperature and the race configuration; `personalbest.ini` carries personal bests per car and track. Both are readable today.
- **`fast_lane.ai` is a 16-byte header (version 7, point count) followed by 20-byte records of x, y, z, metres and index**, verified byte-exact against Monza's 2 799 720-byte file. A further 2 724 704 bytes follow the line block and carry road width and boundaries; that block is not decoded yet and the reader refuses to guess at it.

### Next

- The setup file reader and writer, in each parameter's own representation.
- Session records and personal bests.
- The track model, being built in parallel.

### Still open

- Q3: which car and track should be the reference case for calibrating the surrogate? Needs the user to name one car they will actually drive.
- Q1 stands: no unattended session start has been found, and nothing in P0 depends on it.

---

## 2026-10-25 — P0 completed, P1 begun

### Landed

- **The command line** works over the game's own files: `paths`, `cars`, `tracks`, `setups`, `bests`, `sessions`, `telemetry`, and `nudge`. The nudge command is a dry run unless `--save` is given, and it writes a *new* setup file rather than touching the one the game is using.
- **Lap times and sessions** (`ac/laptimes.py`) from `personalbest.ini` and `Progress/Sessions/*.json`: lap times, sector splits, cut counts, tyre compound, ambient and road temperature, weather, and the pace variation of a stint.
- **The in-game bridge** (`bridge/actelemetry/`) -- an Assetto Corsa app that logs the channels the diagnosis layer needs: per-wheel slip angles, loads, camber, toe, pressure, inner/middle/outer tyre temperatures, ride height and the minimum ride height the car bottoms out at. It runs on the game's embedded Python 3.3, and `tests/test_bridge.py` parses it with a 3.4 feature version to keep it that way.
- **Telemetry ingest** (`telemetry/ingest.py`) -- one CSV per session with a sidecar settings file, read into a plain table.
- **73 tests passing**, ruff clean, nine commits.

### Findings that changed the design

- **The game's API answers a per-corner channel with the default corner repeated** when no wheel is named, and it does it quietly. Ten channels in the first bridge build therefore logged the front left four times over. The bridge now asks the per-corner question first, and checks that the four corners actually differ, recording the ones that do not in the session's settings file. The analysis reports the same check, so a log that is not really per-corner says so.
- **A log can be mislabelled.** The shape and the writer disagreed about one channel, so the header was one label short and every column after it named the wrong thing. The reader now refuses a file whose rows do not match its header, and `scripts/repair_log_headers.py` repairs the logs already written, checking the arithmetic before it writes.
- **The axis conventions came from the data, not from assumption.** `acc_g_0` is lateral, `acc_g_1` vertical, `acc_g_2` longitudinal and negative under braking; `ride_height_m_0` is the front, which dives about 12 mm under braking, and `ride_height_m_1` is the rear, which squats about 20 mm. Both are textbook for a GT3, which is the check that they are right.
- **The slip channel's unit is not established**, so it is reported as a distribution in raw units and no balance feature is built on it. A front-versus-rear slip balance is the feature the diagnosis most needs, and it needs a log with real per-corner data.
- **A track id can contain a hyphen.** The install ships `trento-bondone`, so splitting `TRACK-LAYOUT` on the first hyphen is a guess. The split now resolves against the install's track list, longest match first.
- **A single-lap session cannot attribute anything.** The existing records already show why the car-versus-driver gate needs pace variation: a nine-lap stint at Magione varies by 34.45%, while single-lap sessions vary by 0.00%.
- **Assetto Corsa already leaves a 9.8 MB telemetry dump on disk** (`aim/telemetry_dump.act`), and it opens with the driver, the car and the track in plain text. It was not used. The channel layout is implicit in a binary blob with no name table, so the cost of decoding it is high and the payoff uncertain, while the in-game bridge produces a self-describing file with exactly the channels the diagnosis needs. Recorded here so the question is not asked twice.
- **The pressure model closes on real data.** The Z4 GT3's tyres file declares `PRESSURE_STATIC=16` and `PRESSURE_IDEAL=26`, and its saved setup holds exactly 16 psi -- the car's own cold pressure, with the ideal hot pressure 26.
- **The game ships no telemetry logger and no shared-memory reader**, only three tutorial apps. The game's own Python API exposes 73 channels, which is what the bridge reads.

### Next

- The response-feature extractor: balance, thermal state, roll, rake, damper zones, braking and bottoming-out, computed from a real telemetry log.
- The causal knowledge base, in progress.
- The conversation layer on top of it.

### Still open

- Q3: which car and track should be the reference case for calibrating the surrogate? This is the one thing needed from the user, and it is the point at which a short driving session is genuinely required. The request will name the car, the track, the setup, the number of laps and what to watch for.

---

## 2026-10-25 — The second stint: what the game counts, and what the channels hold

### Landed

- **The game's lap counter now decides which laps count** (`ADR-0003`). The spline position finds the crossings and the game decides what they mean: a lap counts when the game's counter increments across the crossing, its time is the game's own `last_lap_ms` read on the tick the game commits it, and a lap the game invalidated does not count.
- **`select_laps` and `--faster-than`** on `analyse`. The command now shows every lap the trace contains with a state (`counted`, `not a lap`, `invalidated`, `too slow`), a second table of the car's response over the counted laps, and the number of laps that are not invalidated and inside the limit.
- **Contacts are no longer reported as cornering load.** The peak g figures now use a sustained peak rather than a plain maximum, so a hit does not turn into a cornering load the car never had, and the contacts are counted on their own.
- **The bridge is rewritten** around three kinds of channel — one reading for the car, four corners in one tuple, one corner named — with the column plan fixed when the log opens, so the header and the rows cannot disagree. The corner judgement moved out of the bridge, because a probe taken while the car is standing still sees the same reading on every corner.
- **The repair script** now checks every row, not just the first, and writes through a temporary file, so an interrupted run leaves the log untouched. It repaired the session log from 188 columns to 92.
- **102 tests passing**, ruff clean.

### Findings that changed the design

- **The log the driver just drove was written by the previous bridge**, and every corner channel in it was four copies of the same four values under sixteen names. Repaired and checked: all 85 716 rows hold identical copies, so nothing was lost.
- **Two of the 26 laps in that session are not laps.** The run from the pits at the start of the session, and the run from the pits back to the line after the car was put back to the pits at 27.8 % of the lap, at which point the game reset its own counter. The second was 43 s long and was being reported as the fastest lap of the session.
- **The game invalidates nothing in a practice session.** The flag is clear on all 85 716 samples, and a practice session writes no session record, so the cut count the race files carry is not available here.
- **The steering channel is in degrees and wraps.** It runs from −180 to +360, and the values above 180 are the other side of the wheel. The car's steering ratio is about 17:1 between the steering wheel and the road wheel.
- **Four channels are not what their names say** (`ADR-0004`). The front wheels' toe channel holds the steered wheel angle and not the toe. The core temperature does not track the surface temperature of the same tyre under any ordering. The camber channel swings to ±16 degrees while driving, so the static value has to come from the setup. The local velocity and angular velocity tuples are not the axes their names suggest. The tyre temperature holds −200 for the first 98 seconds of the session, which is the game's "no reading" marker.
- **The axle split of a corner tuple is settled** by the car's own camber ranges: the first two values are the front and the second two the rear, and they sit inside the ranges the car declares. The left and right within an axle rest on the game's wheel order and are recorded as the assumption they are.
- **Nothing in the log says which setup was in force.** The second session's setup file was written at the moment the session ended and holds `ARB_FRONT=1`, but that does not say which mark was in force for which part of the session. The telemetry cannot settle it either: the anti-roll bar has no channel of its own, and the load channels give the roll angle and the roll stiffness only through a model that is too crude to separate a change of anti-roll bar from a change of tyre temperature. A controlled A/B needs the setup recorded with the log, and the bridge is the place to put it.
- **Some stored values are in a finer unit than the car's declaration says** (`ADR-0005`). The Z4 GT3's setup holds `CAMBER_LF=-27` where its `setup.ini` declares a range of −5…−0.5 degrees. The car's own `suspensions.ini` gives a static camber of −2.8 and −1.4 degrees, the telemetry averages −2.84 and −1.62, and the file says −27 and −13: the file holds tenths of a degree. All four GT3s on this machine do it, and all 98 cars declare their camber in degrees, so the mismatch is in the format. The engine limiter and the fast dampers are outside their declared ranges in the same way, and the engine limiter is stored as its physical value rather than as the click index the declaration says. The `setups` command now reports a value that falls outside the range the car declares, and the write path still refuses those parameters rather than write a guessed unit.

### The session in numbers

- 26 laps found in the trace, 24 of them counted by the game, none invalidated by the game.
- **15 laps are not invalidated and faster than 1:14.** Best 1:12.015.
- Pace variation over those 15 laps is 0.66 %, which is tight; the driver said they were still learning the car and the track, and the fast laps come in a run at the end, so the pace is not yet a settled thing.

### Next

- The response-feature extractor: balance, thermal state, roll, rake, damper zones, braking and bottoming-out, computed from a real telemetry log.
- The causal knowledge base, in progress.
- The conversation layer on top of it.

### Still open

- Q3: which car and track should be the reference case for calibrating the surrogate? The recommendation stands: BMW Z4 GT3 at Magione, Slick Soft, 16 psi cold, with the planted-fault stint as the paired A/B.

---

## 2026-10-25 — The anti-roll bar A/B, and the kerbs

### Landed

- **The anti-roll bar A/B is measured.** The 15:42 stint was driven with the front bar at mark 1 (28 000 N/m) against the 14:59 stint at mark 4 (55 000 N/m), so the two are a paired test with the same driver, the same car, the same track and the same tyres.
- **The tool can tell which setup was in force, from the log.** Nothing in a log says it, but the body's roll moment does: the front axle's share of it moved from 0.583 to 0.550, the front load transfer fell from 3 524 to 3 324 N per gram and the rear rose from 2 521 to 2 718. That is what a softer front anti-roll bar does and nothing else does, so the change is confirmed from the telemetry alone.
- **Kerb strikes and wheel lifts are now measured** (`telemetry/features.py`): a corner carrying less than 150 N is off the road, and the vertical channel beyond 1.5 g is a kerb or a bump. Both are per lap, and both are reported by `analyse`.
- **106 tests passing**, ruff clean.

### The paired test

| | front bar mark 4 | front bar mark 1 |
|---|---|---|
| laps the game counted | 24 | 21 |
| laps under 1:14 | 15 | 12 |
| best lap | 1:12.015 | 1:12.656 |
| mean of the laps under 1:14 | 73.045 s | 73.084 s |
| spread of those laps | 0.482 s | 0.365 s |
| front share of the roll moment | 0.583 | 0.550 |
| front load transfer | 3 524 N/g | 3 324 N/g |
| rear load transfer | 2 521 N/g | 2 718 N/g |
| front slip against rear slip | 1.293 | 1.239 |

The softer front bar costs 0.64 s at the peak and nothing on a typical lap, and it makes the laps 24 % more repeatable. The car moves a little closer to neutral: the front was already sliding more than the rear, and the gap narrows.

### What the driver brought to the circuit

The driver comes from a Toyota GR86 on this circuit, and steps on the kerbs hard, because on a light rear-drive road car that is quick. On a 1 750 kg GT3 on slicks at 16 psi it is not. The measurements:

- a wheel is off the ground **48 times per lap** on the quick laps and **59 times** on the slow ones;
- **11 % of the log is hard sliding** and 5 % of it has a wheel in the air;
- the kerb habit is the same in both stints, which is what makes the paired test fair;
- the habit **moves with the pace**: the slow laps have 24 % more kerb lifts than the quick ones (correlation 0.34 and 0.59 with the lap time). By the rule in requirement R5 that is the driving, not the car.

A kerb strike also throws the wheel loads around far more than any adjustment does, so the samples around one have to be set aside before the car's behaviour can be judged. The paired comparison above does that: samples with a wheel in the air or a vertical bounce are dropped.

### Findings

- **The game's API publishes 73 channels and the bridge reads 37.** The ones it does not read are the ones the next features need: `Caster`, `CamberRad`, `SuspensionTravel`, `CGHeight`, `WorldPosition`, `Velocity`, `TyreContactPoint`, `TyreContactNormal`, `TyreHeadingVector`, `TyreRightVector`, `TyreVelocity`, `TyreRadius`, `NdSlip`, `SpeedTotal`, `PerformanceMeter`. The tyre geometry channels give the roll and the steering per wheel directly, and the contact normal gives the kerb strike without inferring it from the loads. The wheel identifier is needed for the tyre channels, and whether the game honours it has to be established before they are added, because a channel that ignores it writes the same value four times over.
- **There is no channel for the setup.** The game does not publish the anti-roll bar that is fitted, or the springs, or the ride height. The setup has to come from the car's own files, and the log has to be paired with the setup it was written under.
- **The tyre temperature channel returned nothing in the second stint**, only the game's "no reading" marker, so the two stints cannot be compared on tyre temperature.

### Next

- The anti-roll bar goes back to mark 4 for the setup being tuned. The peak is what a lap time is made of, and 0.64 s at the peak is worth more than repeatability while the driver is still learning the car.
- Before the bar is touched again, the springs and the ride height, which come before it in the ordering rule.
- The kerb habit is worth more than the bar: 48 wheel lifts a lap is a driver cost, and it is the reason the slow laps are slow.

### Still open

- Q3: the reference case for calibrating the surrogate. The recommendation stands: BMW Z4 GT3 at Magione, Slick Soft, 16 psi cold.
- The setup in force is still not recorded with the log, and the anti-roll bar measurement is the only way the log can say which one it was.

---

## 2026-10-25 — The program diagnoses and prescribes

### Landed

- **The car-versus-driver gate, in code** (`diagnosis/classify.py`). The test is what happens to a symptom when the pace goes up: a car that pushes pushes harder the more it is pushed, so its symptom is strongest on the quick laps, and a symptom that is strongest on the slow laps belongs to the driving. Both halves use the median, because a lap that went wrong is worth a lot to the mean and nothing to the median. Below four laps, or with no pace variation, the answer is "cannot tell".
- **The steady-state measurement** (`telemetry/balance.py`): the front axle's slip against the rear axle's, the body's roll moment split between the axles, the braking load split, and the rear's slip on the power. Ratios and differences only, because the game's slip channel has no unit this tool knows.
- **The resolver** (`diagnosis/prescribe.py`): a rule's candidate becomes one signed change in one car's own units. The direction comes from the car's own declaration rather than a list of names -- `softer` and `lower` move toward the declared minimum, `more` and `less` move toward the end of the range that is further from zero, which is what makes "more camber" on a negative camber range a more negative value. The amount is a click for a click-index parameter and the declared unit for a physical one. A candidate for an adjustment the car does not have is dropped, and a parameter whose stored value falls outside the range the car declares is refused, because its unit is not settled.
- **The `diagnose` command**: read a log, say what the car is doing, say which of it is the car's and which is the driving's, and write out the one change the tuning order asks for. It found the understeer in both stints, and the ride in the second one, and it prescribed the rear pressure in both.

### Findings

- **The rule book named adjustments no car has.** An audit of all 51 candidates found 20 naming a parameter no car declares: `WING_REAR` where the car has `WING_2`, `BRAKE_BIAS` where it has `FRONT_BIAS`, `DAMP_LF` and `DAMP_LR` where the car has four damper types per axle, `ROD_LENGTH_FL` where it has `ROD_LENGTH_LF`, `PRESSURE_RL` where it has `PRESSURE_LR`, a traction control the cars do not have, and a diff preload only six cars have. Every one of them is now an adjustment a car actually declares, and the car without it simply drops that candidate.
- **Two rule texts described the opposite of the change they named.** A stiffer rear anti-roll bar was described with a softer bar's sentence, and a softer front spring was said to make the car sit higher when it makes it sit lower. The spring now uses the wording the rule book already uses for the same change elsewhere.
- **The measured balance moves the way the physics says it should.** The front axle's share of the body's roll moment was 0.581 with the front bar at mark 4 and 0.548 with it at mark 1, and the front's slip against the rear's fell from 1.199 to 1.140. Both stints are diagnosed as understeering, the first with 22 of 24 laps agreeing and the second with 18 of 21.
- **A log without ride-height channels used to crash the feature layer.** It does not any more.

### Still open

- The rules' `expected` text is still prose. Nothing measures it, so a prescription cannot yet be confirmed or falsified, and the program cannot learn from what a change did. That is the next piece.
- The setup in force is still not recorded with the log, so a prescription is made from whatever setup is on disk.
- The alignment parameters are still not writable, because the unit the game stores them in is not settled (`ADR-0005`).

### The prescription, corrected twice

Two guards went in after the first version of the engine had been run on
the real logs, and both changed the answer.

**A pressure below the car's own cold pressure is refused.** The car
declares in its tyres file the pressure it is set up with when the tyre is
cold -- 16 psi for the Z4 GT3 -- and a rule that asks for a softer tyre
must not take it below that. The understeer rule's first candidate was
`PRESSURE_LR` less, and it was refused on exactly that ground.

**Within a stage of the tuning order, the stronger finding goes first.**
The ride height and the spring rate are both in the springs-and-ride-height
stage, so the order between them is decided by how strongly each finding
is held: the understeer is agreed by 18 of 21 laps and the ride is two
events in 21.

With both in place the prescription for the second stint is the front
spring softer by one step, 170 to 160 N/mm, which is the rule's own
mechanism -- more front mechanical grip across the whole speed range -- with
the cost stated: the car rolls more in the corners, which costs front grip
and brings back understeer at the fast corners.

**The anti-roll bar question is now closed by measurement.** The softer
front bar took the front axle's slip against the rear's from 1.199 down to
1.140 and moved the front's share of the body's roll moment from 0.581 to
0.548, which is what the rule says it does. The 0.64 s it cost at the peak
is the rule's own stated cost: the car becomes more nervous on turn-in.

### Two mistakes the driver caught, and what was done about them

The driver read the driving instruction as "drive this setup, ARB_FRONT still
at mark 1", and pointed out that the new telemetry build had never been
announced as something to install. Both were real, and both had the same
shape: something the driver had to act on was left in prose instead of
being produced and checked.

The causes, and the answers:

- **The instruction was written by hand, beside the prescription, and went
  stale.** It was issued from one session's diagnosis without the other
  sessions on disk being compared, and when the comparison changed the
  answer the earlier instruction was not retracted. `AGENTS.md` now carries
  R12, R13 and R14: one standing instruction, produced by the same code
  that produced the prescription, checked against every session on disk,
  with every required step checked in the world and stated with its
  location and its verification.
- **The tool never asked what was installed.** The bridge in the game was
  still the build from 13:11 while the tool had been written against a
  newer one, and nothing said so. The tool now reads the version out of
  the copy in `apps/python` and reports it in `telemetry` and `diagnose`,
  so a stale build is noticed before a log is written rather than after.
- **The instruction is now the tool's own output.** `diagnose` ends with
  the block the driver is meant to follow -- car, track, setup and the
  change, laps, and what to watch, with the values to watch them against.
  It cannot drift from the prescription, because it is built from it.

### The verification loop, built on the pair that was already on disk

The driver asked whether the verification work depended on the next stint
with the softer front spring. It does not: the two stints on either side
of the anti-roll bar change are already a complete pair, with one
parameter changed, a prediction written down in the rule book, and both
logs on disk. The whole thing was developed against them.

A prediction had to become something measurable first. Every candidate in
the rule book may now carry a `signature` -- the measures it should move
and the way -- and 21 of them do, in the rules the tool actually reaches.
The prose in `expected` is still there for the driver; the signature is
what the tool checks.

The check is made on the car's behaviour and not on the lap time, because
the lap time belongs to the driver and moves as that person learns. A
measure counts as moved when the change is larger than the scatter of
that measure inside the sessions, so a difference the car could have
produced on its own is not called a result.

On the anti-roll bar pair it reads:

    ARB_FRONT 4 -> 1 (softer)
      understeer_ratio:  1.2100 -> 1.1753  (falls, not far enough to say)
      front_roll_share:  0.5813 -> 0.5484  (falls, as predicted)
    confirmed: the measures that moved did so as predicted; understeer_ratio
    did not move far enough to say

The two measures are not equal in worth. The body's roll moment split is a
geometric fact about the car and repeats to within 0.002 from lap to lap.
The slip ratio depends on how the car was driven and scatters by 0.1
between laps in the same session. So the direct effect is the clean
measurement and the consequence is the noisy one, and the verdict says so
rather than averaging them.

**The claim made in the previous message was wrong.** The atlas would not
have caught the anti-roll bar on its own: the change improved the car's
behaviour, which is what the rule predicted, and the cost was paid in the
driver's time. What catches it is the atlas together with the pace
correction -- the qualifying laps got tighter from one stint to the next
while the peak got slower, which says the driver improved and the car did
not. The atlas records both halves; the correction is the part that was
missing from the claim.

### What the change was worth, and the memory that keeps it

The verification now says what a change was worth as well as whether it
worked, because the lap time and the pace are read together rather than
apart. A peak that got slower while the laps got tighter is either a car
that got slower or a driver who got more careful, and the tool says both
of the possibilities instead of choosing one.

    ARB_FRONT 4 -> 1 (softer)
      understeer_ratio:  1.2100 -> 1.1753  (falls, not far enough to say)
      front_roll_share:  0.5813 -> 0.5484  (falls, as predicted)
    confirmed: the measures that moved did so as predicted; understeer_ratio
    did not move far enough to say
      worth: the best lap went +0.641 s and the spread of the laps changed
      +3.08 %
      the peak got slower while the laps got tighter: either the car got
      slower or the driver got more careful. A reference driver would tell
      the two apart

Every response is written to the atlas, per car and track, with the
measures, the lap times, the pace and the verdict. The store is append-only
and written atomically, because a falsified response is still evidence:
it is the record of a hypothesis that did not survive contact with the
track, and the next prescription has to be able to see it.

### The reference driver, found on the machine that was already there

The plan's question Q1 -- can a session be started and laps restarted
unattended -- was answered by looking in the installation rather than by
guessing. The Custom Shaders Patch is installed here, and its
`new_behaviour.ini` already carries `[CUSTOM_AI] ENABLED=1`.

The patch lets an external program drive a car: the program creates
`AcTools.CSP.NewBehaviour.CustomAI.CarControls0.v0` and fills in the
throttle, the brake, the steering and the gear requests, and the patch
swaps that car's controller for one fed from the file. It publishes the
car's state in `AcTools.CSP.NewBehaviour.CustomAI.Car0.v0` -- the
velocity, the accelerations, the position, the gear, the lap time, the
best lap time, the position on the AI spline, and per wheel the contact
point, the contact normal, the load, the pressure, the core temperature,
the camber in radians and the slip angle in degrees. It also publishes
`SimState.v1`, which carries `pause`, `restart_session`,
`disable_collisions` and `time_scale`.

So the reference driver is the tool itself, following the AI racing line
it already reads from `ai/fast_lane.ai`, and the experiments stop costing
the driver half an hour each. The patch's state also settles two things
the telemetry could not: the camber comes with a unit, and so does the slip
angle.

What is left is one line in the game's own files, per track: Magione's
`surfaces.ini` needs `[_EXTRA_PERMISSIONS] ALLOW_CUSTOM_AI_MANIPULATION=1`
and extended physics. The tool is not allowed to write there, so it is the
one thing on the list that the user has to do.

The game's own AI is not the reference driver. It is a traffic driver: the
`AI_FLOOD` extension puts AI cars on the spline around the player in Track
Day, and the `AI=auto` switch that lets the AI take a slot over belongs to
the dedicated server. Neither drives the player's car in a local session.

### The stint that was lost, and the buffer that lost it

The driver ran a stint on 26 October with the front bar at mark 1. The log
it produced is zero bytes. The bridge opens the log when the car connects
and flushes it every two thousand rows, which is forty seconds at fifty
hertz, and the header it wrote was still in the buffer when the game was
closed. A session that ends inside that window leaves an empty file, and an
empty file looks exactly like a session that never happened.

The bridge now flushes the header on its own and the rows every tenth one,
so a game that is closed costs a fifth of a second and not the whole
session. The tool flags an empty log for what it is, and reports which
bridge build is installed, so a stale build is noticed before a session
rather than after one.

### The anti-roll bar pair, measured the same way on both

Only the laps the game counted that came in under 1:14, and only the
samples where every wheel was on the ground, because a kerb strike moves
the loads more than the bar does.

| | mark 4 (55 000 N/m) | mark 1 (28 000 N/m) |
|---|---|---|
| laps under 1:14 | 15 | 12 |
| best lap | 1:12.015 | 1:12.656 |
| mean of those laps | 73.045 | 73.084 |
| spread of those laps | 0.482 s | 0.365 s |
| front load transfer | 3 511 N/g | 3 316 N/g |
| rear load transfer | 2 526 N/g | 2 724 N/g |
| front slip against rear slip | 1.273 | 1.227 |
| steering activity | 320 °/s | 298 °/s |

The driver's own reading of the car was right on both counts, and the
measurements say why. The softer front bar moved the body's roll moment
rearward: the front axle's share fell from 0.582 to 0.549, the front kept
more of its grip, and the car moved toward neutral with the front sliding
1.227 times the rear instead of 1.273. The cost was at the peak, 0.64 s
of it, and the cause is the rule's own counter-effect: a front that rolls
less is a front that takes longer to settle when the direction changes.

The repeatability improved by 24 % and the steering activity by 7 %, which
is what "more stable" means in a lap time. Neither is worth 0.64 s at the
peak, which is why the bar goes back to mark 4.

### The kerbs

A wheel is off the ground 48 times a lap on the quick laps and 59 times
on the slow ones, and the difference follows the pace. That is the
habit of a driver who learned the circuit in a light rear-drive road car,
where the kerbs can be used, and it costs more than the anti-roll bar
ever did.

## 2026-10-26 -- the 26 October stint was lost to a one-argument call

### What happened

The stint with both front springs at 160 produced a log with a header and
no rows: `ac-20261026-150144.csv`, 1 273 bytes, zero samples, across
about sixteen minutes of driving. The game logged nothing about it. The
file was created at 15:01:44 and last written at 15:18:27, when the game
closed, which meant the header had been written and the rows never had.

The cause was in the bridge. The rewrite that gave the bridge a fixed
column plan changed `_read_values` to take the plan, and the call site was
left calling it without:

    row = _read_values()          # _read_values(plan) needs the plan

So every sample raised `TypeError: _read_values() missing 1 required
positional argument: 'plan'`. The game swallowed it without a word. The
bridge had been rewritten to stop a column being written four times, and
the one change that broke it was the kind that looks like nothing.

### What the game itself kept

The session was not lost, only our copy of it was. The game writes the
setup it used to `setups/bmw_z4_gt3/generic/last.ini`, and that file
settles what the car was running: `ARB_FRONT=4`, `SPRING_RATE_LF=160`,
`SPRING_RATE_RF=160`, `ARB_REAR=5`, `PRESSURE_*=16`, `WING_1=1`,
`WING_2=5`, `FRONT_BIAS=72`. So the stint was the third cell of the paired
test -- mark 4, with the front springs two clicks softer -- and not
something else.

That also closes a gap: the tool could not tell from a log which setup was
fitted. The game's own `last.ini` can be read for exactly that, and it is
written whether or not our bridge is working.

### The fix, and the check that would have caught it

- The call is fixed, and the bridge is now `0.3.0`.
- The bridge no longer lets an exception out of `acUpdate`. A channel that
  misbehaves costs one sample, not the session, and the failure is written
  to a `.err` file beside the log instead of into the void.
- The bridge records its own health in the `.meta` file beside the data:
  `bridge_version`, `bridge_ok` and `errors`. A log with a header and no
  rows is now distinguishable from a session that never happened.
- The tool checks the copy of the bridge that is actually in the game, by
  driving it the way the game drives it with a stand-in for the game's
  API, in a temporary folder. `acautotune telemetry` prints
  `self-test: the bridge in the game writes rows` or says why it does not.
  Against the installed build it says:

      self-test failed: the bridge raised out of acUpdate:
      TypeError("_read_values() missing 1 required positional argument: 'plan'")

  which is the failure that cost the stint, named, before anyone drives.
- `acautotune diagnose` runs the same check, because the instruction it
  prints asks the driver for a session: if the bridge cannot write a row,
  the session it is asking for would be lost.

### The rule that came out of it

R15 in AGENTS.md: answer the question that was asked, first and briefly.
The driver asked how to set the spring rate and was answered about
something else. The answer was not wrong; it was not the answer.
### What the 26 October session actually was

The game kept its own record of the session, and the tool can now read it:
`acautotune laps` parses `Documents/Assetto Corsa/aim/telemetry_dump.act`,
the dump the game writes at the end of every session whether or not our
bridge is working. It is a memory dump of the game's telemetry structures
-- the channels, their rates and their samples -- and the format was found
by reading the file and checking every claim against the game's own log.

`LAP_BEACON` turned out to be a lap *counter*, not a lap time, so the lap
times come from the instants it steps, and `SPLINE_POSITION` is what tells
a real lap from an abandoned attempt.

The session was eight laps:

| lap | time | | lap | time |
|---|---|---|---|---|
| 1 | 1:12.880 | | 5 | 1:15.190 |
| 2 | 1:13.600 | | 6 | **1:12.800** |
| 3 | 1:13.270 | | 7 | 1:15.340 |
| 4 | 1:36.750 (off) | | 8 | 1:12.990 |

Five of the eight were under 1:14. The session began with three aborted
attempts, the car put back on the grid each time, and two of the eight
laps ended in an off -- the lap-4 minimum speed is 0 km/h.

The setup the session ran is known too, from the game's own `last.ini`:
`ARB_FRONT=4`, `SPRING_RATE_LF=160`, `SPRING_RATE_RF=160`, `ARB_REAR=5`,
`PRESSURE_*=16`, `WING_1=1`, `WING_2=5`, `FRONT_BIAS=72`. So it was the
third cell of the paired test: mark 4 with the front springs two clicks
softer.

### Reading it against the 25 October stint

| | mark 4, springs 170 | mark 4, springs 160 |
|---|---|---|
| laps the game counted | 24 | 8 |
| laps under 1:14 | 15 | 5 |
| best lap | 1:12.015 | 1:12.800 |
| mean of the laps under 1:14 | 73.045 | 73.108 |
| spread of those laps | 0.482 s | 0.328 s |

The mean of the quick laps is the same to within a sixtieth, the spread is
tighter, and the peak is 0.785 s slower. That is the shape of a car that
works more consistently and gives some of it away at the peak -- which is
what a softer front spring is supposed to do, but the numbers do not
separate the spring rate from the day: eight laps, two offs and three
resets is a thin sample.

What cannot be checked at all is the balance. The game's dump has no
per-corner slip angles and no wheel loads, so the rule's predicted effect
-- the front's share of the roll moment falling, the front sliding less
against the rear -- cannot be measured on this session. The verdict waits
for a clean run with the fixed bridge.

## 2026-10-26 -- the working contract, merged in

The working rules of this project are now written down in `AGENTS.md`,
under "How to work", and they are binding in the same way as the numbered
requirements: no exceptions, no exemptions, and none of them excused by
being one-off, temporary, or made in good faith.

They cover the language and the wording, how a question is answered, how a
design is arrived at and reported, how code is edited, what the machine
and the web are used for, and how dependencies and failures are handled.

Three of them changed the code on the day they landed:

- **Imports are not defended.** `paths.py` wrapped `import winreg` in a
  `try`/`except ImportError`, on the theory that the tool might run
  somewhere that is not Windows. The tool is Windows-only by definition,
  so the import is now direct and the exception is gone.
- **Intermediate results stay in the project.** The bridge self-test used
  the system temporary directory for the copy of the bridge it drives. It
  now uses `var/bridge-check/`, which is inside the project and listed in
  `.gitignore`, and removes what it made.
- **A new module does not open with a docstring.** The two modules added
  on 26 October opened with one; both now carry their explanation as
  comments inside the module, and the format of the game's own telemetry
  dump is written down there where the reader is.

The scratch scripts left in the system temporary directory by the sessions
of 25 and 26 October were removed. Everything they found is in this log
and in the code.

## 2026-10-26 -- the 160 springs, measured, and two defects in the loop

### The session

The bridge 0.3.0 was installed, the self-test passed, and the session was
logged: 44 308 samples over 920 seconds, eleven laps the game counted, ten
of them under 1:14 and a best of **1:11.990**. The driver had not noticed
a difference against the 170 springs; the measurements had.

| | springs 170 | springs 160 |
|---|---|---|
| laps the game counted | 24 | 11 |
| laps under 1:14 | 15 | 10 |
| best lap | 1:12.015 | **1:11.990** |
| mean of the laps under 1:14 | 73.045 | 72.847 |
| understeer ratio | 1.1992 | 1.1369 |
| front's share of the roll | 0.5811 | 0.5742 |

Both measures the rule names fell, which is what the rule says a softer
front spring does, so the hypothesis was **confirmed**: the understeer
falls and the front's share of the roll falls. The pace moved with it --
the best lap 0.025 s quicker and the laps 4.19 points tighter.

### The rule was the wrong one, and the tool did not know

The first run of the check said "unclear", and it had tested the wrong
hypothesis. The tool found the rule by looking for a candidate with the
same adjustment and the same direction, and took the first one it found.
The front springs, made softer, are proposed by three rules -- the
understeer rule, the ride-height rule and the low-speed understeer rule --
and they predict different things. The ride rule says the car stops
bottoming out; the understeer rule says the understeer falls. The check
measured the bottoming events, which did not move, and said nothing could
be said.

The rule is part of the hypothesis, so the tool now asks for it:

- `verify` takes `--rule <id>`, and refuses when more than one rule
  proposes the change, naming them. It never picks one silently.
- The direction is read in the rule's own words against the range the car
  declares, so a rule that asks for "more camber" is understood as well as
  one that asks for a "softer spring". Before this, the direction was
  guessed from the physical value, which could only ever find the rules
  that say "softer" or "stiffer".
- The atlas records the rule with each response, so a later prescription
  can see which hypothesis was tested.
- The instruction names the rule and what it expects, so the check that
  follows the session is made against the prescription that was made.

### The instruction is now a file

There was no standing instruction anywhere: it was printed and it lived in
the conversation, and the check was made against whatever the driver typed
on the command line. The prescription and the check could disagree, which
is the same class of defect as the bridge writing a header that disagrees
with its rows.

The prescription is now written to `var/instruction.json`: the car, the
track, the rule, the adjustment, the value before and after, the other
corner of the axle, what the rule expects to move, and the session it was
made from. The check reads it, so the whole loop is one command:

```
acautotune verify --file <the new log>
```

The car, the track, the adjustment, the values, the rule and the session
to compare against all come from the instruction, and a check that names
something else says so before it starts.

### The atlas was rebuilt

The atlas held three records, two of them the same comparison twice and
the third a response recorded against the wrong hypothesis. It was rebuilt
from the logs with the fixed code, and holds two records now, each with
the rule that was tested: the anti-roll bar from 4 to 1, and the front
springs from 170 to 160. Both confirmed.

## 2026-10-26 -- the front springs at 150, and what the measurements said

### The session

Fourteen laps the game counted, ten of them under 1:14 and a best of
1:11.980. The driver's reading was that the car felt clearly less stable
and slower to accelerate than on the 160 springs, and that the personal
best was probably the driver improving rather than the car.

The measurements say three things, and none of them is what the driver
felt.

| | springs 170 | springs 160 | springs 150 |
|---|---|---|---|
| laps the game counted | 24 | 11 | 14 |
| best lap | 1:12.015 | 1:11.990 | 1:11.980 |
| understeer ratio, median of the laps | 1.2100 | 1.1369 | 1.1303 |
| front's share of the roll, median of the laps | 0.5813 | 0.5742 | 0.5697 |
| each lap cost against the best | 4.22 s | 2.04 s | 4.42 s |
| contacts per lap | 0.21 | 0.09 | 0.07 |
| kerb strikes per lap | 0.79 | 0.36 | 0.43 |
| top speed, mean of the laps | 236.3 km/h | 236.7 km/h | 235.2 km/h |
| acceleration at full throttle | 4.04 m/s² | 4.00 m/s² | 4.01 m/s² |

**The car did not get less stable.** It had fewer contacts per lap and
fewer kerb strikes per lap than on the 170 springs, and it gave away the
same time per lap. The session that was tidy was the 160 session.

**The acceleration did not change.** The straight line from 150 to 210
km/h took 5.587 s, 5.575 s and 5.592 s in the three sessions, and the
acceleration at full throttle is the same to within a hundredth of a
metre per second squared.

**The personal best was the driver.** The best lap improved by 0.025 s
and then by 0.010 s, with the setup changing in between, and no measure of
the car moved with it.

What did move is the roll: the front's share of it fell at every step,
which is the rule's own mechanism, and the rule's cost is that the car
rolls more in the corners. The understeer ratio followed the roll down
from 1.2100 to 1.1303, and the last step of it was inside the scatter of
the laps.

### The verdict was too kind

The check said "confirmed", and it had no reason to. The rule names two
measures: the understeer ratio, which is the symptom, and the front's
share of the roll, which is the mechanism. The mechanism moved as
predicted and the symptom did not move far enough to say, and the verdict
was "confirmed" because one measure had moved in the right direction.

A rule that holds for one measure and not for another has not been
confirmed. There is now a level between the two:

- **confirmed** -- every measure the rule names moved as it said it would
- **partly confirmed** -- the measures that moved did so as predicted, and
  the rest did not move far enough to say, and the measure that stayed
  quiet is named
- **falsified** -- a measure moved the other way
- **unclear** -- nothing moved far enough to be called a result

The atlas records the level, so a rule that only half held is not
remembered as though it held. The atlas was rebuilt with the new levels:
the anti-roll bar is partly confirmed, the front springs from 170 to 160
are confirmed, and the front springs from 160 to 150 are partly
confirmed.

### The check now says what a session cost

The check said the best lap and the spread of the laps, which are the
driver's numbers, and left the car's own out. It now says what each lap
cost against the session's best, how many contacts and kerb strikes there
were, and what the car did on the straight: the top speed and the
acceleration at full throttle.

Those are the numbers that answer "the car feels less stable" and "the
acceleration feels slower", and they are the numbers the next
prescription will be checked against. A rear wing costs drag, and the
drag shows up in the top speed and the acceleration, so the next change
can be judged on the same terms it was made.

### The straight line is a measurement now

The acceleration is the speed the car gained over the time it spent at
full throttle, and the top speed is the highest each lap reached. Both
are per lap, both are compared the same way in every session, and neither
needs a threshold chosen for one car.

### The prescription reads the memory

The prescription now prints what this car has already been told here and
what came of it, and it does not offer a change to a value the car has
already had on this track, because the answer to that is already known
and the atlas holds it.

The next change is the rear wing from 5 to 6, which is what the rule
book asks for now that the springs are at the end of their range and the
rear pressure cannot go below the car's own cold pressure.

## 2026-10-27 -- the rear wing at 6 degrees, and what the car did

### The session

Eighteen laps the game counted, fifteen of them under 1:14, and a best of
1:11.899. The driver's reading was that the car felt more stable, that the
acceleration on the straights was slower, and that the personal best was
probably the driver getting better.

The measurements agree with two of the three and put a number on the third.

| | before (wing 5) | after (wing 6) |
|---|---|---|
| laps the game counted | 24 | 18 |
| best lap | 1:12.015 | 1:11.899 |
| understeer ratio, median of the laps | 1.2100 | 1.2076 |
| each lap cost against the best | 4.22 s | 2.04 s |
| contacts per lap | 0.21 | 0.11 |
| kerb strikes per lap | 0.79 | 0.50 |
| top speed, mean of the laps | 236.3 km/h | 236.4 km/h |
| acceleration at full throttle | 4.04 m/s² | 3.93 m/s² |

**The car was more stable.** Fewer contacts and fewer kerb strikes per
lap, and the session gave away half the time per lap that the 170 springs
session did. That is the driver's own reading, measured.

**The acceleration was slower.** A tenth of a metre per second squared,
which is two and a half per cent, and the rule says so: more wing is more
drag. The top speed did not move, because the top speed on this circuit
is set by the corners before the straight rather than by the straight
itself.

**The personal best was the driver.** The peak has improved in every
session: 1:12.015, 1:11.990, 1:11.980, 1:11.899. The car's own measures
did not move with it.

**The claim did not hold.** The rule says the understeer falls when the
wing goes up, and the understeer ratio went from 1.2100 to 1.2076, which
is inside the scatter of the laps. The verdict is unclear: the change
moved the car's stability and paid for it in acceleration, and it did not
move the balance the rule was about.

### The session changed three things, and the tool now says so

The standing instruction was written against the 150 springs and the
anti-roll bar at mark 1. The session was driven with the springs back at
170 and the bar back at mark 4, with only the wing changed. That makes
the comparison against the 170 springs session a clean one-change
comparison, which is the comparison the numbers above use.

The tool could not know that: it had no way to see that the session ran a
different setup from the one the instruction asked for. It can now. The
instruction records the whole setup the prescription was made from, and
the check compares it with the setup the game recorded for the session
that followed, and names every adjustment that moved besides the one the
instruction asked for.

### The memory decides what is offered

The prescription now asks the atlas before it offers anything:

- the rear wing is not offered again in the same direction, because the
  last time it moved the wing nothing moved, and the rule's own advice
  comes with the refusal;
- the front springs are not offered, because the car has already been at
  160 and the rule was confirmed there;
- the rear pressure is not offered, because it would fall below the car's
  own cold pressure.

What is left is the anti-roll bar from mark 4 to mark 3, which is the
direction that was partly confirmed on 25 October: the roll fell as the
rule says, the understeer did not move far enough to say, and the peak was
0.641 s slower.

### The game's own dump had two faults, and both are fixed

The dump the game writes at the end of a session is the fallback for a
session the bridge lost, so it has to be right.

**The marker was a pointer.** The reader found the channel blocks by a
field that read 0x7ffc in one session and 0x7ff8 in the next: it is the
low half of a pointer into the game's own memory. The reader now walks
the blocks instead, by the name, the rate and the count.

**The laps were being paired wrongly.** The recovery matched each line
crossing with the next counter step, but the game publishes a lap a
moment after the car goes over the line, so every other lap was dropped:
the 27 October session came out with eight laps when the game counted
eighteen. The laps are the stretches between the crossings, and the
counter says which of them were counted. The dump now gives eighteen
laps, fifteen of them under 1:14 and a best of 1:11.900 against the
bridge's own 1:11.899.

## 2026-10-27 -- the car pushes on turn-in, and now the tool says so

### What the phases of a corner show

The balance was measured over the whole lap: the front's slip against the
rear's, over every corner sample. That cannot tell a car that pushes on
turn-in from a car that pushes mid-corner, and the rule book answers those
two complaints differently.

The measurement now splits each named corner into the three parts it has
-- the entry, the middle and the exit, a third each -- and measures the
understeer in each. Every session on disk says the same thing:

| | entry | mid-corner | exit |
|---|---|---|---|
| springs 170, wing 5 | 1.5586 | 1.2505 | 0.9165 |
| springs 160 | 1.3831 | 1.2349 | 0.8246 |
| springs 150 | 1.4600 | 1.1860 | 0.8641 |
| wing 6 | 1.5023 | 1.2490 | 0.9202 |

The car pushes on turn-in in every one of them, by a quarter of the ratio
against the middle of the corner, and it does not push at all on the exit,
where the rear is working on the power.

The comparison is paired -- the same lap, two parts of it -- and it has to
clear both the scatter of the laps and a margin worth naming, so a
difference of a fraction of a percent leaves the complaint open.

### What it changed in the prescription

With the phase named, the turn-in rule answers the complaint, and the
rule's own candidates come with it: the front toe-out and the front bump
damping, before the anti-roll bar. The ordering gate then reaches the
alignment, which is where the tuning discipline says the alignment belongs.

The tool now prescribes one click of front toe-out, mark 5 to mark 4, and
expects the turn-in understeer to fall with it. The rule's signature was
changed to name the measure it is about -- `entry_understeer_ratio` --
and the mid-corner rules now name the mid-corner one, so the check after
the next session measures the part of the corner the rule is about.

All four sessions on disk give the same answer, which is the answer a
race engineer would give: the car does not turn in, and it is not the
springs.

### The toe rule asked for five clicks

The turn-in rule asked for five clicks of toe, which on this car is the
whole range: from neutral to five degrees of toe-in. The amount was
written as if it were in the game's own unit, but the parameter stores a
click index, so five means five clicks. It is one click now, which is the
smallest change the car's own slider offers.

## 2026-10-27 -- the reference driver

### What the program does now

`acautotune drive --car bmw_z4_gt3 --track magione --laps 3` takes the car
and drives it: it creates the controls file the patch watches for, waits
for the patch to take the car over, and then writes the controls a hundred
times a second until the laps are done.

The controller is a pure-pursuit over the game's own racing line, which
this project already reads for the track model. The patch publishes where
the car is on the track as a fraction of the lap, so the controller knows
where it is without matching world coordinates at all.

- **Where it points.** A point on the line a fixed distance ahead, found
  from that fraction. The steering angle is the pure-pursuit angle for
  that point and the car's own wheelbase.
- **How fast it goes.** A speed profile along the line: the cornering
  limit from the line's own curvature and the grip the car has, then a
  backward pass so the car can still stop in time for what comes next.
- **What it writes.** The steering as a fraction of the car's own steering
  lock, and the throttle or the brake from the gap between the speed
  limit and the speed the car is doing.

Every number comes from the car's own files: the wheelbase from
`suspensions.ini`, the mass, the steering lock and the steering ratio from
`car.ini`. A car that does not declare them is refused rather than driven
with a guess.

### The steering sign was measured

The patch does not say which way is left, and getting it wrong means the
car turns out of every corner. It was measured from a real session: over
the corner samples, the lateral force pointed into the corner in ninety
per cent of them, which fixes the direction the line turns in, and the
steering went the other way in eighty-seven per cent, which fixes the
patch's sign. A positive steer turns the wheels to the left, as the
driver's own hands do. The measurement is written down beside the code
that uses it (`ADR-0007`).

### Where it stands

The controller is tested on a line of known shape -- a circle of known
radius, whose curvature the reader recovers exactly, and whose speed
limit follows from the grip. It has not been run against the game yet,
because the game was not running.

What the first live run has to settle:

- that the car follows the line rather than turning into the first
  corner, which is the steering sign and the lookahead;
- that the session restart puts the car back on the line with the
  controls applied;
- and whether the game picks up a setup that was changed between two
  drives, which is what an unattended run of several changes needs.

## 2026-10-27 -- the assistant

### The conversation layer

The conversation is the product's surface, and it is the other half of
what the program is for: a mechanic who asks what the car is doing and
gets an answer, and who can then ask for the change to be made.

`acautotune chat --file <the log> --car <the car> --at <the track>`
opens it. The assistant reads what the driver says, turns it into the
complaint the rule book is keyed on, retrieves the rule that answers it,
and says the tool's own measurements back.

The split is the one the design fixes: the model interprets and narrates,
the tool decides. The complaint is checked against the rule book's own
vocabulary, so a symptom no rule covers cannot be answered at all, and the
model is given the measurements as facts and told that a number which is
not among them is a number it made up. The tool prints those numbers too,
so the driver can check the answer against them.

The order the change is made in is not the model's: the ordering gate
still decides, and the atlas still refuses a change the car has already
had, or one that moved nothing in the same direction. That logic now
lives in one place -- `diagnosis.playbook.plan` -- so that the command
that prints the prescription and the conversation that explains it cannot
disagree.

### The model the program can reach

The client follows the same protocol the machine's own reference client
uses, and takes its settings from the environment when they are set there
and from the machine's provider configuration otherwise.

The providers this machine knows are not all usable from a program: the
main one holds a placeholder key, one plan refuses the models it is asked
for, and the other is rate-limited at the moment. The request shape is
right -- the endpoints answer with their own errors -- and the settings
resolution is tested: a provider whose key is a placeholder is passed
over, and one with a real key is used.

So the conversation is built and tested, and the one thing it has not done
is talk to a model that answered.

## 2026-10-27 -- the loop that drives, measures, changes and drives again

### What the loop does

`acautotune tune --car bmw_z4_gt3 --track magione --laps 3 --rounds 2`
is the loop the program exists for:

1. the car drives itself, round after round, with the reference driver;
2. the tool reads the log the bridge wrote for that round and measures it;
3. the tool decides one change, by the same path the `diagnose` command
   uses, with the atlas refusing anything the car has already had;
4. the change is written to a setup file in the user's own setups folder;
5. the session is restarted and the car drives again;
6. the last round's change is checked against the round before it, by the
   same rule that made it, and the result is recorded in the atlas.

### Writing the setup the game will use

The game loads the car's setup from the file it keeps in the setups folder,
so a loop that changes the setup between two drives has to write that file.
That is the one write the rules reserve for the user, and the question of
whether the program may do it was put to the user and left unanswered, so
the program does not do it unless it is asked: the change is written to a
new setup file with a name that says what it is, and the loop stops and
says which file to load. With `--apply` the program writes the file the
game keeps as well, which is the explicit request the rule asks for.

Whether the game picks that file up when the session restarts is one of
the things the first live run has to settle. The game holds the setup in
memory while the session runs, so it may well write that file over the
program's copy when it is restarted, and the whole route may have to be
found another way.

### What is tested and what is not

The decision the loop makes is the same decision the `diagnose` command
makes, and it is tested: the ordering, the atlas's refusals and the
resolution are all covered. The driving is not: it needs the game, and
the game was not running.

### The conversation writes the change

The assistant can now make the change, not only explain it. Typing
`apply` writes the change the tool decided on to a new setup file, with a
name that says what it is, and the driver loads it in the game. The word
is the program's, not the model's: the model interprets and narrates, and
the program acts on what it was told.

Two paths disagreed while this was being built, and both were wrong in
the same way. The conversation measured the session without the track's
corners, so it never named the corner phase, so it answered with the
general rule instead of the turn-in rule, so it would have written a
different change from the command that prints the prescription. The
corners now reach every path, and the ordering and the atlas's refusals
live in one place, so the two cannot disagree.

## 2026-10-27 -- the patch's interface is read, and the car is not driven

### What the live session found

The reference driver was run against the game for the first time. The patch
saw the request and published the car's state; the car did not move, and its
inputs stayed the game's own. A request for full throttle left the car
standing still with the game's brake on for five minutes.

Reading the patch's interface out of the game rather than assuming it was
most of the work:

- The request for the car has to exist before the session starts. The patch
  looks for it while the session's cars are set up, so a request that
  arrives after the game is running is never seen. The program opens the
  request first and starts the game after it.
- The three structures' layouts were checked against the game itself. The
  controls are 72 bytes, with the three clutch flags at offsets 41 to 43 and
  the shift flag at 68. The session control is `SimState.v0` with four bytes
  and `SimState.v1` with eight. The car's state is 672 bytes, with five
  numbers of damage and the four wheels after them. The reader had been
  handing the wheels' numbers to a second unpacker, so every drive stopped
  at the first wheel, and the session control was written to a name the
  patch never reads.
- Every condition the patch's own documentation lists was met: the custom AI
  is enabled in the patch's configuration, the track allows the manipulation
  and carries the `extended-` mark on the `WAV_PITCH` of its first surface,
  and the car carries the `extended-` mark in its own `car.ini`. On this
  machine exactly one car carries the car's mark: the Cadillac CT5V
  Blackwing. It did not move either. The mark is therefore not what was
  missing, and what is missing is not yet known.

### What the program does by itself now

`acautotune drive --car ... --track ... --laps ... --launch` opens the
request, starts the game, waits for the session, checks that the car is on
the racing line it was asked to follow, and reads the car's state. A lap is
counted only when the car has been moving: a session that starts again puts
the car back at the line, and the jump of the fraction of the lap is not a
lap. The lap time is the program's own clock between two counted laps.

### The bridge carries the patch's own channels

The patch's functions are now in the log: the damper's travel and force, the
bump stop's movement, the spring's force, the suspension's travel, the toe,
the brake disc's temperature, the tyre's carcass temperature and its inner,
middle and outer surface temperatures, the aerodynamic roll, and whether the
car runs the extended physics at all. They do not all take the same
arguments, so the bridge works the call out at run time and keeps the one
that answers.

The tyre's temperature spread is a measure now: the difference between the
outer edge and the inner edge of the contact patch, which is what the
thermal rules will be signed against.

### What is still open

- The car is not driven. The route the patch's own scripting interface
  offers is the next one: it can override the steering and the pedals of the
  user's car directly.
- The session the program drives is the one the game's session file
  describes. Changing the car or the track is the owner's action, in the
  same way as loading a setup.
- The setup the game loads is the file the game keeps, and the loop cannot
  write it without being asked.

## 2026-10-27 -- the controls reach the car through the patch's Lua app

### The chain, and where it stops

The patch's custom-AI interface does not hand the car over on this machine,
so the controls go through the patch's own Lua app instead:

- the program writes the five controls it wants into a file beside the
  logs the in-game app writes;
- the in-game app reads that file after every frame and puts the numbers
  into the patch's shared storage;
- the patch's Lua app reads them and applies them to the car's controls.

The chain was measured end to end. The patch's log carries the numbers the
app was given, and the game's own input state carries the throttle the
program asked for: `game gas 1.000`.

Two things stopped the car, and both were found by reading the game's own
state rather than by guessing:

- The game's Python has no ctypes, so the in-game app cannot read the
  patch's shared memory and the controls have to go through a file. The
  bridge stopped loading altogether the first time it imported ctypes, and
  the game said nothing about it.
- The car's gear was in neutral and the car was parked. A car with the
  throttle pressed and no gear engaged does not move.

### The app

The app is part of the project, in `lua/ACAutoTune`, and it is installed
into the game's own folder of Lua apps. The tool does not write there: it
says whether the app is installed and where it has to be put, the way it
says whether the telemetry bridge is installed.

The app applies the controls every frame and reports what it was given
once a second in the patch's own log, so a session that does not drive says
why.

### What is still open

- The car's gear and the parked state are the next things to settle.
- The patch's functions that press the pedals say they invalidate the lap,
  so the lap times of a driven session may have to come from the program's
  own count rather than from the game's counter.

## 2026-10-27 -- every rule candidate carries a signature

### The rule book can now be checked

Twenty-nine of the fifty candidates in the rule book carried no signature: the
rule said what should happen, and nothing said what to look at to find out
whether it did. The measures they needed now exist, so every candidate
carries one.

The new measures:

- the spread across the tyre's tread, the outer edge against the inner one,
  and how much hotter the middle of the tread is than the hotter of the two
  edges. The bridge already logs the three temperatures of each tyre.
- the front's and the rear's share of the braking, and the front's and the
  rear's slip under the brakes, so the brake bias and the lockups can be
  checked.
- the rear axle's share of the body's roll moment, which is what the front
  does not have.

The thermal rules are signed against the temperature profile of the tread:
a higher pressure brings the centre of the tread back onto the road, so the
middle gets hotter than the edges, and a camber change moves the heat from
one edge to the other.

### The guard

A test walks the rule book and says what it finds: every candidate carries a
signature, every signature names a measure the lap carries, and every
signature says which way the measure should move. A measure that does not
exist, or a direction that is not one of the two, fails the test rather than
quietly making the check unclear.

### The app that drives the car

The patch moved the app aside. It does that with an app that has stopped the
game, and one of the app's calls is the likely cause. The tool now says so
plainly instead of reporting that the app is missing, and the app is not put
back until the call that stops the game has been found.

## 2026-10-27 -- the gear and the autopilot

The app switches the game's autopilot on for the car, which puts it in first
gear and hands its controller to the patch. The app's report says so every
second: `gear 1 ai true`.

The report also says where the controls still stop. The game's own
channels keep the brake at 1.0 and the throttle at 0.0, and the patch says
its override has not been read by the physics in the last couple of frames.
The override can only raise the brake and lower the throttle, never the
other way round, so a brake the game itself holds cannot be let go through
it.

The next thing to settle is that brake, and then whether the patch's own
functions to press the pedals reach a car that runs the patch's physics.

## 2026-10-27 -- the game's own autopilot drives the car

The car drove seventeen laps at Magione by itself, and the inputs say the
game's own driver was at the wheel: the throttle at its maximum in 55 per cent
of the samples, the brake above 0.9 in 10 per cent, never both at once, the
gear from one to seven and the steering at both locks. The program's inputs
for that session were the throttle at its maximum and the brake at nothing,
and the car did the opposite of what the program asked at every corner.

So the game drives the car and the program asks for the laps. The app is cut
down to the call that works: it hands the player's car to the autopilot once,
and says every second what the game made of it. The control override, the
forced pedals and the gear helper are gone, because each of them reaches into
the physics of a car that may not have any, and one of them is what stopped
the game.

What the patch does with a car is read from the machine now:

- the patch's own physics for every car is a switch in the game's
  `general.ini`, and it is off; the user's own copy of the file is empty.
- a car says which physics it runs in its own `car.ini`: the Cadillac CT5V
  Blackwing says `VERSION=extended-2` and carries the patch's physics, the
  Z4 GT3 says `VERSION=1` and does not.

The tool checks the world before it asks the car to drive. The app has to be
installed in the game and be the one this project ships, and the telemetry
bridge has to work; if either is missing, the program refuses to start a
stint, says where the missing thing belongs and says how to confirm that it
took. The patch's own settings are stated as well, because they answer a
different question: whether the program can drive a car by hand.

The app is not put back in the game yet. The driving test waits for the
owner to say when the game may be taken over the screen.

The laps are now counted by the game's own counter, read from the log the
bridge writes while the session runs, so a stint that is still going on can
be counted and not only a finished one. The reader was checked against the
recorded session of the seventeen laps and gives the same seventeen laps and
the same times as the feature layer: 73.198, 73.580, 72.029 and on to 87.920
seconds, the best of them 71.532.

The session's own controls have their own place now, so a session can be
restarted without asking for the car. Asking for the car is what makes the
patch swap the car's controller for one the program feeds, and the game is
the driver here.

The change of the setup between two laps goes into the car through the
game's own setup API. The patch's SDK names the functions: the spinners
that hold the adjustments, the value one of them has, the value one of them
is given, and whether the setup can be edited at all. The names of the
spinners are the section names of the setup INI files, so the change is
asked for in the vocabulary the rule book is written in.

The program asks for the change in the channel the controls travel, the
in-game app makes it with the game and reads the value back, and the answer
comes back the same way. The app's duty to change the setup is separate
from its duty to drive, so a failure in one leaves the other working.

Two things the game's own description says: the spinner takes whole numbers,
so an adjustment whose stored value has a fraction in it cannot be given
that way, and the change is refused in a session that is not in the pits. In
both cases the app says so, and the file the game keeps is the route that
carries the change instead.

The bridge carries the request and the answer now, so the build in the game
has to be the one the tool was written against: 0.5.0. The tool refuses to
start a stint when it is not, and the package is in the project's own
`dist` folder.

The next part of the loop is the change of setup between two laps, which
is built and has not been seen work: the game holds the setup in memory and
rewrites the file it keeps, so the next round is the part that is still a
claim rather than a measurement. The driving test waits for the owner to
say when the game may be taken over the screen.

The app is parsed in the test suite now, with a pure-Python parser of Lua
that is a development dependency and not part of the program. A mistake in
the app's syntax is caught before a stint instead of after one. The parser
says that the app is valid Lua; it does not say that the app does what it is
meant to do, and that is still only shown by driving.

The model the conversation needs is still out of reach from here: the
provider on the machine answers 403, the second is rate limited, the local
one is not running and the fourth has a placeholder for a key. The
conversation layer is built and tested; what it has not done is talk to a
model that answered.

---

## 2026-10-28 -- the damper bands, read from the car's own file

Work is on the branch `local-agent`.

### Landed

- **The band boundary is read from the car.** `ac/cars.py` gained `DamperZone`,
  `damper_zones_from_sections` and `CarSpec.zone_for`, and `read_car` now reads
  `suspensions.ini`. The boundary is whatever key the car writes that names a
  threshold velocity, the direction is the word inside that key and the axle is
  the section name, so no key names are written down in the code as requirement
  R11 asks. The `bmw_z4_gt3` declares 0.060 m/s for bump and 0.120 m/s for
  rebound on both axles. A car that declares no boundary for a direction keeps
  one band for that direction, and the histogram names the directions it did not
  divide.
- **A boundary of zero is kept.** The `tatuusfa1` writes 0.0 for the front bump,
  which says the branch begins at zero. Refusing that value made a car that can
  be driven unreadable, so the value is read as the car wrote it and is not used
  to choose the smoothing window.
- **The histogram.** `telemetry/dampers.py` measures the rate the travel moves at
  over a window of five samples, lengthened until the boundary is ten times finer
  than one step of the channel, and refuses a boundary the log cannot resolve. It
  counts the samples where the corner was on the road, using the 150 newton line
  the features layer already has, because a kerb hit is the fast-bump event that
  the balance layer's corner filter would throw away. It refuses a corner group
  that holds one series repeated four times, and it claims nothing about a channel
  that reads zero on every sample.
- **The direction was settled against the data.** Travel rises as the ride height
  on the same axle falls, on both axles, so a rising rate is the suspension
  compressing. Recorded in ADR-0013.
- **The shares reach the verification.** `LapBalance` gained eight band shares and
  `BalanceReport` gained `notes`, and `measure` takes the car's declaration. A band
  the car declares but a lap never visits reads as zero, which is a measurement and
  not an absence; a direction the car does not divide is left unset.
- **The vocabulary gained `damper`, with no detector**, recorded in ADR-0014, and
  the rule book gained its first damper rule with a signature the histogram can
  check: the front's fast-bump share rises, and the bottoming events rise.
- **The histogram is printed** by `diagnose`, with the window, the rate it
  resolves, the peak, the counts of the samples left out and the reason for each
  note.
- **Tests.** `tests/test_dampers.py`, sixteen of them, and one in `test_cars.py`
  that reads the boundaries from the installed car. The suite is 269 tests, 268
  passing and one skipped, and ruff is clean. The tests refuse a missing channel, a
  channel that is the default corner repeated, a flat channel, a rate below the
  channel's own step, a key that is not a velocity and a negative boundary.

### What it means

On the session on disk (404 samples at 40.4 Hz) the window the channel's own step
forces is five samples, which resolves a rate to 0.0008 m/s. The front spent about
half its measured samples in the slow bump band and a fifth in the slow rebound,
and never reached the boundary this car declares for bump, so its fast-bump share
reads 0.0. About three quarters of the samples sit below the channel's own floor
and are counted as samples the log cannot show rather than put in a band, and the
output gives the counts so the reader can see how much of the lap the measure rests
on.

That 0.0 is the point of the measure: it is the falsifier the damper rule carries,
and it is the answer that stops a change to the fast branch on a car whose rate
never gets there.

### Next

- The P0 exit gate is met by this: the response features now cover the damper
  histograms, and the round-trip of a setup file is byte-stable. `PLAN.md` still
  says the thermal state is not built while the tread spread and the middle excess
  are, and still says rule predictions are prose, which the loop table contradicts.
  Those passages need correcting.
- The atlas derives no per-car priors, and phase P5 has no `optimization` package.
- The change of setup between two laps has still not been seen to work, and the
  driving test waits for the owner to say when the game may be taken over the
  screen.

### Blocked

- The installed bridge is 0.4.0 and the tool was written against 0.5.0, so a stint
  is refused until the package in `dist` is put into Content Manager by the owner.
- The patch's per-car physics switch is off, so `damper_force`, `bumpstop` and
  `spring_force` read zero on every sample. The histogram says so instead of
  claiming the stops were never used.
- The Lua app sits in `apps\lua-off`.
- The model is still unreachable from this machine.

## 2026-10-28 -- each round in a session of its own, and every model in turn

### The round measures its own laps

The bridge writes one log per session, and the game's lap counter counts the
laps of the session it is in. A session that was already running when the
program began therefore holds two kinds of lap in one log, and a round that
read the counter as it stood would count the laps of the round before: the
change would be measured against the car as it was before the change.

Every round now runs in a session of its own. The program asks for the
restart at the start of the round, the log of the round before is named, and
the log of the round is the one that is not that one. A round that waits
for a log of its own says so when the session does not start again, instead
of counting laps that belong to the round before. Recorded in ADR-0016.

### The conversation asks every model in turn

The machine's provider configuration may name several providers, and the
program took the first one with a key of the right length and stopped
there. A machine whose second provider answers was held up by its first.

Every provider with a usable key is now a candidate, and the candidates are
asked in turn until one answers. The first answer is the one used, and the
model that gave it is reported. When none of them answers, every reason is
kept, so that the driver is told what each provider said. Recorded in
ADR-0017.

The machine's own configuration now holds one provider, whose key is a
placeholder, so the conversation still cannot happen here. The program says
so plainly, and the conversation layer is built and tested.

### What the change was worth

The atlas had the fields for the lap time and the pace, and the standalone
check filled them, but the loop's own verification did not: the rounds the
program drove itself were recorded without the number that says what they
were worth. Every round now records its lap time and its pace, and they are
printed with the verdict.

The lap time is the objective of the search, and the measures are not. A
change can move the measures the way the rule said and still make the car
slower, and a search that leaves the driver with the last change it tried
has found the last thing it did rather than the fastest one. The atlas now
names the fastest run of the car at the track, and the loop ends by writing
that setup to a new file in the user's own setups folder and, with
`--apply`, by leaving the game with it. Recorded in ADR-0018.

The pace travels with the lap time, because the pace is what says whether
the difference can be believed: a car that went faster because it was
driven better is not a confirmed hypothesis.

The driver and the model are told the lap time of every change the car has
already had here, so the conversation can say what worked and not only what
was tried.

### What the game is waiting for

The game waits at its main menu for somebody to press Drive, so a session
that does not start is usually a game that is waiting for that. The tool
now reads the session the game is set up to run out of the game's own file
and says what it is: "press Drive to start the Hotlap at magione with the
bmw_z4_gt3".

The two things the owner has to put in place are named the same way, with
the folder to copy and the place to copy it to: the app that hands the car
to the autopilot, and the bridge build that carries the change of the setup
between two rounds.

### Both are in place now

The app that hands the car to the autopilot is in the game's own folder of
Lua apps, and the bridge in the game is the 0.5.0 build. The tool says so:
the app in the game is 2.0, the current one, and the bridge in the game is
0.5.0, the current one. The bridge's self-test drives the copy that is
installed in the game and it writes its rows, so the build in the game is
known to work rather than taken on trust.

The app's switch to the autopilot is made on the same condition as the
version that drove the car on 27 October: the car the program names is
switched over unless the game is already driving it. The extra condition
that was tried on top of that, asking whether the car is the player's, was
dropped: it was not measured, and a condition that was not measured is a
condition that can keep the car standing still.

What is left is the driving test itself, and the tool now refuses to start
it for nothing: the app is installed and current, the bridge works, and the
session file says what the game is waiting for.

### What the lap time can carry

The six sessions on disk for the Z4 GT3 at Magione say how much the lap time
can be trusted. The changes the atlas records moved the understeer ratio at
every step: 1.210, 1.175, 1.137, 1.130. The lap time over the same steps
moved +0.641, -0.666, -0.010 and -0.081 seconds. The two agree, and they do
not agree equally well: the ratio separates the setups at every step, and
the lap time only when the change was worth about half a second. The mean
lap time separates nothing at all, because the spread of the laps in a
stint is ten to seventeen seconds and the ruined laps are in it.

So the search ranks by the car's behaviour and the lap time is the report.
Every round now records the best lap, the median lap, the number of laps
and the pace, and the atlas measures how much the best lap of a round moves
on its own on this car here, so that the report can say how many times
that the difference is. Recorded in ADR-0019.

### The numbers in the answer

The model is told that a number which is not among the facts is a number it
made up. Telling it is worth something only when the telling is checked,
so every number the answer carries is now compared with the numbers the
facts carry, and the ones that match nothing are named beside the answer.
A number quoted rounded is the same number, and the values of the
adjustments and the lap times are in the facts' own text, so the driver is
entitled to hear them again.

### The app is run, not only read

The app switched the game's autopilot on once and remembered that it had.
When the session started again between two rounds of the loop, the car came
back under the driver's control and nothing switched it over again: the
second round would have stood still. Reading the app did not show it,
because the reading did not run it.

The app is now run in the test suite, on the same Lua engine the game
embeds, with a stand-in for the game's own API. The tests say when the car
is handed over, when it is left alone, when it is handed over again after
the session starts again, that the switch is made at most once a second,
that a change of the setup is made once and read back, and that a failure
in the setup leaves the car driving. The app in the game is version 2.1.
Recorded in ADR-0020.

The app now says what the game thinks the adjustment is when it refuses
one: the name it has, the value it is at, its range, its step and whether
it is shown in clicks. A refusal the driver can act on names the
adjustment and what the game expects of it, and the app in the game is
version 2.2.

### The times the loop waits for are set from what was measured

A session takes a while to begin. In the session of 27 October the car was
first moving 29 seconds after the session started and the game's counter
first moved at 115 seconds, and in the one before it at 119 seconds. The
program's wait for the first lap was 120 seconds, which is inside the
noise of those two measurements, so it is now 180.

A restart that was not applied is said so in two minutes rather than at the
end of the round: the sessions that followed the restarts on 27 October
were eighteen, twenty-four and forty-nine seconds apart, so two minutes is
enough for a new session to have begun.

The loop drives eight laps a round rather than three. Four are the least the
diagnosis can use before it will say anything, and eight is what the
standing instruction asks for.

And the program says what the game is waiting for before it waits, so that
the one thing a person has to do is stated rather than guessed: press
Drive. The rounds after the first are started by the program itself.

### What stands in the way of the conversation

The machine's provider configuration has one provider and its key is a
placeholder, so nothing can answer. The program now says so in the words
that make it actionable: the file the configuration is in, the address of
each provider it names, and whether that provider has a real key or a
placeholder for one. A key of more than twenty characters under
`options.apiKey` is a credential; a shorter one is a placeholder, and the
program says which it is.

### The loop does not repeat a direction that cost time

The loop's decision path, run against the session of 27 October and the
atlas, was about to prescribe the front anti-roll bar softer again. On 26
October that bar was moved from mark 4 to mark 1: the understeer ratio fell
from 1.210 to 1.175 and the front's share of the roll from 0.581 to 0.548,
so the mechanism held, and the best lap went from 72.015 s to 72.656 s. The
change made the car 0.641 s slower, which is what the rule's own counter
effect says: the car becomes more nervous on turn-in.

So a direction in which a change made the car slower is refused, even when
its mechanism held. The difference is measured against the yardstick the
atlas carries, which is how much the best lap of a round moves on its own
on this car here, and it has to clear twice that, because the difference of
two rounds carries the scatter of both. Below three rounds there is no
yardstick and the tool says so.

And a plan that cannot be made now carries the reasons. The tool says, for
this car at this track:

```
PRESSURE_LR less 0.5: PRESSURE_LR would fall to 15 psi, below the 16 psi
  the car is set up with when cold
SPRING_RATE_LF softer 5: SPRING_RATE_LF has already been at 160 here:
  confirmed on 2026-10-26
WING_2 more 1: WING_2 has already been at 6 here: unclear on 2026-10-27
ARB_FRONT softer 1: ARB_FRONT was moved from 4 to 1 on 2026-10-26 and the
  car was 0.641 s slower; it will not be moved again in that direction
```

Recorded in ADR-0021.

### The P0 gate: a setup is a document, and the ride height is a series

The plan said the setup round trip was checked as equal values and metadata
rather than as byte stability, and that the ride height was recorded as its
minimum rather than as the series. Both are now done.

A setup is a document the tool edits rather than one it rebuilds. The file
is read as bytes, so the line endings it uses are seen as they are, the one
adjustment that changed is changed in the text of the file, and the file is
written back as it was found. The five setup files on this machine -- four
the game and the patch had written, one the game had written in a different
form -- all survive a round trip byte for byte now, and a change to one
adjustment leaves every other line of the file alone.

The ride height is kept as the series the lap carries, and the rake the car
is running is measured from it: how much higher the front sits than the
rear. The feature layer had promised that measure in its own words and had
never computed it. On the Z4 GT3 at Magione the front sits 0.4 mm higher
than the rear on the average lap, and the analysis prints it beside the dive
and the squat.

### The priors: what one step of a change does on this car

The atlas stored every attempt, and the knowledge that comes out of it was
not being taken. The priors are now derived from the atlas and are what a
race engineer keeps: that one click of the front bar on this car moved the
understeer ratio by so much and cost so much lap time, and that the springs
did more for the same symptom.

The effect is given per step, and the step is the car's own: an adjustment
the car stores as a click index is counted in clicks, and one it stores as
a physical value is counted in the steps the car declares. On the Z4 GT3 at
Magione the atlas now says that one click of the front bar moved the
understeer ratio by 0.0115 and cost 0.214 s a lap, that one step of the
front spring moved it by 0.0731 and gained 0.025 s, and that one step of
the rear wing moved it by 0.0023 and gained 0.116 s.

`acautotune atlas --car bmw_z4_gt3 --at magione` prints the history and the
priors, and the prescription quotes the prior for the adjustment it is
about to change: the rule says what should happen, and the prior says what
happened here.

### The time layer starts from the car's own data

Every car declares how much lift and drag each of its wings makes at each
angle of attack, in a table of its own, and how much of that the ride
height takes away. The tool reads those tables and works out the force a
wing makes at a speed: the pressure of the air, times the area of the wing,
times the coefficient the table gives.

On the Z4 GT3 the rear wing makes 0.4015 of lift at the five degrees the
car declares and 0.425 at six, so one more click of it adds 96 N of
downforce at 200 km/h, 54 N at 150 and 149 N at 250. The car's own report
says so.

What is not built is the other half of the time layer: the grip the tyres
give with that load, the speed profile it produces over the racing line and
the lap time that follows. The grip needs the tyre model the car declares,
and the calibration needs the patch's own physics, which is off on this
machine, so the aero channels the game would read downforce from read zero
here.

### A round that measured the wrong car says so

The game records the setup it ran and the log does not, so the loop's own
verification now checks that the car in the round that followed really was
running the change. A round that measured a car the change never reached is
not a measurement of the change, and the tool says so and records the
verdict as unclear rather than as a result.

This matters because the change reaches the car by two routes at once: the
app asks the game to make it in the running session, and the program writes
the file the game keeps. The game may well write that file over the
program's copy when the session restarts, so the two routes cover each
other, and the check is what says which of them the round was measured on.

### The conversation can tune the car, not only explain it

Typing `apply` in the conversation now asks the app in the game to make the
change in the running session, through the game's own setup API, and prints
what the app answered. The change still reaches the car in the game's hands
rather than by a file the driver has to load, and a change that did not take
is said so.

The app acts on a request whose number is one it has not acted on, whatever
that number compares with, because the program numbers its requests as it
likes: the loop numbers them by the round and the conversation by the
moment. The app in the game is version 2.3.

## 2026-10-28 -- the time layer, measured against the lap the car drove

Work is on the branch `local-agent`.

### Landed

- **The time layer.** A new package `optimization/` holds the reference, the
  model and the comparison. The reference is the fastest lap the game counted
  in a log: the path the reference driver took, the speeds it took it at, and
  what the car could do under braking and under power at each speed. Which
  limit governed the car at each point is read from the log: a car that is
  slowing down is braking, a car that is turning hard is held by the tyres,
  anything else is pulling.
- **The path comes from the yaw rate.** The curvature of the path is the yaw
  rate the car turned at over the speed it was going, which is the shape of
  the road the reference driver actually took. It lines up with the corners
  the track itself names: Traliccio, Vecchi Box, Tornantino, Curva Muro,
  Zampini and Prima Esse all land where the game's own section file says.
- **The aero is the car's own data, and the log agrees with it.** At 220 km/h
  the car's tables give 6081 N of downforce over its weight, and the log
  shows 6082 N. The wing angle comes from the setup, in the car's own
  representation: a wing the setup offers an adjustment for takes that
  adjustment's value, and a wing it does not keeps the angle its aero file
  declares.
- **The brakes are limited by the tyres, not by the brakes.** The car
  declares 4000 Nm of brake torque, which is 9 m/s², and the car actually
  does 15 to 18 m/s². A model that took the declared torque at its word
  braked far too early and lost three seconds a lap.
- **The model reproduces the lap it was measured against.** On the Z4 GT3 at
  Magione the model gives 71.524 s against a measured 71.532 s, a difference
  of 8 milliseconds, and the speed profile follows the measured one point by
  point. `acautotune predict --car bmw_z4_gt3 --at magione --file <log> --
  set WING_2=6` prints the measurement, the model, the error, and what the
  change is worth: one click of the rear wing is 0.033 s, three clicks are
  0.087 s, and taking the front splitter off is 0.043 s slower.
- **A change that is not the aerodynamics moves nothing.** The model says so
  rather than inventing a number, because a quasi-static model has nothing to
  say about a spring rate, a damper or a pressure.
- **The car's tyres, engine, gears and brakes are read from its own files.**
  `ac/tyres.py` reads the compound, the radius, the ideal pressure and the
  curve of grip against temperature; `ac/powertrain.py` reads the torque
  curve, the gears and the brake torque; the lookup table the cars write
  moved to `ac/tables.py` so that both readers share it.
- **Tests.** `tests/test_time_layer.py` and `tests/test_vehicle_data.py`:
  fifteen tests, of which the ones that need the game are skipped when it is
  not installed.

### What it means

The plan asked for a quasi-static speed-profile evaluator over the reference
line, calibrated against telemetry. That is what this is, with the reference
line measured rather than assumed, and the calibration done by construction:
the baseline reproduces the measured lap, and the number the tool reports is
the difference the model can see. The decision is ADR-0022.

The measured grip is stronger than the model needs: the car pulled 1.33 g of
lateral acceleration as an average over the corners and 1.85 g at the fast
ones. A model that carried the weight transfer would not have to scale the
corner speeds at all.

### Next

- The ride height is not covered: the aero tables carry how much of the
  downforce the height takes away, but the setup gives the height as a rod
  length, and the conversion between the two has to be derived from the
  car's own files before the time layer can price it.

### Later in the same day: the prescription asks the time layer before it offers

The plan now takes a pricer. A candidate the rule book offers is priced by
the model when the model has something to say about it, and one the model
says costs more than the lap moves on its own here is passed over with the
reason. A change the model says gains is carried with the worth, so the
prescription can say what the change should be worth before the car is
driven.

The pricer is built from the same log the diagnosis was made from, and its
yardstick is the atlas's scatter, so it is as honest as the data behind it.
When there is no measured lap to work from, it is silent rather than made
up.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- the ride height, and the unit it is stored in

Work is on the branch `local-agent`.

### Landed

- **The aero reads the ride height.** `ac/aero.py` reads the height table a
  wing carries against the height of the axle it hangs off, so a wing yields
  more force when the car sits closer to the ground. A wing whose car has no
  height table is unaffected, and a height the car cannot be placed on is
  left out rather than assumed.
- **The height the lap ran at is measured.** The reference now carries the
  ride height the measured lap held on the straight, per axle, taken over
  40 to 60 % of the lap above 120 km/h. A height averaged over the braking
  zones would say the car sits lower than the setup leaves it.
- **The unit is derived, not assumed.** `optimization/vehicle.py` gained
  `rod_scale_m`, which compares the rod length the car declares in metres
  with the value its setup holds, and accepts the answer only when the ratio
  is a whole power of ten and all four corners agree. On the Z4 GT3 it is
  1e-4: 0.006 over 60 at the front, 0.020 over 200 at the rear. Recorded in
  ADR-0023.
- **Two wrong units were caught by measurement.** Taking the stored number
  as metres priced a one-mark change as a ten-metre drop and reported 0.659 s
  a lap; taking it as millimetres would overstate a change tenfold. Both
  were seen before anything was written down, which is why the derivation
  insists on the corners agreeing.
- **The ride height is priced.** One mark of the Z4 GT3's rear ride height
  is 1 mm, and lowering it by one mark gains 0.001 s a lap here while raising
  it by one mark costs 0.001 s. Across the range, fourteen marks down is worth
  0.017 s and ten marks up costs 0.011 s. The two directions are not the same
  price, because the diffuser's own table is not a straight line.
- **Tests.** `tests/test_ride_height.py` and six more in
  `tests/test_time_layer.py`: the axle is read from the key, the unit is
  accepted only when the corners agree, a ratio that is not a power of ten
  is refused, a car that declares no rod length is refused, and a wing at a
  height makes more force than the same wing higher up.

### What it means

P5 now prices every adjustment whose effect the car's own aero tables carry:
the wings and the ride height. Everything else is outside the model and the
model says so. The ride height's unit is the first of the open units in Q5
to be settled from the car's files alone, and it is settled with a
falsifier: the first stint that changes a ride height will show whether the
log's height moves by the amount the scale predicts.

### Next

- The measurement that settles the camber and the fast dampers is the same
  kind: a stint that changes them, read against the log.

### Later in the same day: the loop asks the layer too

A round of the loop is a stint of the car, so it costs a session start and
several laps. The loop now builds the same pricer the prescription uses,
from the log it has just measured, and asks it before it writes the change:
a change the model says costs more than this car's lap time moves on its own
here is passed over with the reason. It also asks the atlas what has already
been tried here, which it was not doing, so a change the car has already had
at this track and a change that made it slower are no longer offered again
by the loop.

### Later again: the model's own prediction is scored

The time layer says what a change is worth before the car is driven, and a
prediction nobody scores is advice that cannot be wrong. The instruction now
carries the prediction, so the session that follows is checked against the
model as well as against the rule.

`optimization/score.py` scores it against the same yardstick the refusals
use: how much this car's lap time moves on its own at this track. A
prediction inside that scatter has held, one further out has failed and says
by how much, and with fewer than three rounds there is no yardstick and the
tool says the prediction cannot be judged. An instruction written before the
field existed carries no prediction and still loads, because that is an
absence and not a fault.

The conversation is given the same number as a fact, so when a provider
answers it can say what a change is worth and not only what it should do.

### And the model chooses within a stage

The tuning order stays a gate: the first stage that has any change to make
is the stage the change comes out of, and no later stage is looked at while
it has one. Within that stage the time layer now chooses, because two
changes that are both mechanically valid are not equally good. A change the
model says costs time does not win its own stage, and a change the model
cannot price keeps its place behind the ones it can, ranked as unknown
rather than as worth nothing.

That is the exit gate of P5 in miniature: between two mechanically valid
alternatives the faster one wins, and the discipline that decides which
alternatives are valid is untouched.

### And the loop knows when to stop

A change worth less than the lap time moves on its own here cannot be told
from the driving by any number of stints. The loop now stops when the best
change left is smaller than that scatter, and says the car is where this
tool can still see it. That is what makes "a few automatic drives" a few
rather than however many were asked for: the search ends when the next stint
would measure the driving and not the car.

The rule only fires on a change the model can price. A candidate the model
has nothing to say about is not a reason to stop, because nothing is known
about it.

## 2026-10-28 -- the pressure law is not in the log, and the sweep that would measure it

Work is on the branch `local-agent`.

### The attempt

The tuning order starts at the pressures, and the time layer is silent there,
so the model says nothing exactly where the search begins. The log carries the
pressure each tyre ran at, the temperature, the load and the lateral
acceleration, so a law of grip against pressure looked like it was on disk.

Two readings were made. The first binned every cornering sample by pressure
after dividing out the car's own temperature curve, and found no shape: 1.10 to
1.20 with no order to it, because it also mixed a fast sweeper with a hairpin.
The second held the named corner fixed, which is the tightest comparison the
log gives, and there six of the ten corners fall with pressure, three rise, and
one falls then rises.

### What was decided

The law is not derived from this data, and the model keeps saying nothing about
the pressures. Three reasons, each sufficient on its own: the pressures span 4.4
psi and a corner's samples span 2 to 3 whole psi, one pressure holds half to
nine tenths of every corner's samples, and the pressure rises with how hard the
lap was pushed, so the comparison is confounded by the driving in the same
direction as the effect. ADR-0024 records it.

What would settle it is a controlled sweep: the same car, track and reference
driver, with only the cold pressures changed between stints. The reference
driver is what makes it controlled, because the line and the inputs are then
the same at every pressure. That is the first thing worth spending on the first
live session, and it is the first stage of the order anyway.

### What else it found

The grip a corner is taken at varies between corners by about 20 % even after
the temperature is divided out, so the car is not at one uniform limit round the
lap. That does not weaken the model's answer, because the model reports a
change and a proportional change in the limit scales every corner alike. It does
say that an absolute grip prediction would need the path, and the model does not
make one.

### The pre-flight checks the owner's own folders too

`readiness` checked the app that hands the car over and the bridge that writes
the laps, and it checked nothing in the owner's folders. Two things there can
lose a stint just as surely: the telemetry folder cannot be written into, or the
car has no setup on disk for the loop to change. Both are now checked, with the
reason naming the folder or the car and the command that confirms the fix --
R14 in the operating contract, and the same standard as the bridge check.

The write check writes a file and removes it rather than asking the operating
system whether it thinks the folder is writable, because the answer that matters
is the one a write gives.

### The grip, measured, and the sweep that uses it

ADR-0024 committed the first live session to a pressure sweep, and a sweep needs
two things the tool did not have: a measure of what the tyres did, and an
instrument that holds everything but one setting still.

`optimization/grip.py` is the measure. It is the sideways force over the load,
taken on the samples where the car was cornering above 0.8 g and 70 km/h,
with the car's own curve of grip against temperature divided out. On the session
of 27 October it reads 1.196, and 1.197 with the temperature divided out: the
session ran from 74 to 100 °C, and the car's curve maps that span to a 3 % change,
so the correction is real and small. `acautotune grip --car <car> --file <log>`
prints it with the pressure and load range it was measured over, because a grip
figure is only comparable with another if those were comparable too.

That reading also corrects ADR-0024, which had blamed the temperature for more
than it accounts for. The temperature is the smallest of the confounds, not the
largest.

`optimization/sweep.py` and `acautotune sweep` are the instrument. One
adjustment, several values, the same car, track and reference driver at every
value, the setting the only thing that changes. Each value gets a setup file of
its own, a request to the app in the running session, a session restart and its
laps. The result says which value was fastest and whether that is a result:
the difference has to clear the scatter of the sweep's own points, and a sweep
whose points scatter by more than the gap says it has found nothing.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- a sweep is kept, and quoted

Work is on the branch `local-agent`.

### Landed

- **The atlas holds sweeps.** A sweep is not a response to a prescription, so
  it is a record of its own: one adjustment, the values driven, the best lap,
  the median, the pace and the grip at each. It is kept in the same file as
  the responses because the memory is per car and per track, and it is kept
  even when it found nothing, because a sweep whose difference was inside its
  own scatter says those values are not worth separating.
- **The file stays readable both ways.** An atlas written before sweeps
  existed has no sweep list and loads as no sweeps, which is the same rule the
  instruction follows for the time layer's prediction: an absence is not a
  fault.
- **`acautotune atlas` shows them**, with every value and what it was worth, so
  a recorded sweep is not invisible.
- **The prescription quotes one.** Where an adjustment has been swept on this
  car at this track, the note is printed before the rule's own expectation,
  because a sweep held everything else still and the rule did not.

### What it means

ADR-0024 committed the first live session to a pressure sweep and said the
measurement belongs in the atlas as a prior. It does now, and the advice can
quote it. Before this, the sweep's finding was printed and lost when the
command ended, which is the class of defect the project's rule about
remembering the response exists to prevent.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- the grip is recorded, so the atlas says why

Work is on the branch `local-agent`.

### Landed

- **Every round and every verification records the grip** beside the measures
  the rule names. The grip is what says *why* a change worked and not only
  whether it did: a spring that moved the understeer ratio has also moved how
  much of the tyre the car is using, and the two together are the difference
  between a car that is better balanced and a car that is simply faster.
- **It is recorded as a measure and nothing else changed.** The atlas's priors
  iterate the measures of every response, so a measure named `grip` becomes a
  prior without `priors` learning anything about it. On a recorded change of
  one step of the front bar it reads "one step of ARB_FRONT moved grip by
  +0.0080 on this car here, and the best lap by -0.115 s".
- **A grip that could not be taken is not recorded as zero.** A car that does
  not declare its mass, or one with no curve to read, records no grip at all,
  because the two are not the same statement.
- **A stored sweep keeps its sample count.** The grip figure in a sweep point
  now carries how many samples it came from, because a grip taken from fifty
  samples is not the same statement as one taken from twenty thousand, and a
  number whose reliability was not recorded cannot be compared with anything
  later. That was a defect in the sweep record written earlier the same day.

### What it means

ADR-0019 says the lap time is the report and the car's behaviour is the
signal. The grip is now one of those signals, recorded on every change, so a
round that cost time can say what it did to the tyre as well as what it did to
the clock. It also gives the sweep and the loop one measure in common, which is
what will let the first live session's pressure law be compared with the rounds
that follow it.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- the values are checked, and every command is run

Work is on the branch `local-agent`.

### The audit

Two defects of the same shape were found today by accident, so the shape was
looked for on purpose: a value that is legitimate, and a default that quietly
replaces it. The search was for `something.get(...) or default` on numbers.

One real case: the step an adjustment is moved in was read with
`get_float("STEP", 1.0) or 1.0`, so a car declaring `STEP = 0` was silently
given a grid of one. The rest of the code already guards against a zero step --
the click count, the snapping and the per-step priors all check for it -- so
those guards could never fire. No car on this install declares a zero step, so
nothing was wrong here; the tool would have been wrong, quietly, on a car that
did. A declared step is now kept as declared, and the change that would need it
is refused.

The refusal also learned to say which fact it is. A car with no grid and a car
at the end of its range are two different answers: "MY_ADJUSTMENT declares no
step (0), so there is no grid to place a change on" rather than "at the end of
its range".

Everything else the search turned up was either a string fallback, where an
empty value and a missing one mean the same thing, or an `or 0` on a number
where zero is the default anyway.

### The commands

`scripts/check_commands.py` runs every command that works without the game, in
its own process, against the real install, and says which crashed. It checks
the distinction that matters rather than a bare exit code: a refusal is a
command that exits non-zero with a message, which is the right answer for data
that is not there, and a fault is a traceback or nothing printed at all.

On this machine all seventeen run or refuse plainly. The one refusal is `laps`,
because the game's own telemetry dump holds no lap the game counted, and its
message now gives the path, says when the dump is written, and points at
`acautotune telemetry` for the other route.

The script also found that the log it was giving the commands was the wrong
one: the newest file in `var/telemetry` is a fragment that holds no counted
lap, and three honest refusals looked like faults. It now takes the newest log
that holds a lap the game counted.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- the search had one round of memory, and now has all of them

Work is on the branch `local-agent`.

### The defect

The loop verified one change: the last one, in a single call after the rounds
had finished. A four-round run therefore left one record in the atlas and
forgot the three before it.

Two consequences, and the second is the serious one. The atlas is the search's
memory, so three quarters of what was tried was lost. And the command that
leaves the driver with the fastest setup chose from that single record, so on a
run whose fastest round was not the last, it offered a slower setup while
calling it the fastest. That is ADR-0018 not holding, and it is the answer the
whole program exists to give.

### The fix

Each round is verified against the round before it, as soon as that round's
laps have been driven. Every change the search made is checked and kept, and
the fastest is chosen from all of them.

The ordering was changed with it: the verification now happens before the round
is planned, so the plan consults an atlas that already holds the round just
measured. The refusals and the yardstick both see it, which they did not
before.

The last prescription is still never verified, and that is correct: it was
never driven. It is left as the standing instruction for the driver.

### The tests

`tests/test_round_recording.py` cuts the recorded log to its first two laps so
that several verifications do not each read forty megabytes. The columns and
the values are the game's own; only the length is reduced. It proves that one
round leaves one record, that three rounds leave three, and that the fastest is
chosen from all of them rather than from the last.

### What this says about the audits

This was found by asking the plan a question: which of its claims has no test
behind it. The stopping rule was one, and moving it into a tested function was
the previous commit. The claim that every round is remembered was the other,
and it was not true. The two were found the same way, and the way is worth
keeping: read the plan, and check the strongest sentence in each row against
the code.

### Blocked

- The stint in the game still waits for the owner.
- The conversation still has no provider on this machine that answers.

## 2026-10-28 -- the conversation ran against a model that answers

Work is on the branch `local-agent`.

### What changed on the machine

The provider configuration now holds two providers with usable keys,
`provider-d96660` at api.kimi.com and `deepseek`. The conversation half of the
goal had never been run; it has now, and the first two minutes of it found two
defects that no test could have.

### The defects

**The intake was given only the message just typed.** So a clarifying question
was useless: the tool asked whether the push started on the brakes, the driver
answered "after", and the reader was handed the word "after" with no question
attached to it and no complaint to attach it to. The whole exchange now travels
with each message, and the first line of it is always kept, because that is the
complaint.

**A complaint that stated the phase and the speed was still treated as
incomplete.** `Intake.complete` meant "the model asked nothing", which is not
the same as "the driver left something out", and a model asked for the one thing
that would change its answer will always find something. The test is now whether
a field the rule book keys on reads "any", which is what the model answers when
the driver did not say. A stated field is answered on; a question about it is
offered as something that would sharpen the answer, not as a condition of giving
one.

### The run

Against deepseek-flash, on the log of 27 October: the complaint was read as
understeer on entry at low speed, the rule book prescribed `understeer-entry` and
the toe change, and the model narrated it from the tool's own numbers -- the
entry push, the 13 of 17 laps that agree, and the grip of 1.1968, which the fact
sheet gained earlier in this session. No number in its answer was one the tool
had not taken.

### What it means

The second half of the goal is now demonstrated rather than built. What the P2
gate still asks for is that the first prescribed change matches an experienced
mechanic's answer, and that needs a mechanic, not a model.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- two phase gates were measured, not assumed

Work is on the branch `local-agent`.

### What a model on the machine made possible

With a provider answering, three things became checkable that were not: whether
the agent hears the driver, whether the rule book covers what the agent can tell
it, and whether a car that lacks the adjustments is declined cleanly. Each is a
script rather than a test, because two of them need a model that answers and one
needs the install, and none of them belongs in a suite that must run offline.

### The agent hears the driver

`scripts/check_intake.py` puts eleven realistic complaints and two vague ones
through the live model. Thirteen of thirteen read as they should: every
unambiguous complaint came back as the symptom and phase it names, and both
vague ones came back as a question rather than as a confident guess.

The one phrase that could go two ways -- "nervous and darty on the straights" --
is accepted as either alignment or ride in the file. Forcing one reading would
encode the script's preference as the truth, and the model's answer was as
defensible as the one it was checked against.

### The rule book covers the space, and declines cleanly

`scripts/check_complaints.py` asks every symptom the book holds at every phase
and every speed regime, against two cars.

On the Z4 GT3, with 50 adjustments: 54 of 81 complaints return a change the car
can make, and 27 decline at the rule book. On the BMW M3 E30, with 16: 8 return a
change, and 46 match a rule the car cannot take, each with a plain reason such as
"bmw_m3_e30 does not have DAMP_FAST_BUMP_LF".

The number that matters is the one neither car produced: a candidate that
vanished without a reason. That is what "decline cleanly" means, and the first
version of the script measured the wrong thing -- it counted a car that cannot
take a rule's candidate as a fault, which is the very decline the gate asks for.

### What it means for P1 and P2

P1's exit gate asks for a valid, applicable, ordered plan on a car that has the
adjustments and a clean decline on one that does not. Both halves are now
demonstrated over 81 complaints on two cars. What the gate still asks for is a
mechanic's judgement of the plans, and no script supplies that.

P2's gate asks that the first prescribed change matches an experienced
mechanic's answer, that the assistant refuses to attribute below four laps, and
that it never proposes an adjustment the car lacks. The second and third are
tested; the first needs a mechanic.

### A guard that was considered and not built

The tool checks that a number in the model's answer is one the tool took, but it
does not check that the change the answer describes is the change the tool
decided. Three runs of the conversation all narrated the prescribed toe change,
so the failure was not observed. A guard that matches prose to adjustment names
would fire mostly on legitimate context -- a model may mention the rear wing
while discussing the toe -- and a flag that cries wolf is worse than none. The
structural protection is that the change is given to the model as a fact and it
is told not to choose numbers.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- the first round was measured and thrown away

Work is on the branch `local-agent`.

### How it was found

`laps` had refused every time it was run in this session, and I had been
repeating that as a real absence without checking it. So I read the dump: it
holds a 10.2 second session and no lap in it, so the refusal is honest.

Checking it led somewhere else. The loop's first round changes nothing and
measures the car as it is -- and that measurement was being thrown away,
because it is not a response to a prescription and only responses were
recorded. Three consequences, in order of how much they cost:

- the search could say which of its own rounds was fastest and not whether it
  had improved on where it began;
- a run of one round measured the car and kept nothing at all, and the report
  at the end then said no round had been timed, which was false;
- the lap time's own scatter, which needs three rounds, stayed empty for the
  first sessions, so every refusal that uses it had no yardstick.

### What landed

A baseline is a record of its own in the atlas, beside the responses and the
sweeps: the best lap, the median, the pace, the number of laps, the grip and
the setup the car came in with. It counts as a round for the scatter, because a
car measured and left alone is the clearest example of the driving moving the
number, and it counts as a run when the fastest setup is chosen.

The report at the end of a run compares against it. A search that never beat the
car it started from says so and writes nothing: a file of the same values would
be a second copy of the setup already in the car, and handing over a slower one
while calling it the fastest is the failure the whole reporting step exists to
prevent.

### The defect inside the fix

The first version of the report printed the comparison and then fell through to
the fastest response anyway, so a run whose baseline won would have written a
slower setup while the headline said the baseline was fastest. That is the same
failure it was written to prevent, one branch further on, and it was caught by
writing the sentence "if the fastest run is the baseline, there is nothing to
write" as a branch rather than as prose.

### What it means

ADR-0018 says the driver is left with the fastest setup that was measured. It
was true only among the rounds that followed a change. It is now true among all
the measurements of the car, up to and including the one it arrived with.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- the loop got a seam, and four readings became tests

Work is on the branch `local-agent`.

### Why

Four defects were found in `cmd_tune` by reading it in four passes: the search
kept one round of memory, the loop never wrote the standing instruction, a round
that could not tell whether the change reached the car said nothing, the normal
ending skipped the report, and a round with no lap crashed inside a `min()`. Each
was found by reading, because the function reaches straight for the game and
cannot be run on a machine that is not driving.

A fifth reading would have found a fifth. That is a reason to change the shape of
the function rather than to read it again.

### What landed

`reference/rig.py` holds the four calls that touch Assetto Corsa -- wait for a
session, restart it, drive the laps, ask the app for a change -- and the loop
takes them from there. What that means precisely: the game is stood in for, and
nothing else is. A test supplies a rig whose calls hand back a recorded session,
and the telemetry reading, the measurement, the diagnosis, the rule book, the
time layer, the atlas and the report are the real code, on real laps.

`tests/test_loop.py` now runs the loop six ways with the game stood in for: the
baseline is recorded once and only on the first round, a round with no lap is
refused with a message instead of a `ValueError`, every ending reaches the
report, the change is asked for in the running session, a run without `--apply`
tells the driver to load the file, and the session is let go whichever way the
loop ends.

The first of those found something immediately that no reading had: with a log
of two laps the evidence gate refuses to diagnose the car at all, so the loop had
nothing to plan and ended after one drive. The test's input has to be a session
the loop would act on, which means at least four counted laps and a pace that
varies. That is the gate working, and it is worth knowing when writing a test
that stands a session in for a drive.

### The cost that made it affordable

A round was reading the same log four or five times -- `read_log` is 2.8 seconds
on a 44 megabyte session and `measure` 4.4 -- so most of a round's wall clock was
spent parsing the same file again. The session is now read once per round and the
parsed log is passed to the measurement, the grip and the time layer. That is
about ten seconds saved on every round of a real run, and it is what made these
tests affordable at all.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- a change that cost time is taken back out

Work is on the branch `local-agent`.

### The defect

The atlas refuses a direction that lost time, so the search stops repeating it.
It does not take the change out of the car. The loss stayed fitted, and the next
round then diagnosed a car worse than the one before it and built its change on
top of the loss -- a search walking away from the optimum it was asked to find,
while every record in the atlas said the rounds were being compared fairly.

### What landed

`_verify_round` now returns what it measured, and the loop asks it whether the
loss is bigger than the driving could have made it. When it is,
`_take_the_change_back` puts the adjustment back where it was, by both of the
routes that carry a change: a setup file of its own named for the revert, and,
with `--apply`, the file the game keeps and a request to the app in the running
session. A revert that reached only one of the two would leave the car and the
file disagreeing, which is the confusion the two routes exist to prevent.

The limit is the one the refusal already uses, and it is now one constant rather
than a factor written down twice: twice the scatter of a single round, because
the difference of two rounds carries the scatter of both. Reverting on a weaker
number than the refusal would undo changes the atlas still considers worth
offering.

Three things come back with the change. The other corner of the same axle, when
the rule moved both, because that pair is one prescription and undoing half of
it leaves the car asymmetric. The instruction that asked for the change, which
is retracted and named, because a contract left standing goes on asking for a
change the car no longer has. And the two numbers that decided it, printed
beside the change so the driver is told why their setup file moved.

A loss inside the limit is the driving, and a change is not undone on the
strength of the driving. The two questions stay separate: whether the mechanism
held, and whether the car got faster. A falsified change that gained time is
not reverted, and a change that was confirmed and cost four tenths where the
scatter is seven hundredths is. The revert is asked of the app as request zero,
because it is not a prescription and must not be mistaken for one. `ADR-0025`
records the decision.

### The tests

Nine in `tests/test_revert.py` on the number alone: a loss too big for the
driving, a loss inside the scatter, a loss that clears one scatter and not two,
a gain, a car that stood still, no scatter to compare with, one of the two
sessions untimed, a falsified change that still reports its cost, and the limit
itself -- that the revert and the refusal read the same factor and that a loss
exactly at the limit is not called one.

Three more in `tests/test_loop.py` run the loop with the check supplied and
prove the wiring: the revert file is written, the same adjustment comes back
out, the app is asked for the old value as request zero, every value of the file
the game keeps is put back as it was, and the instruction is retracted. The
third proves the other branch, that a difference the driving could have made
writes nothing and asks nothing.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- my own tests wrote into the driver's setup

Work is on the branch `local-agent`. This entry is a defect I caused and what it
cost, written down because the next person to add a test that runs a command has
to know it can happen.

### What happened

Seven tests for the tuning loop were added and run. The loop writes the game's
own `last.ini` when `--apply` is set, and the tests ran it with `apply: True`
against the real paths. Between 20:44 and 20:48 the user's setup for the BMW Z4
GT3 at `generic` was overwritten four times with setups the tests made up, and
four `autotune-*.ini` files were left in their `magione` folder. The standing
instruction in `var/instruction.json`, which is written by the same rounds, was
overwritten as well.

The tests passed. Nothing in them said they were writing the driver's files.

### What it cost

Five parameters of a saved setup were changed: `DAMP_BUMP_LF`, `DAMP_BUMP_RF`,
`TOE_OUT_LF`, `TOE_OUT_RF` and `WING_2`. The car would have been driven on a
setup nobody chose. The instruction file held a prescription for a log called
`cut.csv`, which does not exist.

No copy of the original file predated the writes, so it was reconstructed from
evidence captured earlier in the same session rather than from memory:

  * `DAMP_BUMP_LF = 9`, from a dump of this file printed at the start;
  * `TOE_OUT_LF = 5` and `TOE_OUT_RF = 5`, from the prescription printed
    "TOE_OUT_LF: mark 5 -> 4  TOE_OUT_RF: mark 5 -> 4";
  * `WING_2 = 5`, from "WING_2: 5 -> 6" and the atlas's recorded `before` of 5.0;
  * `DAMP_BUMP_RF = 9` is **inferred** from the other corner of the same axle
    and is not evidenced.

The five were put back with the tool's own document machinery, so the rest of
the file kept its values, order and line endings. `acautotune diagnose` now
prescribes `TOE_OUT_LF: mark 5 -> 4` again, which is exactly what it prescribed
before the damage -- the check that the repair is right. The four
`autotune-*.ini` files the tests created were moved to the trash.

The instruction was rewritten by running `diagnose` on the real session, so it
now names a change that belongs to a session that exists.

### What now stops it

`tests/test_loop.py` has an autouse fixture that points the command at a scratch
documents folder holding a copy of the setup, and at a scratch instruction file.
The loop's writes land there. The seven tests still pass, and the real files are
no longer touched -- the instruction's modification time is unchanged across a
full run, which is how the fix was checked.

### The second defect this exposed

`scripts/check_commands.py` had been calling `diagnose` "refused" while it was
in fact crashing on an `AttributeError`: the command line catches an exception,
prints `SomeError: message` and exits 1, and the checker could not tell that
from a refusal it had chosen. It now reads for that shape and calls it a fault.
That is how the `AttributeError` in `diagnose` was found at all -- it had been
sitting behind a green check.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-28 -- a whole run of rounds, and where the search stops

Work is on the branch `local-agent`.

### A run whose rounds differ

Every loop test so far drove the same session every round, so every round's lap
time was the same and the yardstick the atlas computes from them was zero. The
decisions that depend on the rounds being different were untested: which setup
the driver is left with, and what the search does when the car gets slower.

`tests/test_a_run_of_rounds.py` runs the loop over four sessions cut from the
recording of 27 October. The rows and the columns are the game's own; only
which laps are in each file differs, so each round is a session the car really
drove. The fastest is the second round and the slowest is the last, so a loop
that handed over the last round's setup would hand over the slowest one while
calling it the fastest.

What the run showed, in its own words:

  * round 1: the car as it started, 72.029 s, and the rule `understeer-entry`
    gives `SPRING_RATE_LF 170 -> 160`;
  * round 2: `SPRING_RATE_LF` verified -- the ratio and the roll share moved
    less than the car scatters on its own, so the verdict is `unclear` -- and the
    best lap fell to 71.532 s. The next rule gives `TOE_OUT_LF 5 -> 4`;
  * round 3: `TOE_OUT_LF` verified, the best lap rose to 72.323 s, and the
    next change is `WING_2 5 -> 6`, which the time layer says is worth 0.032 s
    a lap;
  * and then the search stopped: "the best change left is worth 0.032 s a lap,
    and the lap time moves 0.436 s on its own here, so a stint would measure the
    driving rather than the car";
  * the report named 71.532 s, the second round, and wrote that round's setup
    for the driver.

The order held across the rounds: springs, then alignment, then the aero. The
tuning order is a gate and it held as one.

### Where the search stops, and why it is a decision

The atlas holds four stints of this car at this track, with best laps of
72.656 s, 71.990 s, 71.980 s and 71.899 s. How much the lap time moves on its
own here is 0.067 s.

The time layer prices the aero on the same car and track: one click of the rear
wing is worth 0.033 s, the front splitter 0.043 s, one mark of the rear ride
height 0.001 s.

So one click of a wing is worth half of what the lap time moves on its own.
The loop changes one thing at a time, and one click is the smallest change it
can make, so the search stops there. `ADR-0027` records the decision to keep
asking the lap-time question, with the reason: the driver is left with a setup,
and the only way to know a setup is faster is the clock. The signature can say
the mechanism held; it cannot say the car got quicker.

The instrument for a value the clock cannot separate is the sweep, which holds
the car, the track and the reference driver still and judges the difference
against the spread of its own points.

The yardstick in the run above is 0.436 s, larger than the 0.067 s of the
recorded stints, because the run's rounds were slices of one session and a slice
that holds a bad lap has a bad best lap. The order of magnitude is the same.

### The session can only be started from the game's own menu

The owner asked the program to press Drive itself. Three routes were read
rather than guessed at, and `ADR-0026` records them.

The game process offers nothing: `acs.exe` loads Python apps and nothing that
starts a session, and the patch's shared memory carries the car's state and the
simulation controls but no session start.

The dedicated server cannot carry this project. `server/acServer.exe` has no
`python33`, no `apps/python`, no `apps/lua` and no reference to the patch,
where `acs.exe` has the first two. It cannot run the bridge that writes the
telemetry and cannot run the app that hands the car to the autopilot. Its
content tree holds the Z4 GT3 and Magione and `server/cfg/server_cfg.ini` is
already configured for them, so the route looked open until the binaries were
read.

Content Manager starts sessions -- it wrote `cfg/race.ini` at 20:30:15 and the
session began at 20:30:24 -- but it does it from its own interface, and a WPF
window has to be clicked rather than asked.

What that leaves is one press of Drive per run, and one press is enough: every
round after the first is restarted by the program through the patch's own
`restart_session`, and the car's autopilot drives the laps. The one press starts
the car; it does not drive it.

### The conversation's own route to the car

The conversation's job is to talk about the car. The word `apply` is where it
stops talking and changes the car, and that route had no test: the writer
that both routes share was tested, but the route that writes the file and asks
the app was not.

`tests/test_the_conversation_tunes_the_car.py` covers it. What is written is
the change the *tool* decided on, and the other corner of the axle comes with
it. The file the game keeps is not overwritten -- the driver is shown a file to
load, which is what `R8` allows. The standing instruction is written with it
through the same writer the loop uses, so a session driven afterwards is
checked against this change. The app in the running session is asked when a
session is running and not asked when there is none, because there is no
session for the change to be made in. And a plan with no change in it writes
nothing at all, no file and no instruction.

The game is stood in for by the two calls that touch it -- whether a session is
published, and the app's answer. What is real is the decision, the file, the
instruction and the car's own setup file as it is read.

### The defect it found

The conversation names the track with `--at` and has no `--track`, and
`_apply_the_change` read `args.at or args.track`. So `acautotune chat` without
`--at` fell over with an `AttributeError` the moment the driver said `apply`:
the conversation's route to the car was broken unless a track was named, and it
was named only when the driver thought to name it.

The track is taken from `--at` and from nowhere else now, and a conversation
with no track named writes the file in the car's own folder and says so in the
instruction.

Two smaller things came out of the same place. The file the conversation writes
now goes in the track's own folder, where the loop puts its files too, so the
driver finds both routes' files in one place rather than in two. And
`_apply_the_change` took the car's specification and never used it -- the change
was already resolved against the car's own declaration when the plan was made --
so the argument is gone.

## 2026-10-28 -- the program presses Drive itself

Work is on the branch `local-agent`.

### What was asked

The owner asked for the one thing `ADR-0026` said could not be had: the program
presses Drive rather than waiting for a person to. *"If the program cannot
start drive from software pipes, simulate mouse behavior and click the button
on the screen directly."*

### The three routes that were read before the screen was

The game's own app interface. The binary offers an app a `setTitle`, an
`addButton` and an `addOnClickedListener`, and the install ships a Lua app and
a Python app -- but those are apps the program itself writes. The main menu is
not one of them: the install's `apps` folder holds `Chat`, `gMeter` and
`actelemetry`, and nothing that is the menu.

The UI Automation API. A WPF window answers the operating system with its own
element tree, and the launcher is a WPF program whose own resources name a
`BtnMainMenu` button. The API is on this machine -- the type library generates
and both classes are registered in the registry -- but the automation object
did not answer for any of the interfaces the type library knows, and the
game's menu is drawn in three dimensions, which has no controls for the API to
find. That route can serve a window that is a window; it cannot serve a menu
that is a picture.

The screen. A menu that is a picture can be looked for in a picture, so that
is the route that was built.

### What was built

`reference/screen.py` reads the screen, finds the Drive button in it and
clicks it. The button is found by its own picture: a patch of the screen
around the button is captured, and the program looks for that patch in the
screen every time, at eleven sizes, and clicks where it agrees most. The
window the patch is looked for in is found by the name the game gives itself,
so the click cannot land on another program's window.

The patch is captured once, by a person, with the mouse over the button:
`acautotune drive-button --capture` waits for a press of Enter, reads where
the mouse is, cuts a patch around it and keeps it in the project's own `var/`
folder. Every run after that is automatic.

The press happens only when the session has not started on its own. The wait is
given six seconds first, so a session that is already running is left alone,
and only then is the screen looked at. A game that is not showing its menu is
not a fault: the program says what it saw and keeps waiting.

The loop, `drive` and `sweep` all wait for the session through this one path.

### The defect the real screen found

The matching was checked against this machine's actual screen, and it was wrong
there: the score came out at 29848, where a correlation is at most one. The
picture's own squares were summed in single precision, so the energy of a dark
part of the screen came out *negative* -- the difference of four very large
numbers loses its last digits -- and the score there was a division by nothing.
The sum is in double precision now, a place with no brightness of its own is
marked as no match rather than left to become a large number, and a test says
the score is never more than one.

The pictures the tests use are made by the test, so they could not have found
that. The check against the real screen did.

### What still needs a person

The capture of the button's picture, once. Until it is taken, the program says
so plainly and names the command that takes it.

The capture is the owner's to do, and it is one command and one press of Enter:
open the game at its menu, put the mouse over the middle of the Drive button,
and run `acautotune drive-button --capture`. The command cuts the picture
around the mouse, keeps it, and then checks it against the screen as it is at
that moment, so it reports how well the picture agrees rather than only that
it was taken. A picture that does not agree -- which is what a menu with
something moving behind the button gives -- is said so, because a picture that
will not match later is worth knowing about before a stint is spent on it.

The pre-flight check now carries it, like the bridge and the app. A stint that
the program cannot start by itself is a stint that would be lost waiting for
somebody who may not be there, so the run is refused with the reason, and the
reason names the command and what it needs:

    the picture of the game's Drive button has not been taken, so the program
    cannot press it and start a session by itself; put the mouse over the
    button at the game's menu and run `acautotune drive-button --capture`,
    which is one press of Enter and is done once

With the picture there, the check says the other thing: the program presses the
game's Drive button by itself, so a stint needs nobody at the keyboard.

### Two defects in the path the program will take, found before the stint

Both would have shown up in the first live stint and not in any test, because
both are about what the game is doing while it is not yet driving.

**Starting the game waited for a session.** A session is published while it is
running, and a session only starts when Drive is pressed, so `start_game` was
waiting for the very thing it was meant to cause -- for a hundred and twenty
seconds, and then a failure. The game is up when its *window* is up, and that
is what is waited for now.

**Deciding that the game was already running looked only at a published
session.** A game sitting at its menu is a game that is running -- it is not
publishing a session, because a session has not started -- and the game keeps
one instance at a time, so the program would have started a second one, which
the game closes at once. The window counts as the game being up, and `--launch`
now says so instead of starting a second copy.

`tests/test_game_start.py` covers both, with the game's window and the
published file stood in for.

### The loop can start the game as well

`drive` could start the game and `tune` could not, so the search -- the part
that is the point of the program -- could only be run against a game somebody
had opened by hand. `tune` has `--launch` now, and the whole run is the
program's: it starts the game, presses Drive, drives the rounds, changes the
car between them and leaves the driver with the fastest setup.

And a game that is not running is said so, rather than waited for in silence
until the timeout: "the game is not running, so there is no Drive button to
press -- start the game and run this again, or pass --launch and the program
starts it and presses Drive itself".

## 2026-10-29 -- the conversation checks its own change

Work is on the branch `local-agent`.

### What it is

The conversation could prescribe a change and write it, and it could not say
what came of it. A driver who says "apply", drives, and comes back was owed
the answer, and the tool was not giving it.

Now it does. When the conversation is given a session that followed the
change, the tool checks the change against the session it was made from and
says what came of it:

    the change that was prescribed: TOE_OUT_LF 5 -> 4, by the rule
    understeer-entry.
    the entry_understeer_ratio went 1.5194 -> 1.2890 (falls, as predicted).
    the rule was confirmed: every measure the rule names moved the way it said
    it would.

The same numbers are given to the model, so an answer about whether it worked
is the tool's measurement and not an opinion. The verdict is kept in the
atlas, so the next prescription is judged against what this one was actually
worth.

### The two guards

A session that never had the change in it says nothing about the change, and
saying it does is the confusion the check exists to prevent. The game records
the setup the session ran, and when it does not have the change in it, the
conversation says so and does not record a verdict.

A session that is the one the change was made from has nothing after it, and
the check says nothing at all.

### The defect it found

Running the check on a real session found that `cmd_chat` read a plan that had
no change in it. The rule book can decline to make anything -- the car may be
where it can go -- and on such a session the command fell over before the
conversation started. A plan that made nothing is no longer read.

## 2026-10-29 -- the sweep keeps the pressures it measured

Work is on the branch `local-agent`.

### Why

`ADR-0024` committed the first live session to a pressure sweep, because the
law of grip against pressure cannot be read off the logs on disk: the pressure
rises with how hard the lap was pushed, so the comparison is confounded by the
driving in the same direction as the effect. A controlled sweep is the
instrument, and a sweep that measured the pressures but did not keep them would
have to be driven again to answer the question a second time.

### What landed

A sweep point now carries the dynamic pressure of all four tyres at every
sample it read, and the atlas keeps them.

Per corner, because that is what the law asks about: the front tyres and the
rear tyres carry different loads through the same corner, so one average over
the axle would be a number that fits no corner. The sample count goes with
them, because a figure taken from a few dozen samples is not the same
statement as one taken from twenty thousand.

`optimization/grip.py` grew `pressures_of`, which reads the four channels the
bridge writes and leaves out any sample where a corner's pressure is missing,
so a log that carries none of them gives nothing rather than an error.

### What it does not do

It does not fit a law through the points. A law fitted through three noisy
points is a drawing, not a measurement, and the sweep says so.

### The sweep can start the game as well

The sweep is the first thing ADR-0024 wants driven, so it is as automatic as
the search: `sweep --launch` starts the game, presses Drive, and drives every
value in a session of its own. The two commands share one function for it, and
that function is tested: a game that is already up is left alone, a game that
will not start is refused with the reason, and a command that was not asked to
start the game does not.

### What the pressure sweep will be sweeping

The path was checked on this machine without driving it. The car declares the
pressures as physical values from 15 to 48 psi with a step of 1, the other
corner of the axle comes with the change, and a swept setup moves exactly the
two pressures and leaves the other fifty-eight values alone.

The driver's saved setup has 16 psi cold on all four corners, and the tyres of
the recording of 27 October ran at 23.9 to 25.3 psi once they were hot. The
`dynamic_pressure` channel is the tyre's inflation pressure and not the
pressure of the contact patch: it hardly moves while the load on the tyre swings
from nothing to twenty kilonewtons. So the cold setting and the pressure the
law is about are not the same number, and the sweep keeps both at every point.

The game no longer holds the record of which setup the session of 27 October
ran -- the file was written on the 28th, and the tool says so rather than
guessing.

### The rule about cold pressure was in one place and now is in one place

The compound in the car's own tyres file declares the cold pressure the car is
set up with and the pressure it wants once the tyre is hot. For the Z4 GT3 that
is 16 psi cold and 26 psi hot, and the driver's saved setup runs at 16 cold --
which is the car's own recommendation, and the reason the tyres of the 27
October recording ran at 23.9 to 25.3 psi once hot.

So a pressure sweep belongs around the cold number and not around the hot one,
which is not where the word "pressure" sends you. The sweep says so now, and it
says it before the pre-flight check, so that somebody told the stint cannot
happen yet still learns what the sweep would be:

    the car asks for 16 psi cold and 26 psi hot on the front (Slick Soft); a
    cold setting of 16 psi is what it runs at now, and the sweep changes the
    cold one

The rule that a cold setting below the car's own is off its recommendation was
in the prescription only, so the sweep could write one: the sweep's own writer
checked the declared range, which is 15 to 48, and 15 is inside it. The rule
belongs to the car, so it lives with the car now, and both the prescription and
the writer obey it. No route writes a cold pressure the car did not ask for.

### A log now says whose car it was

A telemetry log said nothing about whose car it was, so a log of one car could
be read against another car's own files -- its mass, its tyres, its setup, its
damper bands -- and every number taken from it would then be wrong without
anything saying so.

It is not a theoretical worry: the sessions of 28 October on this machine were
a different car at a different track from the session of 27 October, and the
grip command would have reported a figure for one car measured on the other.

The bridge now asks the game -- which knows both -- and writes the car's name
and the track's name into the log's own sidecar. The tool reads them: a log
that names another car is refused rather than measured, a log that names the
car is accepted, and a log from an older bridge, which says nothing, is called
silent rather than wrong. The loop refuses to compare two sessions of two
different cars.

The bridge is at 0.6.0 for this, so the build in the game has to be installed
again before the next stint. The pre-flight check says so and names the way
out: drag the zip in the project's own dist folder onto Content Manager. The
zip is built: `dist/ac-telemetry-0.6.0.zip`.

The name the game reports is compared against every name the car answers to,
because the game may call a car by the name it shows -- "BMW Z4 GT3" -- or by
the folder it lives in -- "bmw_z4_gt3". Both are this car. The names are
compared whole, so the road car and the racing car, whose names begin the same
way, are not confused: the install has both.

Every command that reads a log against a car asks which car the log was written
in: `grip`, `diagnose`, `predict`, `chat`, and the loop's check of one session
against another. A test reads the source of each of them, so a command added
later without the check is caught rather than forgotten. On a log from an older
bridge, each says the log cannot be checked instead of saying nothing.

### The time layer's prediction is scored in the loop, and kept

The model's prediction was scored only by `verify`, the command a person runs
by hand. During a real search -- the rounds the loop drives itself -- nobody
ran it, so the model's advice was never held to anything.

The loop scores it now, every round, as part of verifying the change, and the
score is kept with the response beside the rule's own verdict. `verify` keeps
it too. The record carries what was predicted and what became of it, so a
model that drifts can be seen drifting across the rounds instead of only at the
moment somebody thought to ask.

An atlas written before the field existed still loads: a response with no
prediction reads as no prediction, which is an absence and not a fault.

### Three records of another car were in the driver's atlas

Before the car check existed, three of my own runs read the 28 October log --
a Cadillac at Miami -- against the Z4's own files and wrote what they measured
into `var/atlas/bmw_z4_gt3__magione.json`. What they recorded was the distance
between two tracks: a change of `TOE_OUT_LF` from 5 to 4 shown as taking the
best lap from 71.532 s to 127.895 s, three times over.

That is the corrupting thing this whole section is about, and it was in the
record the tool reads its scatter, its fastest run, its priors and its refusals
out of. The three are removed; the file before the repair is kept beside it as
`bmw_z4_gt3__magione.json.before-repair`, and the four records of 26 and 27
October -- made from sessions of this car -- are untouched.

### What stops it being written again

The check refuses to *measure* a log of another car, and it says when a log
cannot be checked. Neither of those stops a record being written from a log
that says nothing, which is how the three got in.

A measurement of a log that does not say whose car it was is now reported to the
person who asked and not written into the atlas: the atlas is the record of one
car at one track, and a record whose car cannot be established is a guess
underneath every number read out of it.

The loop still records its own rounds. A round the loop drove is this car by
how it was made -- it restarted the session and drove the laps in it -- and the
line is drawn there deliberately: the manual commands are where a person hands
over a log of any car.

### The prescription says how the model has done

Every prescription that quotes a price from the time layer now says how that
model's predictions have held on this car here, so a price from a model that
has been wrong every time is not read as though it were a price from one that
has held.

### A sweep's finding is acted on and not only quoted

A sweep held the car, the track and the reference driver still, so it is the
strongest thing the tool knows about an adjustment. It was quoted in the
prescription and then the tool made a one-step guess from the rule anyway,
which meant the first live experiment -- the pressure sweep ADR-0024 commits to
-- would have produced knowledge the tool did not use.

Where a sweep found a value clear of its own scatter, that value is now what
the tool proposes for that adjustment: `resolve` takes the measured value when
one exists, and the prescription says the change is to the measured value and
not one step from where the car is. Where the difference was inside the
sweep's own scatter, the sweep found nothing and the rule stands.

The other corner of the axle goes to the same value, because the sweep drove
both corners at that value and taking one from the sweep and the other from the
rule would leave the car asymmetric.

The judgement "is this sweep's difference a result" is one function in
`optimization/sweep.py`, used by a fresh sweep and by a recorded one, so the two
cannot disagree about it.

### "More" and "less" moved the wrong way on a car whose range sits below zero

The direction of a change was decided by comparing the two ends of the car's
declared range and calling the larger magnitude the bigger end:

    low_is_bigger = abs(parameter.minimum) > abs(parameter.maximum)

That is not what a range says. The stored value counts up with the quantity on
every car -- a physical parameter stores the quantity, and a click index is
read as `MIN + index * STEP` with a positive step -- so "more" is up and "less"
is down, and there is nothing to work out.

On the Z4 GT3 the front toe runs from -50 to 100, so the high end has the
larger magnitude and the tool happened to move the right way. On the M3 E30 it
runs from -70 to 20, so the *low* end has the larger magnitude: a rule that
asked for less toe-out moved the stored value from 5 to 6, which is from -20 to
-10 -- more toe-out -- and the change was printed as "less". Nothing in the
output said it had gone the other way.

It was found by asking the same rule for the same change on two cars and
comparing what came out, which is what `scripts/check_complaints.py` does. The
rule is now one line, and a test asks both cars for "less" and checks that the
quantity in the car's own units went down.

### And the words for a toe change were a spring's words

The same reading of the range had a second consequence in the sentence the
driver reads. Every change to a click-index adjustment was described as
"softer" or "stiffer", which is a statement about compliance:

    TOE_OUT_LF: mark 5 -> 4 (-1 mark, softer; physical 0 -> -10)

A toe angle does not make a car softer. The tool was describing one adjustment
in the vocabulary that belongs to another, and the driver reading it was told
about the wrong property of the car.

A spring, a bar and a damper go softer and stiffer. Everything else goes down
and up, which is true of every adjustment and cannot say something about the
car that is not so:

    TOE_OUT_LF: mark 5 -> 4 (-1 mark, down; physical 0 -> -10)

## 2026-10-29 -- the conversation was measured again, and the checks were wrong

Work is on the branch `local-agent`.

### What was measured

Both conversation checks were run against the models on this machine, because
`assistant/facts.py` had changed since they were last measured.

- `scripts/check_intake.py`: 12 of 13 complaints read as they should on one run
  and 11 of 13 on the next. The model on this machine answers differently twice
  for the same input, which is what a language model does and why the checks
  report a count rather than a pass.
- `scripts/check_answers.py`: with `kimi-for-coding` answering, **3 of 6
  answers carried numbers the tool never took**. With `deepseek-flash` earlier
  the same check found none. The guard catches them, and the tool prints the
  numbers the model should have used beside its answer.

### The two defects in the checks

`check_answers.py` decided whether an answer narrated the change by looking for
the parameter's own name, so it reported "none" for answers that described the
change perfectly well in a driver's words -- "stiffen the left-rear spring from
75 to 80" against `SPRING_RATE_LR`. An answer can also narrate the change by
its two values, which is what the tool printed, so either counts now and
neither is a fault. Without that fix the check reported three of six as
unnarrated when they had narrated it.

`check_intake.py` expected `oversteer` for "it snaps on me when i lift off in
fast corners", and the rule book holds `over_rotation` as a class of its own
with a rule under that name. The model was right and the expectation was too
narrow.

### What the tool's own numbers mean

`invented_numbers` was checked directly, with no model involved: the tool's own
prescribed value is never reported as invented, and a number the facts do not
carry is. The three reports were real inventions and not a fault in the guard.

Which model answers is a real choice and not one to make on six complaints: the
machine prefers `provider-d96660` (`kimi-for-coding`), and `deepseek` is asked
after it.

### Blocked

- The stint in the game still waits for the owner.

## 2026-10-29 — An Enter starts the session, and a number is not a name

### The session is started with a key

The owner ran `acautotune drive-button --capture`, put the mouse over the
game's Drive button, and pressed Enter. Two things came out of that press.

The capture never completed. And the game started the drive.

The second is the one that matters: the game's main menu starts a session when
it is handed an Enter, because that is what its Drive button is the default of.
So the button never had to be found, and the picture-taking, the matching at
eleven sizes, the match and uniqueness limits and the mouse click are gone from
`src/acautotune/reference/screen.py`. What is left is the window lookup by the
name the game gives itself, a restore for a minimised window, the window given
the foreground, and one Enter sent as a key down and a key up in one block.

The window is checked to be the one in front before the key is sent. An Enter
sent while another window has the focus goes to that window, which is the same
failure as a click aimed at a place that was not recognised. The size of the
structure handed to `SendInput` is checked by the operating system and refused
silently when it is wrong, so it is 40 bytes, a test says so, and a call the
system did not take in full raises.

`acautotune drive-button` now presses the Enter and says so. The pre-flight
check no longer asks for a picture, and no longer refuses a stint without one.
`ADR-0032` records the decision and supersedes `ADR-0028`.

### The first real log from the bridge

The session the press started wrote `var/telemetry/ac-20261029-132630.csv`:
21425 rows, 447 seconds, 48 Hz, 143 channels, the car's floor at 55 mm. Its
sidecar names the car:

```
car_name=bmw_z4_gt3
track_name=-1
```

The car answered with its own name and the track answered with the number `-1`,
at the same moment from the same code, so the answer is not a missing function:
`getTrackName`, `getTrackConfiguration` and `getTrackLength` are all in the
game's own list of Python functions. It is an error code where a name would be.

Two faults came out of that. The sidecar claimed the session was driven on a
track called `-1`, and `acautotune diagnose` compares the track a log says
against the track it is diagnosing for, so every log from that build would have
carried a false warning.

The bridge at 0.7.0 takes a name only when the game answers with one, keeps the
first name it is given, and writes that. The tool applies the same rule when it
reads a sidecar, so the logs already on disk from 0.6.0 are read as silent about
their track rather than as driven on `-1`. `ADR-0033` records it.

`dist/ac-telemetry-0.7.0.zip` is built. The build in the game has to be
installed for a new log to say what track it was on.

### What the owner must do, in order

1. Drag `dist/ac-telemetry-0.7.0.zip` onto Content Manager. `acautotune
   telemetry` prints the version of the bridge it finds in the game, and says
   `0.7.0` once it took.
2. Say when the game may be driven, and the loop can run.

### Changed by this work

- `src/acautotune/reference/screen.py`: the picture matching and the click are
  gone; the window lookup, the foreground call and the Enter press are what is
  left.
- `src/acautotune/reference/readiness.py`: the button picture is no longer a
  reason a stint cannot start, and the note says a session is started with an
  Enter.
- `src/acautotune/cli.py`: `drive-button` presses the Enter, has no `--capture`,
  and the wait says what it did.
- `src/acautotune/telemetry/car_of_log.py`: a value that is a number is not a
  name, so it is read as silence.
- `bridge/actelemetry/actelemetry.py`: a name is written only when the game
  answers with one; version 0.7.0.
- `AGENTS.md`: the line that said images are not opened on your own initiative
  is replaced by one that says the screen is looked at when looking would
  answer the question.
- `tests/test_screen.py` is rewritten around the press; `tests/test_readiness.py`
  and `tests/test_the_car_a_log_was_written_in.py` follow the change.

### Most of that session was one frame written over and over

Asking what else the log could say turned up something larger than the name it
got wrong. From 42 seconds to 355 seconds every channel is identical to the
sample before it -- speed 106.6 km/h, spline position 0.023, gear 3, sixteen
samples twenty seconds apart. The game was paused and went on answering with
the frame it last had, and the bridge asked forty-eight times a second and
wrote the answer every time.

Counted over the file: **16621 of 21425 rows are the row before them, 77.6 per
cent, in one run of 16551 rows** -- 313 seconds of a session that lasted 447.

Three numbers were wrong because of it. The damper histogram reports shares
over samples that are a stationary car counted four times, and says so in the
same breath: `17672 samples the channel cannot resolve`. The lap the game
counted is 99.019 s and the trace's own span between two wraps of the spline is
419.5 s, because the pause sits inside it. And the log's 447 seconds reads as
seven and a half minutes of driving.

The bridge at 0.8.0 counts a frame that is identical to the frame before it and
does not write it; the next frame with new state keeps its own time, so the gap
stays visible, and the count goes into the sidecar as `repeated_rows`. Nothing
is remembered across logs, so a session always writes its first frame.

The tool applies the same comparison when it reads a log, because logs from
0.7.0 and earlier are already on disk, and `analyse` and `diagnose` say the
share in plain words when it is above ten per cent. On the real log both now
print:

    78 per cent of this log is the same frame handed over again (16621 of 21425
    rows): the game was paused, and the shares taken over the samples count that
    time as if it were measured. The lap times are the game's own and are not
    affected

The sample rate now comes from the sidecar. A log that has gaps in it cannot be
measured for a rate by dividing its row count by its duration: that log now
reads 50 Hz from `sample_hz`, where counting the rows would have said 48.
`ADR-0034`.

`dist/ac-telemetry-0.8.0.zip` carries this and the name fix, so it is the one
to install.

### What the owner must do, in order

1. Drag `dist/ac-telemetry-0.8.0.zip` onto Content Manager. `acautotune
   telemetry` prints the version of the bridge it finds in the game, and says
   `0.8.0` once it took.
2. Say when the game may be driven, and the loop can run.

### Changed by this work

- `bridge/actelemetry/actelemetry.py`: a frame identical to the one before it
  is counted and not written, the count is in the sidecar, and a new log
  remembers nothing; version 0.8.0.
- `src/acautotune/telemetry/ingest.py`: `repeated_rows` and `share_repeated`,
  and the sample rate taken from the sidecar rather than from the row count.
- `src/acautotune/cli.py`: `analyse` and `diagnose` say how much of a log is
  the same frame handed over again.
- `tests/test_a_paused_game_does_not_fill_the_log.py` is new, and
  `tests/test_bridge_patch.py` gains the two tests over the bridge's own
  decision.

### The launcher was taken for the game

The owner ran the whole search with `--launch` and it did not start the game:

```
the game is already up; the program presses Drive in it
no session yet, so the program is starting one from the game's menu
  the game's window could not be brought to the front, ...
```

then the program sat there. Three faults, in a line.

The window was found by a word in its title, and the words tried were
`assettocorsa` and `content manager`. Content Manager's title matched, so the
program believed the game was up, `--launch` started nothing, the key was aimed
at the launcher, and the check that the window came to the front was a check
about a window that was never meant to be there.

The wait then said what it saw and carried on, which reads well and is wrong:
after a press that did not happen there is nothing to wait for, so it waited
five minutes and looked stuck. It was reported as stuck, which is what it was.

And a game started with `--launch` takes tens of seconds to open its menu, so a
single Enter sent six seconds in is a press the menu never sees.

A window is now identified by the program that owns it -- `acs.exe` -- and the
title is not consulted. Verified on this machine, with Content Manager open and
the game closed: the game's window is `None`, and the window list reads
`content_manager.exe  Content Manager`. The name of the program lives in
`reference/screen.py` and `reference/game.py` takes it from there, so the
program that is started and the window that is looked for cannot drift apart.

The key is sent, the session is given forty-five seconds, and the key is sent
again if nothing came, up to three times, never while the patch is publishing a
car. A run that cannot start a session stops with a sentence: the game is not
running and `--launch` will start it, or the game is up and is not showing the
menu that key starts a session from. `ADR-0035`.

### Changed by this work

- `src/acautotune/reference/screen.py`: the window is found by the program
  behind it, `GAME_EXECUTABLE` names that program, and the title lookup and
  `WINDOW_NAMES` are gone.
- `src/acautotune/reference/game.py`: the program's name is imported from
  `screen` rather than written down twice.
- `src/acautotune/cli.py`: the press is repeated up to three times with a
  forty-five second wait each, a session that is already on its way is never
  pressed at, and a run that cannot start a session raises the error its callers
  already report instead of waiting out the timeout.
- `tests/test_screen.py` is rewritten around the owning program, and
  `tests/test_starting_a_session.py` is new: the retry, the stop, and the two
  reasons. `tests/test_starting_the_game.py` gains the fault end to end -- the
  launcher open and the game started anyway.

### Enter does not start a drive, it clicks the selected button

The owner corrected the measurement that `ADR-0032` was built on. Pressing
Enter at the menu did start a drive -- because the pointer was over the Drive
button at the time. Enter clicks whichever button is selected, and the menu has
several buttons down its left side with Drive at the top, each of them
highlighting when the pointer is over it. So one Enter was one chance in six,
with no way to know which one it had been.

The sequence the owner uses instead, and which the program now uses, has a
fixed starting state:

1. the pointer goes to the window's top-left corner, where no button is, so the
   selection starts from the same place every time;
2. the down arrow is pressed once, which selects the first button, and the first
   button is Drive;
3. Enter is pressed once, which clicks it.

A pause of a fifth of a second sits between the steps, because the game reads
its input once a frame and two keys delivered in one instant can be read as one
press. The pointer is left in the corner rather than put back: that is the state
the sequence starts from, and putting it somewhere else would re-introduce the
thing that was wrong. `ADR-0036`.

### Changed by this work

- `src/acautotune/reference/screen.py`: `_press_enter` becomes `_press_key`, and
  `_put_the_mouse_in_the_corner` puts the pointer where no button is. The order
  is corner, down arrow, Enter, with `VK_DOWN` and `BETWEEN_KEYS_S` beside
  them. The module's own description says why a single Enter was wrong.
- `src/acautotune/cli.py` and `src/acautotune/reference/readiness.py`: every
  sentence about starting a session says what actually happens -- the pointer,
  the arrow and Enter -- instead of "handing the menu an Enter".
- `tests/test_screen.py` asserts the order of the three steps and that the
  pointer lands in the window's corner; `tests/test_starting_a_session.py` and
  `tests/test_readiness.py` follow the wording.

### The restart was a request that nobody took back

The next run started the game and the window reloaded over and over with no
progress, exactly as the owner put it: as if somebody kept clicking "restart
session". That is what it was.

The loop restarts the session at the start of every round, and it did it with
`SessionControl.restart()`, which wrote one byte into the patch's session
control and left it there. The patch reads that control as part of its own
update, every frame, so a request left in place is a request acted on every
frame: the session starts again and again for as long as the program runs.

The project already knew. `reference/session.py` says it in the docstring of the
function that asks the patch for a car -- "left in place, the session starts
again and again" -- and that function does take its request back. The restart
the loop uses did not, and nothing caught it because that path had never been
run against a real game.

`SessionControl.restart()` now writes the request, waits 150 milliseconds, and
writes it back, with the write-back in a `finally`: 150 ms is nine frames of a
game at sixty a second and three of one at twenty, so a slowly loading game
still reads it, and it never survives into a later second. `release()` writes
the flags as they are when nothing is asked for, and the rig calls it when it
takes the game, so a game still restarting from a killed run is cleared before
the new run waits for a session that could never settle.

The pause, the time scale and the collision switch are states and are meant to
stay; the restart is the only one of them that is a request. `ADR-0037`.

### Changed by this work

- `src/acautotune/reference/csp.py`: `restart()` takes the request back in a
  `finally`, `release()` clears everything without asking for anything, and
  `RESTART_DWELL_S` is documented in frames.
- `src/acautotune/reference/rig.py`: the rig clears the controls before it
  hands the game to the loop.
- `tests/test_the_restart_is_taken_back.py` is new: the request goes in and
  comes out, it comes out when the wait is interrupted, the dwell is inside the
  frame bound, the bytes are where the patch reads them, and a run clears the
  controls before asking anything.

### The program asked for one window to be in front, and gave up when it was not

The restart fix worked: the endless reloading stopped. The next run started the
game, the window showed a few frames and settled, and then the program did
nothing at all -- no pointer to the corner, no arrow, no Enter. Nothing said the
menu had failed; it stopped in the step before the first of those, which is
bringing the game to the front.

Three faults met in that step.

It demanded one **handle** be the window in front: the handle the window list
happened to yield first for `acs.exe`. The game shows more than one window while
it starts, Windows chooses which to put in front, and when the choice was not
the handle the program had picked the check failed with the game plainly in
front. The message named nothing the owner could act on.

It picked the first window rather than the interface: list order is not size
order, and the interface is in the largest.

And it gave up after a single refusal, although the system refuses the
foreground until it has seen input, which is a known and small thing to fix.

Now the **program** is what has to be in front: after the request, the game is
front when the window in front belongs to `acs.exe`, whichever of its windows
that is. Every window of the game is collected, the largest is the one raised
and the one whose corner the pointer goes to, and the corner is taken from the
window that ended up in front so the pointer and the keys belong to the same
window. If raising is refused, a lone Alt press lifts the refusal and the list
is tried once more. If the game is still not in front, the run stops before any
menu key is sent -- the only key that may have gone is that Alt. `ADR-0038`.

### Changed by this work

- `src/acautotune/reference/screen.py`: `windows_of` collects every window of
  the game, `the_largest` picks the interface, `_bring_the_game_to_the_front`
  answers the window that ended up in front and re-tries behind a lone Alt, and
  `_press_enter` is gone in favour of `_press_key`, which both keys and that Alt
  use.
- `tests/test_screen.py` distinguishes the game's window from another program's
  by handle, so the foreground check is tested for what it is; two tests are new
  -- a splash window is not mistaken for the interface, and a game in front
  through the wrong one of its windows is raised rather than abandoned.

### The car stood in the pits and never drove

The first live run of the whole loop found two faults that no reading of the
code would have found.

The session was running and the car was not driving. The game's own panel said
`PRACTICE`, the clock ran on for twelve minutes, the patch published the car's
state, and the car sat in its pit box with the engine turning and the brakes on
at 1 km/h. The panel in the top left of the screen is the patch's own, with
*Restart Session*, *Skip Session* and *Exit* on it, and the game's own API
says what the middle one does:

    ---Tries to start the race (pretty much, just to press Start button in pits menu).
    function ac.tryToStart(instant) end

A session that has loaded leaves the car in the pits and waits for the Start
button of the pits menu. Nothing outside the game can see that button, and a
program outside the game cannot press it. The app that runs inside the game
can, and it now does: when the car has stood still in the pits for three
seconds, the app calls `ac.tryToStart(true)`, once per session.

The second fault was the tool's own. The second round said:

    the session did not start again: the game kept the session it was in, so the
    laps of this round are not there to be counted

The restart had worked -- the game's lap counter went from seven back to zero
and the car went round the lap again -- but the bridge had opened its log when
the car first appeared and never opened another, so the laps of the new session
were appended to the file of the old one. The bridge now watches the game's own
lap counter, and a counter that goes back down closes the file and opens a new
one. The bridge is 0.9.0 and the app is 2.4.

And the first round does not ask for a restart at all: the session it measures
is the one the program has just started, and asking for a restart there is
refused, because the session has not begun -- the car is still in its pit box.

### What the live run measured

    round 1 of 2
      driven 8 laps, best 71.686 s
      measured ac-20261029-155522.csv
      rule understeer-entry: TOE_OUT_LF 4 -> 3
      written .../setups/bmw_z4_gt3/magione/autotune-bmw_z4_gt3-1-toe_out_lf.ini
      the app says: ok
    round 2 of 2
      driven 8 laps, best 71.612 s
      measured ac-20261029-160507.csv
    the change TOE_OUT_LF 4 -> 3
      grip 1.215 -> 1.217 (+0.002)
      entry_understeer_ratio: 1.5096 -> 1.4957 (falls)
    unclear: nothing moved further than the car scatters on its own
      best lap 71.686 s -> 71.612 s (-0.074 s)
      the best laps of the rounds measured here move by 0.225 s on their own
    recorded in .../var/atlas/bmw_z4_gt3__magione.json
    rule understeer-entry: DAMP_BUMP_LF 9 -> 8
    the fastest setup: 71.612 s on 2026-10-29, after TOE_OUT_LF 4 -> 3
    written .../setups/bmw_z4_gt3/magione/autotune-bmw_z4_gt3-best.ini
    the game is left with that setup

The whole loop, with nobody at the keyboard: the game was started, the session
was started, the car was let out of the pits, eight laps were driven and
measured, a change was diagnosed and written and made in the running session,
the session was restarted and drove eight laps of its own, the two were
compared, and the fastest setup was left in the game.

The verdict on the change was **unclear**, and that is the honest one: the best
lap moved by 0.074 s and the best laps of the two rounds moved by 0.225 s on
their own, so the difference is a third of what the car does by itself. The
tool says so rather than claiming a gain it cannot support.

### Changed by this work


- `lua/ACAutoTune/ACAutoTune.lua`: the app presses the game's own Start button
  when the car has stood still in the pits; version 2.4.
- `bridge/actelemetry/actelemetry.py`: a session that starts again gets a log
  of its own, and a log's name is unique; version 0.9.0.
- `src/acautotune/cli.py`: the first round does not restart the session, and
  the wait for a session asks for the car's state rather than for the patch's
  file, which exists at the menu as well as in a session.
- `src/acautotune/reference/screen.py`: a window is the game's if the program
  behind it is the game's or the title says so, and every step of the menu
  sequence is reported.
- `src/acautotune/cli.py`: a new command, `acautotune windows`, says what is
  open on the screen and which window is in front.
- `tests/test_the_bridge_notices_a_new_session.py` is new, and
  `tests/test_lua_app.py` gains the tests over the Start button.

### The live loop, end to end

The whole thing ran with nobody at the keyboard: the game was started by the
program, the session was started by the program, the car was let out of the
pits by the app inside the game, eight laps were driven and measured, a change
was diagnosed and written and made in the running session, the session was
restarted and drove eight laps of its own, the two rounds were compared, and
the fastest setup was left in the game.

The change it made was `TOE_OUT_LF 4 -> 3`, and the round that followed it was
0.074 s a lap faster -- which the tool called **unclear**, because the best
laps of the two rounds moved by 0.225 s on their own. The tool does not claim a
gain the car cannot support, and that is the whole point of the comparison
against the car's own scatter.

### The yardstick was made of the wrong rounds

That "unclear" was the tool being unable to see a gain it could have seen.

The yardstick was the spread of the best laps of every round ever measured on
this car at this track: two rounds the tool drove on 29 October, and four
rounds the owner drove on 26 and 27 October. A person's laps and the game's
autopilot's laps are not the same measurement, and a yardstick made of both
measures the two drivers rather than the car. The autopilot's own rounds
scatter by 0.01 s; the yardstick said 0.225 s.

And the measure could not see a change that small. The verdict is made on the
car's behaviour, because the rule book says what a change does to the
behaviour. Over the rounds of this run the understeer ratio at the entry of
the corners scatters by about 0.03 from lap to lap, and a click of toe moves
it by about 0.014. With eight laps a round that difference cannot clear twice
the scatter, and the tool was right to say it could not tell.

The lap time was the measure that could see it, and it was not being used as
one. So the two rounds' own laps are now compared with each other: the
difference of their means, against the standard error of that difference,
which has to clear twice it.

Two laps are left out of that comparison. The lap out of the pits -- the game
counts it from the moment the car leaves the pits, so it is a run down the
lane and a lap, and measured 80.074 s against a lap time of 71.7 s -- and the
lap the game did not count. The game's own counter says which lap the first
one is: it is the one it numbered one.

And the pace is evidence about the car only when the tool drove the stint,
because the autopilot drives the same line every lap and a person learning the
track does not.

The same two rounds, read the new way:

    the laps compared : 7 then 7
    the means          : 71.7289 s -> 71.6794 s
    the difference     : -0.0494 s
    the yardstick      : 0.0473 s
    the car was 0.049 s a lap quicker, and the driving alone moves it by
    0.047 s, so the gain is a result

The margin is thin and the tool says so: 0.049 s against a yardstick of
0.047 s. A change this small needs more laps to be certain of.

The limit each round reports is kept in the atlas, and the refusal to offer a
direction again is measured against those limits, so the decision to take a
change back out of the car and the decision to stop offering that direction
are answered by the same numbers. `ADR-0040`.

### Changed by this work

- `src/acautotune/diagnosis/pace.py` is new: the comparison of two rounds'
  own laps, with the lap out of the pits left out.
- `src/acautotune/cli.py`: the round comparison reports the pace, a change the
  pace can see is kept and said to be a gain, and a change the pace can see to
  be a loss is taken back out.
- `src/acautotune/diagnosis/atlas.py`: each response keeps the yardstick its
  round reported, and the atlas offers those as its yardstick.
- `src/acautotune/diagnosis/playbook.py`: the refusal to offer a direction
  again is measured against the same yardstick.
- `tests/test_the_pace_of_two_rounds.py` is new, and it is written on the lap
  times this machine actually measured.

### The car was never handed back

The owner asked, at 18:14, whether a test drive on its 96th lap was normal. It
was not. The program had finished at 16:15 and the car was still lapping,
past a hundred and six laps.

The app hands the car to the game's own autopilot at the start of a session.
Only the game can take it back, and nothing in the program ever asked. A
practice session runs until the game is closed, so the car kept going.

The program now says whether it is driving: `var/telemetry/drive.txt` holds
`active=1` before a stint asks the game for anything and `active=0` in the
loop's `finally`, so a run that fails or is interrupted hands the car back
too. The bridge passes the value through the patch's storage on the channel
the setup changes already use, and the app calls
`physics.setCarAutopilot(false)` once when it is told the program has stopped.
The app is 2.5 and the bridge is 0.10.0, and both are installed in the game.

Measuring the 106-lap session found a second fault of the same shape: the pace
comparison counted every lap the game counted, and the autopilot took the car
into the pits every seventh lap, where it stood still for seven and a half
seconds. That is where a reported 1.34 s "loss" came from -- the car standing
in its pit box. Two kinds of lap are now left out, and they are not the same
kind:

    the lap out of the pits   81.414 s, 0.88 s below racing speed
                              -- the pit lane here is fast, so the lap number
                                 is the only thing that says what it is
    a lap the car stopped on  82.147 s, 7.5 s below racing speed, minimum 0.5
    the lap after that        73.950 s, no stop in it at all, but it starts
                              from a standstill

Read honestly, the same 106 laps say: 7 laps of the first round at 71.729 s
against 82 laps of the second at 71.702 s, a gain of 0.027 s against a
yardstick of 0.021 s. `ADR-0041`.

### Changed by this work

- `lua/ACAutoTune/ACAutoTune.lua`: the app parks the car when the program says
  it has stopped, and hands it over again when the program drives again;
  version 2.5.
- `bridge/actelemetry/actelemetry.py`: the value is passed to the app through
  the patch's storage; version 0.10.0.
- `src/acautotune/reference/channel.py`: `write_drive` and `read_drive`.
- `src/acautotune/cli.py`: the loop says it is driving before it asks for
  anything, and hands the car back in its `finally`.
- `src/acautotune/telemetry/features.py`: each lap records the seconds it
  spent below racing speed, which is what tells a pit lap from a slow one.
- `src/acautotune/diagnosis/pace.py`: a lap is compared only when the car was
  lapping -- not the lap numbered one, not a lap the car stopped on, and not
  the lap after one.

### The hand-back, verified

A four-lap stint was driven with the new app and bridge in the game. The
program printed `the car is handed back to the game, so it stops lapping`, the
app wrote `ACAutoTune: the program is not driving, so the car is handed back`
into the game's own log, and the car's published speed went to 0.0 km/h and
stayed there -- measured twice, six seconds apart. Before the fix the same
situation ran to a hundred and six laps.

Then a two-round stint, started against the game that was already up and the
car already parked, drove both rounds and parked the car again. The game's log
holds the whole cycle:

    ACAutoTune: the program is not driving, so the car is handed back
    ACAutoTune: the program is driving again
    ACAutoTune: the program is not driving, so the car is handed back

So the car is picked up again for a second round, and the park costs nothing:
the second round's session is started by the program as usual, and the app
presses the pits Start button again because its own state was reset.

The two-round stint also showed the pace comparison doing its job honestly.
The change `DAMP_BUMP_LF 9 -> 8` was `confirmed` on the car's behaviour --
the entry understeer ratio fell from 1.4884 to 1.4636 -- and the pace said
`0.009 s a lap quicker, and the driving alone moved it by 0.088 s, so the pace
says nothing`. Four laps is enough to see a mechanism move and not enough to
time it, and the tool says which of the two it has.

### What a round of a given size can see

The comparison calls a difference a result when it clears twice the standard
error of the difference of the two means, so the smallest change a round can
see follows from the laps it drove and from how much the car's own laps
scatter. Measured over the 82 clean laps of the 106-lap session: a lap's
standard deviation is **0.0447 s** and the spread is 0.197 s.

    laps a round   smallest change it can see
         4              0.063 s
         8              0.045 s
        12              0.037 s
        16              0.032 s
        24              0.026 s
        40              0.020 s

So eight laps a round resolves about 0.045 s, and the changes this car has
been given are worth 0.027 to 0.077 s. The search is working at its own
resolution limit, which is the honest reason it converges slowly: eight laps
can see one click of toe and cannot separate two clicks of it.

Before the pit laps were left out, the same eight-lap rounds reported a
yardstick of 0.111 s -- a round that could see a tenth of a second. The
distance between 0.111 and 0.045 is the car standing in its pit box, counted
as a lap of the car on the track.

### The search stopped on its first good change

A three-round search was driven from a closed game. Round one drove eight laps,
recorded a baseline of 71.666 s, and then said:

    nothing more to change on this car:
      TOE_OUT_LF: TOE_OUT_LF was moved from 4 to 3 on 2026-10-29 and unclear;
      it will not be moved again in that direction
      DAMP_BUMP_LF: DAMP_BUMP_LF has already been at 8 here: confirmed on 2026-10-29
      ARB_FRONT: ARB_FRONT was moved from 4 to 1 on 2026-10-26 and the car was
      0.641 s slower; it will not be moved again in that direction

Two of those are right. The first is wrong: `TOE_OUT_LF` 4 -> 3 was refused
because the behaviour came out unclear, and the pace of the same two rounds
says the car was **0.049 s a lap quicker** against a yardstick of 0.047 s.

That is the expected outcome, not bad luck. The behaviour scatters by about
0.03 lap to lap and a click of toe moves it by about 0.014, so a change that
works comes out unclear as a matter of course. A refusal that reads only the
behaviour stops the search on its first good change.

So the refusal now asks the pace first: quicker by more than the driving could
have made it means the direction is not refused; slower by more than that means
it is, and the reason quotes the pace; a falsified prediction is refused
whatever the pace said; and an unclear behaviour is refused only when there is
no pace to ask. `ADR-0043`.

And the pace is now written into the atlas. `pace_limit_s` and
`pace_difference_s` were being held on the record and never written into the
file, so a search that stopped and started again read an atlas with nothing in
those fields.

### Changed by this work

- `src/acautotune/diagnosis/playbook.py`: the refusal reads the pace before the
  behaviour verdict.
- `src/acautotune/diagnosis/atlas.py`: the pace difference is kept with the
  response, and both pace fields are written into the file.
- `src/acautotune/cli.py`: the round records what the pace said.
- `tests/test_a_gain_the_behaviour_cannot_see.py` is new, written on the
  numbers this machine measured.

### The search advances now, and it took a third fault to make it hold

With the pace in the record, a two-round search was driven. Round one recorded
a baseline of 71.655 s and the search **advanced**:

    rule understeer-entry: TOE_OUT_LF 3 -> 2
    the app says: ok

Round two measured it: the car was 0.004 s a lap slower, and the driving alone
moves it by 0.044 s, so the pace said nothing. That is the honest answer, and
it is a different one from an hour ago.

But the search then stopped again with the same sentence it gave before:

    nothing more to change on this car:
      TOE_OUT_LF: TOE_OUT_LF was moved from 4 to 3 on 2026-10-29 and unclear

The refusal read only the **first** record in a direction. The same change is
recorded more than once -- a manual `verify` and a round of the loop both write
it -- and the records made before the pace was kept have nothing in that field,
so the first one found had no pace and refused a direction the atlas also held
a measured gain for.

Every record in the direction is read now, and a direction is not refused when
any record in it shows a pace gain the driving could not have made. The state
on this machine after that: `TOE_OUT_LF` 3 -> 2 refused because the value 2 has
already been measured, and **2 -> 1 open**.

The manual `verify` also judges by the pace now, and keeps it in the record. It
was recording the behaviour verdict alone, so a change checked by hand could
never be the record that lets a direction continue.

### The first sweep that ever completed

The search had run out of directions: `TOE_OUT_LF` 2 -> 1 was open but the car
was at 3, and the tool would not repeat 3 -> 2 because that had already been
measured. Pressures were still at the car's own 16 psi and had never been
measured, and pressures are the first stage of the tuning order.

So three values were swept with four laps each:

     value  best lap  median   pace   grip  laps
      16    71.701 s  71.755 s 4.91 % 1.208   4
      17    71.615 s  71.671 s 5.80 % 1.211   4
      18    71.663 s  71.675 s 5.86 % 1.214   4

    PRESSURE_LF = 17 was the fastest at 71.615 s, but the difference from the
    next value is inside the scatter of this sweep, so it is not a result

That is the honest answer with four laps a value: the grip rises as the
pressure rises (1.208, 1.211, 1.214) and the best lap does not separate the
values. A sweep whose own points scatter by more than the gap has found
nothing, and the tool says so rather than promoting 17.

Getting there took two faults, both of them in the sweep and neither of them
reachable until it ran:

**It crashed on its first value.** `changed.get(key, 0.0)` was called on a
`SetupValues`, whose `get` takes one argument:

    TypeError: SetupValues.get() takes 2 positional arguments but 3 were given

Every sweep raised it after writing its first value. No sweep had ever
completed, and the tests never caught it because none of them ran the sweep
against a setup. It now reads the value once, and a value that is missing is
raised rather than quietly asked for as zero -- which would have put a zero
into the car and measured it.

**It restarted a session the program had just started.** Value one restarted
before waiting, and the game refuses a restart while the car is still in its
pit box:

    the session did not start again: the game kept the session it was in

That is the same fault `ADR-0042` fixed in the loop, in the command next door.
The sweep now restarts value one only when the session already has laps in it.

**And the sweep says how close it was.** A verdict of "not a result" leaves the
driver asking by how much, so the sentence now carries both numbers:

    PRESSURE_LF = 17 was the fastest at 71.615 s, but the difference from the
    next value is inside the scatter of this sweep, so it is not a result: the
    two best values were 0.048 s apart, and this sweep can only call a
    difference bigger than 0.056 s

A miss of 0.008 s is a different thing from a miss of 0.5 s, and a reader can
now tell which one it was.

### Eight laps a value answers, and the answer changed

The same three pressures were swept again with eight laps a value:

     value  best lap  median   pace   grip  laps
      16    71.633 s  71.736 s 4.26 % 1.216   8
      17    71.637 s  71.662 s 4.62 % 1.217   8
      18    71.577 s  71.621 s 4.48 % 1.217   8

    PRESSURE_LF = 18 was the fastest at 71.577 s, 0.056 s clear of the next
    value, which is more than this sweep scatters

That is the first measured optimum this project has produced: a value the tool
can tell apart from the others, on the stage of the tuning order that comes
first, with the margin stated.

And it is a lesson about the four-lap sweep before it. That one said 17 psi was
0.086 s faster. With twice the laps, 17 and 16 are the same to four
thousandths of a second and 18 is the fastest. The four-lap answer was the
scatter of its own laps, which is exactly why the tool refused to call it.

### A sweep wrote a value it had just said was not a result

After the four-lap sweep the tool wrote `autotune-bmw_z4_gt3-sweep.ini` at
17 psi -- the value it had just described as "inside the scatter of this sweep,
so it is not a result". A file carrying a value chosen by the noise in its own
laps is a file somebody loads because it says "fastest". Nothing is written now
unless the sweep could tell that value apart, and when it is written the tool
says what the game's own setup still holds:

    the game's own setup still holds PRESSURE_LF = 16; load this file to put 18
    in the car

That sentence was missing and it matters: the sweep changes the setting in the
*running session*, value by value, and never touches the setup the game keeps.
Measured after the eight-lap sweep: the file held 18 psi and `last.ini` still
held 16.

### The best value was the edge of the range

Eighteen pounds was the fastest of sixteen, seventeen and eighteen -- and it
was also the highest value tried. A sweep that stops at the end of its own
range has found the best of the values it drove, not the best the car will
take, and nothing in the output said so. A driver reads "fastest" and takes
the boundary for the answer.

The sweep now says it:

    PRESSURE_LF = 18 was also the highest value tried, so the best may lie
    past the end of this sweep

Sixteen and seventeen were the same to four thousandths of a second, so the car
was still getting faster at the top of the range. The sweep upward from
eighteen was started on the strength of that sentence.

### A stint died because the game paused itself

That upward sweep counted one lap and then nothing for three minutes:

    the game counted 1 lap(s) and then nothing for 180 seconds; the car is not
    driving

Nothing was wrong in the app's log. The car was not driving because the *game*
was not running: the game pauses itself when another window takes the focus,
and a paused game counts no laps. The tool put the game's window in front once,
before it pressed Drive, and never again.

So the wait for laps now calls out once when they stop coming, and what it
calls is "put the game's window back in front". The wait keeps its own timeout,
so a stall that was not a pause is still given up on, and the reason now names
the pause instead of saying only that the car is not driving -- which sent the
reader to the app when the fault was elsewhere.







### The first round measured somebody else's laps

A three-round search started against the game that was already up failed at
round one:

    round 1 of 3
    the game counted 4 lap(s) and then nothing for 180 seconds; the car is not driving

The session already held four laps from the four-lap stint before it. Round
one does not restart (ADR-0039), which is right for a session the program has
just started and wrong for a session that was already running: it took the
four laps as its own and waited for five more that were never going to be
driven.

The rule is now: the first round restarts unless the session has no laps in
it. The question is answered from the newest log the bridge wrote, by the same
reader the round uses to know when its own laps are done.
`ADR-0042`.

The hand-back was exercised on that failure and worked -- the program printed
`the car is handed back to the game`, the flag went to `active=0`, and the car
stopped. Before today that failure would have left the car lapping until the
game was closed.

The loop's own test had been answering that question from the machine's real
telemetry folder, so it depended on whatever stints happened to be on disk. It
now reads a scratch folder, and two tests cover the two paths.

### The same fault was in two more commands

`tune` was the only command that handed the car back. `sweep` and `drive`
drive the car as well, and neither said so -- so either of them would have
left the car lapping in exactly the way that was reported.

Both now write the flag before they ask the game for anything and clear it in
their `finally`. And the rule is checked against the commands themselves:
`tests/test_every_driving_command_parks.py` reads the source of `cmd_tune`,
`cmd_sweep` and `cmd_drive` and refuses one that sets the flag without
clearing it, or that clears it outside a `finally`. A source check is the
right shape for this fault, because the fault is a missing line.

## 2026-10-29 — three stints lost, and the two faults behind them

Three sweeps of `PRESSURE_LF` at eight laps each counted one lap and then
nothing, and all three gave up three minutes later saying the game had paused
itself. It had not. The log the bridge was writing was growing the whole time,
and it held a car with no inputs and no speed:

    t      speed_kmh   gas   brake  steer   lap_count
    74.9      97.0    0.41   0.00  -67.2     0     <- the lap's last input
    80.1      52.9    0.00   0.00   0.00     0
    162.2      0.2    0.00   0.00   0.00     1
    470.5      0.0    0.00   0.00   0.00     1

A picture of the screen taken while it stood there showed the lap timer at
7:38 and the car behind a barrier on the grass, so the car had been let go and
had coasted off. Two faults, and they are separate.

**The word that the program is driving could not be checked (ADR-0044).** The
app parks the car when the word says the program has finished. The word had no
time on it, so a `0` left by the run before and a `0` written a moment ago were
the same thing. The game's own log shows the app being loaded again in the
middle of that stint -- a log with a header and no rows appeared at 21:18:01 --
and an app that is loaded again reads the patch's storage before the bridge has
written into it. The word now carries `written_at`, the three places that wait
write it again once a second, and a word older than sixty seconds is a program
that has gone. That last part is also how a killed program hands the car back.

**The stint could not see the car (ADR-0045).** It waited on the lap counter,
so a game that is not simulating, a car that is not moving and a car that is
moving where the line is not all looked the same, and its one answer was to
raise the window and give up naming the wrong cause. `LiveLaps` now gives back
the last speed read, whether the car has moved at all, and how many rows it has
read. A log that stops growing is a pause and the window goes back in front; a
car that has stopped after moving is a car nothing is driving, and the session
is started again for it, at most twice; a car that is moving and not counted is
said to be driving a lap the game does not count.

The reason a stint gives up is now built from what the session showed, so a
driver is not sent to the window for a car that had stopped.

### The run that proved it, and the optimum it found

One sweep of `PRESSURE_LF` at 18, 19 and 20 pounds, eight laps each, with
`--launch`: the program started the game, drove the game's menu to its first
button, changed the setup through the app, the app pressed the pits Start
button, eight laps were driven at each value, and the car was handed back at
the end. Exit code 0, forty minutes, nobody at the keyboard. The bridge in the
game reported itself as `0.11.0` with no errors, and the word that the program
is driving was rewritten every second throughout.

    18 psi   71.578 s
    19 psi   71.700 s
    20 psi   71.809 s

The first version of the sweep called that "not a result", because its yardstick
was the spread of the three values being compared, and a clean order spread over
0.23 s read as noise. The yardstick is the laps now (ADR-0046): the laps at each
value repeat to three or four hundredths, so 0.122 s is a result against a
yardstick of 0.061 s. Measured that way the tool names eighteen pounds -- and
the value before it, seventeen, was 71.637 s in the sweep the day started with,
so the minimum is bracketed on both sides for the first time.

### The conversation was run against a model that answers, and it found a fault

A live conversation about the Z4 GT3 at Magione prescribed `TOE_OUT_LF 5 -> 4`.
The car was not running with a front toe of five: the atlas said it had run
`3 -> 2` two hours earlier, and the game itself held two.

The tool read `setups/<car>/generic/last.ini`, and the game writes that file
when the session ends -- so a change made in the running session is not in it
until then. Every prescription made while a session was running was made
against a setup the car had stopped running, and the change was computed from
it. The same fault was in the loop, which reads the same file.

So the game now publishes the setup it is running (ADR-0048): the app asks the
game for its spinners, the bridge relays them, and a prescription is made from
what the car holds. The published setup carries the car's name, so a setup
published for the M3 E30 is never read as the Z4 GT3's, and the tests read a
scratch file rather than the game's own live state.

### The conversation can have the car drive

The conversation could talk and it could write a change, and it could not find
out whether the change was worth anything -- so it was half a conversation
about tuning. It has a third word now (ADR-0049): `drive` starts the session
again, has the car drive, measures the session it wrote, and carries on with
the new diagnosis, the new plan and the check of the last change against the
session that followed it.

Verified on this machine: the conversation started the game by itself, the car
drove six laps under the autopilot, and the change prescribed earlier was
checked against the session that followed it -- `the entry_understeer_ratio
went 1.6573 -> 1.6609 (falls, not far enough to say)`, with the best lap from
71.566 s to 71.715 s.

### The change was in the running session and nowhere else

That run found the last fault. The check said it plainly: *"this session ran
TOE_OUT_LF = 5, so the change was not in the car and the session says nothing
about it."*

The change had been made in the running session and the app had said `ok`. It
was gone because a session that starts again takes its setup from the garage --
the file the game keeps -- and nothing wrote the change there.

So the drive asks the app to make the standing change again in the session
that is about to be driven (ADR-0050), and the file the game keeps is left
alone: it is the driver's own saved setup. The app's own log shows it
happening, and the published setup agrees:

    ACAutoTune: setup TOE_OUT_LF 4 -> 4 (ok) (the game has TOE_OUT_LF at 4)
    ACAutoTune: setup TOE_OUT_RF 4 -> 4 (ok) (the game has TOE_OUT_RF at 4)

And a session whose setup is not known now says so and is not recorded at all
(ADR-0051), because an atlas record is read as evidence and a record of a
change the car never ran is not evidence about the change. Two such records
were in the atlas and were taken out by name.

The conversation also says why it cannot offer a change, the way the loop does:

    TOE_OUT_LF: TOE_OUT_LF has already been at 3 here: unclear on 2026-10-29
    DAMP_BUMP_LF: DAMP_BUMP_LF has already been at 8 here: confirmed on 2026-10-29
    ARB_FRONT: ARB_FRONT was moved from 4 to 1 on 2026-10-26 and the car was
    0.641 s slower; it will not be moved again in that direction

### The GUI

The program has a graphical interface now (`ADR-0052`). It is a local web
app: a server in the project listens on this machine and serves one page to a
browser, so a stint and a model's answer do not freeze a window. The page has
the car and the track as dropdowns, a setup profile manager, a one-click
optimize that drives the sweep, and a chat sidebar that talks to the same
mechanic agent the command line does.

The server is the standard library's, so no dependency was added. The work
that takes time runs on a worker thread and reports through a small state the
page reads, so the page stays alive while the car drives. The one-click
optimize launches the game itself, drives the value the car is on and one step
either side of it, and writes each value's setup to the driver's own setups
folder -- the same sweep the command line drives.

Verified live: the one-click optimize launched the game by itself, the app let
the car out of the pits, and the sweep drove value after value while the page
watched the laps come in. The chat sidebar answered a question from the facts
the tool measured, and honestly said when the facts did not show the behaviour
the driver asked about.

## 2026-10-30 — P7: structured global search

### The global-search contract

The requirement to rule out a faster full setup cannot be met by a black-box
lap-time search without either testing every legal combination or supplying a
valid bound over every untested region. Research on Gaussian-process confidence
bounds, safe exploration, trust-region Bayesian optimization, racing, and
physics-informed race-car sensitivity supports a staged mixed-variable search
with an explicit certificate rather than an unqualified optimum claim.

ADR-0053 records the contract. The first implementation is
`optimization/search.py`: it derives the finite stored-value grid from each
car's declarations, keeps the pressure → springs/ride height → alignment →
dampers → aero order, reaches multi-parameter candidates through one-parameter
transitions, and returns `best_measured` unless validated lower bounds support
`certified_epsilon_optimal`. The certificate also records the driver identity;
the project reference driver is not silently called Assetto Corsa's stock AI.

The staged optimizer now ranks one-change neighbors by an uncertainty-aware
prediction, evaluates them sequentially, restores the incumbent through a
single legal change before moving stages, and keeps the measured evidence
separate from those restore stints. Eleven tests cover the search space,
representation, legal values, ordered transitions, multi-parameter refusal,
explicit grids for continuous values, staged proposals, restore transitions,
and both certificate outcomes.

The live evidence boundary is now explicit in `optimization/telemetry.py`:
session analysis is converted to a measurement only from four or more steady
racing laps, with a two-standard-error confidence radius. This keeps noisy or
short AI stints from being treated as setup gains.

The `optimize --car ... --track ...` command now connects the staged search to
the existing Assetto Corsa rig, applies one bridge change per stint, measures
the resulting telemetry, writes `autotune-result.ini` under the user's setups
folder, and records the evidence JSON under `var/optimization/`. With no
validated lower bounds it reports `best_measured`; it does not claim that an
untested setup cannot be faster.

The certificate path now accepts a checked sensitivity-envelope document. The
live command refuses a file unless it declares validation and names the exact
car, track and project reference driver. Its sensitivities are measured in the
car's physical units, including conversion from click indices, and the bound
provider covers the remaining grid without enumerating it. The optimization
command also clears the driving flag in its failure path, and its source guard
now includes this command among the commands that must hand the car back.

Proposal ranking now uses the existing car and aero time layer through
`optimization/predictor.py`. Effects the model can price are ranked with a
smaller uncertainty radius; parameters the model cannot price stay explicitly
uncertain and remain candidates for measurement. This prior changes only
which legal one-change experiment is tried next. Telemetry remains the source
of measurements, and the sensitivity envelope remains the only path to a
global certificate over untested setups.

The proposal model now learns as the run proceeds. A Gaussian process in
`optimization/bayesian.py` fits the residual between the physics prior and the
measured lap time, and the staged optimizer feeds it the baseline and each
subsequent stint. Its posterior changes proposal order and uncertainty only;
the certificate still requires a separately validated lower bound.

The evidence JSON now retains each proposal's predicted mean, uncertainty and
stage, along with every physical restore transition. A result can therefore be
audited for the one-change path that produced it rather than only for its final
setup and lap measurements.

Envelope parsing is now a tested library boundary. It rejects malformed JSON,
unvalidated documents, mismatched car/track/driver identities, and non-numeric
sensitivity values before the live command acquires the game rig.

The GUI's `Find optimal setup` action now invokes the same staged all-parameter
optimizer as the command line. It no longer runs the older one-adjustment sweep;
the page reports the result, certificate status and certificate reason from the
shared evidence JSON.

## 2026-11-01 — P7: the envelope now generates itself

The certificate could consume a validated sensitivity envelope but nothing
produced one; the `certified_epsilon_optimal` outcome was unreachable in
practice. `acautotune envelope --car ... --track ...` now builds the envelope
from the measured evidence an optimize run recorded, and the certificate path
runs end to end inside the project: measured evidence in, envelope out,
certificate up.

The estimate takes every measured pair of setups that differs in one parameter
alone and keeps the largest slope, inflated by both confidence radii so the
noise cannot read as physics, in the car's physical units. A parameter with no
measured pair gets no invented sensitivity: the command refuses and names the
parameter.

The gate is refutation, and it is built so an outlier cannot clear itself.
Every measurement is held out in turn, the sensitivities are re-estimated from
the anchors it left behind, and the strongest lower bound those anchors give
it is compared with the fastest lap its own measurement still allows. A bound
above that refutes the envelope and nothing is written. Evidence too sparse to
estimate around a held-out point is a refusal, not a skipped check. The
document that ships carries the all-data estimate, which is a maximum over all
pairs and can only be at least what every check ran with, so the certificate
receives a more conservative envelope than the one that survived.

The document records the noise allowance it was validated with, and the loader
refuses an optimize run whose `--bound-noise` is smaller: a run that subtracts
less noise than the validation allowed makes stronger promises than were
checked. The validation is empirical and the document says so on its face — it
proves consistency with everything measured, not a property of untested
setups.

`ADR-0054`.

### Landed

- `src/acautotune/optimization/envelope.py`: pair-slope estimation with radius
  inflation and per-parameter refusal, leave-one-out refutation with
  per-held-out re-estimation, the document builder, and the evidence reader
  with car/track/driver identity checks.
- `src/acautotune/optimization/bounds.py`: the loader checks the envelope's
  validated noise allowance against the run's.
- `src/acautotune/cli.py`: the `envelope` command reads the run's evidence
  JSON (or `--evidence` files), checks identity, and writes
  `var/envelopes/<car>__<track>.json`; `optimize --sensitivity-file` passes its
  `--bound-noise` to the loader.
- `tests/test_optimization_envelope.py` is new: twelve tests over the slope
  estimate, the margin, the refusal for a parameter without a pair, refutation
  by a held-out lap, the sparse-evidence refusal, the loader round trip, the
  end-to-end certified certificate from generated evidence, the noise
  allowance check, and the evidence reader's identity and grid checks.

### Next

- The stock-Assetto-Corsa-AI identity remains open: an envelope generated
  from `project_reference_ai` evidence names that driver, and the optimizer
  under another driver refuses it.
- The generator reads optimization evidence only; sweep results are not yet
  persisted in a form it can read, and they are the denser evidence per
  parameter.

## 2026-11-01 — P7: sweep evidence feeds the envelope

The envelope generator now reads the controlled experiments too, not only
what the optimizer happened to measure. A sweep is the denser evidence per
adjustment — several values with everything else held still — and the atlas
already kept each point's steady laps. What it did not keep was the setup
the point ran in: the sweep record gains `base`, the full starting setup in
stored values, and each point gains `stored`, the values the car was asked
for, for the swept key and its axle partner. The record also gains the
driver. Old sweeps read with these fields empty and are skipped with a
named reason rather than guessed at.

`acautotune envelope` merges the two evidence sources: the optimization
evidence files first, then the sweeps this car and track hold in the atlas,
rebuilt into full measured setups (`--no-sweeps` opts out). Duplicate setups
across the groups keep the first group and every dropped duplicate is
named.

The estimator's pair rule relaxed to take the evidence in: a pair's rise is
attributed to every axis the two setups differ in, at each axis's physical
distance, which keeps the one condition a Lipschitz bound has to meet —
the weighted reach pays for every measured rise — with room. It is the
conservative direction on purpose: over-attribution weakens the
certificate, under-attribution would break it. A parameter whose only
evidence is axle-coupled sweeps gets an upper bound; one with
single-parameter optimize evidence keeps its tighter slope.

A rebuilt sweep point is evidence only when it can say what setup it was:
no stored values, too few steady laps, a missing or mismatched driver, or a
setup outside the search grid — each is left out with a note saying which
and why.

`ADR-0055`.

### Landed

- `src/acautotune/diagnosis/atlas.py`: `SweepRecord` gains `base` and
  `driver`, `Swept` gains `stored`, with readers that default old records
  to empty and refuse malformed values.
- `src/acautotune/cli.py`: `sweep` records the base setup, the driver and
  each point's stored values; `envelope` merges the atlas sweeps for this
  car and track into the evidence, prints the counts and every note.
- `src/acautotune/optimization/envelope.py`: `measurements_from_sweep`
  rebuilds recorded sweeps into full measurements with named skip reasons,
  `merge_measurements` joins evidence groups keeping the first of each
  duplicated setup, and the estimator attributes a pair's rise to every
  differing axis.
- `tests/test_optimization_envelope.py` gains the tests over two-parameter
  attribution, the sweep rebuild, the skip reasons, and the merge.

### Next

- The stock-Assetto-Corsa-AI identity is settled later this day by
  `ADR-0056`: the certificate's driver is the project's reference AI.
- A live run: drive the sweeps that price the declared parameters, then
  `acautotune envelope`, then `optimize --sensitivity-file` — the
  certificate chain no longer needs anything the project cannot produce
  itself.

### The certificate chain proves exactly what is near-optimal, checked against ground truth

`scripts/check_certificate_chain.py` runs the whole chain — car-derived
search space, staged optimizer, envelope generation with its leave-one-out
refutation, Lipschitz region bounds, certifier — against a lap-time law
whose optimum is known by enumeration. The game's side of the loop is
stood in for by the law, seeded and reproducible; everything else is the
real code under test. On a 256-setup grid it measures 13, generates the
envelope from those 13, and certifies the incumbent the law says is within
two thousandths of the optimum. A lying envelope — every sensitivity
divided by eight — breaks its promise on 9 of the 13 measured setups,
which is the falsifiability the refutation gate exists for.

The check also reports what an honest first certificate looks like:
epsilon 3.440 s against a grid whose whole spread is 1.130 s. The claim is
true and loose, because the envelope prices the far, unmeasured corners at
the full attributed reach on every axis at once. A tighter epsilon wants
measurements nearer those corners — the search's next budget, not a
loophole.

### Changed by this work

- `scripts/check_certificate_chain.py` is new: the desk-level end-to-end
  demonstration of the certificate chain on known ground truth, exiting
  non-zero on any overclaim, missed optimum, unrefuted lie, or grid-sized
  budget.


### Region-wise Lipschitz bounds land, and the study says where they pay

`ADR-0057` named the next slice and it is built: `regionwise_lipschitz_bounds`
in `optimization/bounds.py` splits each axis's stored grid into runs at
the measured values and bounds every unmeasured box of the partition on
its own, each box priced by its strongest measured anchor at the weighted
reach of the box's corners — exact, because a weighted distance to a box
peaks at a corner. The boxes cover the whole grid exactly, `certify`
checks completeness as before, and a box count past the cap falls back to
the single conservative region. The live optimize path uses the
region-wise provider whenever a validated envelope is in force: never
looser, since every box's reach is at most the global reach.

The tightness study now compares the two providers at every coverage
level, and the answer is the honest one. Strict tightening is real but
geometric: the unit grid shows a clear win when the binding gaps are
interior, and the certified epsilon falls there. It is not universal: on
the quadratic law the binding unmeasured neighbourhood touches the grid's
edges at every coverage level, and the region-wise bound tracks the global
one exactly — both providers price a far box from the same anchor at the
same reach. Tightness lives where the law is steepest; granularity decides
who prices a region, and only measuring that region makes it cheap. The
study prints which one the current evidence gets, so a future change that
breaks the never-looser property fails in the open.

`ADR-0058`.

### Changed by this work

- `src/acautotune/optimization/bounds.py`: `regionwise_lipschitz_bounds`
  with the run partition, the per-box anchored bounds, exact coverage, and
  the capped fallback to the single region.
- `src/acautotune/cli.py`: the optimize command's bound provider is the
  region-wise one whenever an envelope is in force.
- `scripts/check_certificate_tightness.py` compares global against
  region-wise epsilon per coverage level and reports the three findings,
  including the honest third one.
- `tests/test_optimization_regionwise_bounds.py` is new: exact coverage,
  never-looser, the strict interior-win on the wide grid, the full-grid
  empty case, the capped fallback, and the partial-envelope refusal.

### The leftover budget is spent on coverage

`ADR-0057`'s study found the search stalling at thirteen setups whatever
the budget. That is fixed: with `explore_unmeasured`, the staged loop's
leftover budget goes to the far, unmeasured grid — the farthest setup is
chosen by a separable heuristic (each axis's stored values ranked by
distance to the nearest measured value on that axis, combinations walked
within a bound), reached through the ordered one-change path so the
mechanic's discipline survives a far corner, and every intermediate setup
counts as a measurement. Measured on the study law: budget 48 now measures
48 setups instead of 13, and budget 220 measures 220 instead of 13.

Two real defects were caught while building it. Restore could jump back
with a multi-parameter change when a path was cut short by the budget;
it now walks the ordered path. And the first farthest-point heuristic
returned nothing once every corner was measured, because the remaining
gaps were combinations of measured values that no per-axis score sees; the
fallback enumerates bounded combinations.

The live `optimize` path enables exploration only when a bound provider is
in force: with an envelope, coverage is what the certificate prices;
without one, extra stints would buy nothing the run can claim.

The study's four findings are now printed by
`scripts/check_certificate_tightness.py`: the greedy search stalls; a
global certificate loosens as coverage reveals steeper regions; region-wise
bounds are never looser and sometimes tighter; and spending the budget on
coverage is what makes a budget mean anything. What the certificate gets
for that coverage is reported per budget rather than assumed.

`ADR-0059`.

### Changed by this work

- `src/acautotune/optimization/optimizer.py`: `explore_unmeasured`, the
  coverage phase, `_farthest_unmeasured` with its bounded combination
  fallback, and a `restore` that walks the ordered path.
- `src/acautotune/optimization/search.py`: `transitions_from(start, target)`
  so a path can begin where the car is, not only at the baseline.
- `src/acautotune/optimization/run.py`: exploration is enabled exactly when
  a bound provider is supplied.
- `scripts/check_certificate_tightness.py`: probe 1 compares greedy against
  coverage-spending budgets, probe 3 reports the certificate each budget
  earns, and the findings list grows to four.
- `tests/test_exploration.py` is new: the budget goes unspent without the
  flag and is spent with it, every step of a path is one legal change, a
  fully measured grid certifies, and a far path starts where the car is.

### A certified epsilon inside the grid's own spread, without exhaustive search

The tightness study found the region-wise provider collapsing: coverage
spreading measures every axis value early, and the run partition — which
splits only at unmeasured values — becomes one box, tracking the global
bound exactly. A fixed cell partition does not care what was measured, and
it wins at every evidence level measured: 3.061 s to 1.446 s at 21 setups,
3.173 s to 0.913 s at 109, 3.182 s to 0.791 s at 189. At 220 of 256 setups
the certified epsilon is 0.620 s against a grid whose entire spread is
1.130 s — a near-optimality claim inside half the grid's own range, earned
on 86 % of the setups rather than all of them.

Because a certificate's epsilon is set by its weakest region and every
candidate partition is sound, the provider no longer assumes which
partition is better: `tightest_region_bounds` computes the run partition
and the two- and three-deep cell partitions and returns the one whose
weakest region promises the most. The live optimize path and the envelope
command's reported epsilon both use it, so the number a driver sees is the
number a run holding that envelope would certify.

`ADR-0060`.

### Changed by this work

- `src/acautotune/optimization/bounds.py`: the `cells` partition and
  `tightest_region_bounds`, with the box-count cap and the single-region
  fallback unchanged.
- `src/acautotune/optimization/envelope.py` and `src/acautotune/cli.py`:
  `certifiable_epsilon` and the live bound provider use the tightest
  sound partition.
- `scripts/check_certificate_tightness.py`: probe 2 compares the run
  partition against the tightest, probe 3 reports the ladder under
  coverage spending, and the findings list grows to five.
- `tests/test_optimization_regionwise_bounds.py` gains the collapse test
  and the tightest-partition test; the envelope test derives its gap from
  the same provider the code uses.

### The production path, checked end to end — and two defects it found

`scripts/check_production_optimize.py` drives the entry point a run
actually uses (`optimization.run.optimize`, behind both the `optimize`
command and the page's one-click button) with the game stood in for by a
seeded law, and checks what only exists on that path: the setup file holds
the incumbent, the evidence JSON names the car, the track and the driver
and re-reads as the run's own measurements, and the certificate is
`certified_epsilon_optimal` only when a bound is supplied.

Running it found two defects that no component test could see, both of
which would have shipped a tool that looked like it worked:

1. **The bootstrap deadlocked.** Coverage was spent only when a bound
   provider was present, on the reasoning that extra stints buy nothing a
   run without bounds can claim. But coverage is also what an envelope is
   built from, so a first run stalled at its stall point, its evidence was
   too sparse to validate an envelope, and no run could ever earn a
   certificate. `optimize` now takes `explore_unmeasured` explicitly, and
   the command sets it when the driver asked for a certificate — the run
   then spends its budget on the evidence the next run certifies from.
2. **The default epsilon made certification unreachable.** `--epsilon`
   defaulted to 0.0, which asks the certificate to prove that nothing at
   all is faster — so even a validated envelope reported `best_measured`
   and the driver had to guess a tolerance. A run now asks for the
   tightest claim its evidence supports when no tolerance is named, and
   `--epsilon` defaults to that rather than to zero.

With both fixed, the desk check runs the whole thing: run 1 reports
`best_measured` after 40 measurements, its evidence validates an envelope
at epsilon 1.689 s, and run 2 through the production entry point reports
`certified_epsilon_optimal` with the setup file and the evidence JSON
agreeing with the certificate.

### Changed by this work

- `scripts/check_production_optimize.py` is new: the production entry
  point driven end to end against the seeded law, checking the written
  setup, the evidence document and the certificate against each other.
- `src/acautotune/optimization/run.py`: `explore_unmeasured` is the
  caller's decision, defaulting to "only with bounds" but overridable so a
  bootstrap run can gather evidence.
- `src/acautotune/optimization/optimizer.py`: `epsilon_s=None` certifies
  the tightest claim the evidence supports instead of requiring a guessed
  tolerance.
- `src/acautotune/cli.py` and `src/acautotune/web/worker.py`: a certificate
  is requested with the evidence's own tolerance, and the command spends
  coverage when a certificate was asked for.
- `tests/test_optimization_certificate_provider.py` gains the test that a
  run asked for no tolerance certifies its tightest claim.

### The first live attempt: what a real car and a real menu actually do

The owner authorised a live run. Preparing it found two blockers, one of
which is the tool's and one of which is the machine's.

**The tool's: a real car has fifty parameters.** The Z4 GT3 declares 50,
and `SearchSpace.from_car` refused the whole car because twelve stored
values sit outside their declarations — four cambers in tenths of a degree
and eight fast-damper click indices beyond the declaration's own count.
Those are the stored-unit anomalies `ADR-0005` recorded and PLAN Q5 left
open. A run now names its search domain (`--parameters`, `ADR-0062`), and
the certificate records it as an assumption so a claim about four
adjustments cannot read as a claim about the car. The pressure domain the
first run asks for builds: four axes, 1 336 336 candidate setups.

**The machine's: the game resumes an online session.** `--launch` started
the game, and the menu sequence pressed Drive — but Assetto Corsa resumed
its previous session, which is an online server: the screen showed
`Connecting to 101.34.216.148:9601 TCP` and an F1 2026 Miami mod loading,
then `Failed to launch the race — Failed to connect: handshake failed`.
Drive is the right button; the session behind it is not ours. That
configuration lives in the owner's Documents folder, which this tool will
not modify (R8), so the practice session has to be started by the owner.

Also visible in that attempt: the game's window could not always be
brought to the front while another program held the foreground, which the
tool reports by name rather than pressing keys into whatever has focus.

### Changed by this work

- `src/acautotune/optimization/search.py`: `from_car` takes `keys`, the
  search domain, with named refusals for undeclared and empty domains.
- `src/acautotune/cli.py`: `optimize --parameters` and `envelope
  --parameters`, and the domain recorded in the certificate's assumptions.
- `src/acautotune/web/worker.py`: the page's run names no domain, so it
  searches the whole car exactly as before.
- `tests/test_the_search_domain.py` is new: the domain holds only its
  parameters in the tuning order, the rest of the setup is untouched, an
  undeclared or empty domain is refused, and a parameter outside the domain
  need not be readable in the fitted setup.

### The page's one-click now works on a real car

The page's button passed an empty domain, which builds the whole car — and
on the Z4 GT3 that refuses because twelve stored values sit outside their
declarations. The button is for a driver with no opinion yet, so it now
moves the first stage of the hard tuning order: the pressures. The
certificate records that domain, so the claim says what was searched
rather than reading as a claim about all fifty adjustments.

### Changed by this work

- `src/acautotune/web/worker.py`: `_first_stage_domain` names the car's
  lowest-order parameters, and the one-click run passes them.
- `tests/test_the_gui_envelope.py` gains the test that the domain is the
  first stage and not the whole car.

### Considered and refused: local Lipschitz constants per box

The obvious next tightening is a Lipschitz constant per box instead of one
per axis, fitted to the measured pairs inside that box. It was considered
and refused, and the reasoning is recorded so it is not re-attempted as if
it were new.

A local constant fitted to two or three points inside a box is not
validated anywhere. The global constant at least survives the envelope
generator's leave-one-out refutation against every measurement; a local
one has almost nothing to be refuted by, and when it under-estimates the
bound it produces a certificate that overclaims — the one failure mode R6
and the refutation gate exist to stop. A tighter number that cannot be
wrong is worth less than a looser one that can.

The sound version of the idea is the generator's own gate applied per box:
fit a local constant, hold each point in the box out in turn, and adopt
the local value only when nothing refutes it. That pays only where a box
holds enough measurements to test against, which on real evidence is rare,
and it is a change to make when a live run has produced boxes worth
testing rather than before.

What already tightens without any of this: per-box *anchoring* — each box
is priced from its strongest anchor rather than from the whole grid's
worst case — which is in place (`ADR-0058`, `ADR-0060`).

### The tool starts its own session now

The owner asked the right question about the blocked live run: Content
Manager is a third-party program too, and it starts any session with any
car and track. It does that by writing `cfg/race.ini` and launching
`acs.exe`. Nothing about it is privileged, so neither is this tool.

The obstacle was `R8`, which said the tool reads the Documents folder and
does not modify it, and the session was therefore left to the owner as one
press. A requirement change was asked for and made: `R8` now permits one
additional write — the game's session file, taken over to start a session
the tool was asked to start, after the original bytes are read, and given
back byte-for-byte when the process ends, including after a failure.

`reference/session_config.py` writes the session: it takes the file the
game itself produced, replaces only the session's identity (car, track,
layout, mode, duration, lap invalidation, remote flag) and keeps the game's
own keys, because a minimal edit to a file the game already accepts is
safer than a file written from nothing. `[REMOTE] ACTIVE` is set to `0` on
every session it writes — that one key is the difference between a local
session and the server join that failed the first attempt.

`optimize --launch` holds the file for the whole run, because the game
reads it when the session opens rather than at launch, and `atexit`
carries the undo. Ten tests cover it, including the file coming back
byte-for-byte when the run raises.

`ADR-0063`, and `R8` in `AGENTS.md` is amended.

### Changed by this work

- `src/acautotune/reference/session_config.py` is new: `SessionRequest`,
  `render`, and `SessionOverride`, which reads bytes and restores them.
- `src/acautotune/cli.py`: `_take_the_session_over` and
  `_give_the_session_back`, called from the launch path, with the file
  held until the process ends.
- `AGENTS.md`: `R8` amended to permit the session file and require its
  return.
- `tests/test_starting_a_session_file.py` is new.

### The live runs, and the four things only they could find

The owner authorised a live search and then asked the question that unblocked
it: Content Manager is a third-party program too, so how does it start a
session? It writes `cfg/race.ini` and launches `acs.exe`. Nothing about that
is privileged, and `R8`'s prohibition on writing the Documents folder was
this project's own rule rather than a technical limit. It was amended
(`ADR-0063`) and the session start was implemented.

Getting from "the command runs" to "the car is measuring" cost four faults,
none of which any test could see, and each is now fixed with the check that
would have caught it:

1. **The session was a server join.** `[REMOTE] ACTIVE=1` with
   `SERVER_IP=101.34.216.148` made Drive connect to `Cadillac-JS` and fail
   with `handshake failed`. The session file now always clears that flag.
2. **`invalid race configuration`, from `require_track`.** The file was
   written by `configparser`, which emits `TRACK = magione`; the game's
   reader does not trim, so the track's name was ` magione`. The file is now
   written as `KEY=value` with CRLF, in the game's own shape.
3. **The measurement gate refused the first stint.** `--laps 4` produced two
   steady laps: the first is the run out of the pits, and one lap the game
   did not count. The command now refuses a stint shorter than seven laps,
   before it drives anything, and names the reason.
4. **A killed run would have taken the owner's session file.** `atexit` does
   not run on a hard kill, so the original is also copied to
   `var/session/race.ini.original` before anything is written.
5. **A setup request from an earlier session was still pending.** Found by
   reading the game's own log during the run: it applied
   `DAMP_REBOUND_RR 10770 → 10621` when this run's game started, from a
   request an earlier session had left in `var/telemetry/setup.txt`. The app
   applies a request whose number it has not seen, so a one-shot request
   outlives the run that made it. The file is now cleared at the start of a
   run (`request=0`, empty key), the same rule the restart control follows.
   It did not corrupt the run — the change landed before stint 1, so every
   stint shares that car — but it means that run's baseline is not quite the
   setup the file describes.

With those in place the run drove: stint 1 measured five steady laps at
72.018, 71.864, 71.782, 71.771 and 71.809 s — a mean of 71.849 s with a
scatter of a quarter of a second, which is the baseline every later stint is
compared with.

### Changed by this work

- `src/acautotune/reference/session_config.py`, `ADR-0063`, and `R8` in
  `AGENTS.md`: the session file taken over and given back, with a copy kept
  against a killed run.
- `src/acautotune/cli.py`: the lap-count refusal, and `search_domain` and
  `grid_size` recorded in the evidence so a claim about a subset can be
  audited as data.
- `scripts/show_evidence.py` is new: reads an evidence file and prints every
  measured setup, the derived sensitivities and the certificate.
- `tests/test_starting_a_session_file.py`: thirteen tests over the session
  file, including the byte-exact give-back, the killed-run copy, and the
  `KEY=value` shape.
- `docs/RUNNING_A_LIVE_SEARCH.md`: the runbook now records all four faults.

### The unit anomaly is the format, not one car

Surveying every saved setup on this machine — five cars, every `.ini` under
`setups/` — turns Q5 from a quirk of the Z4 into a property of the files:

```
out-of-declaration values, by parameter family
  CAMBER               56
  DAMP_FAST_REBOUND    52
  DAMP_FAST_BUMP       28
  DAMP_REBOUND         24
  ENGINE               14
  DAMP_BUMP             2
```

Every car, every damper family. That is 176 values in total against a
declaration that is supposed to describe them, which means the
representation the tool reads from `setup.ini` is not the representation
the game writes for those families — not that these cars are malformed.

Two of the three cases are settled by that survey and one is not:

- **Camber** divides by ten in every car and lands inside its declaration,
  matching the measured static camber (`ADR-0005`). A rule derived from
  the car's own files can express that.
- **The engine limiter** is legal as its physical value although its
  declaration says click index, so a value legal in either representation
  can be accepted with the declaration preferred.
- **The dampers** are legal in neither: their stored values are small
  integers (`38`, `22`, `13`, `23`) against declared ranges in the
  thousands. No power of ten fixes it, and no rule can be derived from the
  files alone. The game's own readback during a live session settles it,
  and until then those adjustments stay outside the search domain.

### Changed by this work

- `var/probe_units_all.py` (scratch, ignored): the survey above.

### Camber becomes searchable, and the unit rule the real car required

The unit anomaly recorded above has a rule and now has code. A parameter
whose saved values all fall outside their declaration is adopted with the
whole power of ten that reconciles them, and the declaration is read in the
file's unit — so `CAMBER_LF` declares `−50..−5` tenths instead of `−5..−0.5`
degrees, and the adjustment is searched like any other.

On the Z4 GT3, that turns four unusable adjustments into a domain:

```
CAMBER domain: 4 axes, scale 0.1 each, 2 742 336 candidate setups
baseline read back: LF/RF -27, LR/RR -13   (-2.7 degrees front, -1.3 rear)
```

The real car changed the rule three times, and each change is recorded in
`ADR-0064`:

- **Exactly one factor was too strict.** `CAMBER_LR = -13` against
  `-3..0.5` fits after dividing by ten, a hundred or a thousand, because
  that range spans zero, so a rule demanding a single answer refuses a car
  whose unit is not in doubt. The smallest correction wins instead.
- **The single value is not the evidence; the family is.**
  `derive_stored_scale` is asked for all four cambers, and one factor has to
  reconcile every one of them.
- **The declared step does not divide the file's values.** Whole-degree
  steps land on `-50, -40, ...` and never on `-27`, so an adopted parameter
  is searched at the file's own granularity, one unit.

And one defect caught before any write path existed: the float round trip
through a tenths scale is not exact. `-48 × 0.1 ÷ 0.1` returns
`-48.00000000000001`, and that written into a setup file is a different
value to the game. Seven of the fifty values a camber can hold fail it. The
conversion is done in `Decimal`, which represents whole powers of ten
exactly, and two tests check every value in the tenths and hundredths
ranges.

The fast dampers still get nothing: no power of ten reconciles them, and a
whole-car search still stops there with that reason. The `setups` command
now says as much beside each out-of-range value — which factor explains it,
or that none does.

### Changed by this work

- `src/acautotune/ac/cars.py`: `derive_stored_scale`, `scaled`, `unscaled`,
  and `STORED_SCALES`.
- `src/acautotune/optimization/search.py`: a parameter in a finer unit is
  adopted, with its scale recorded on the axis and its grid stepped by one
  file unit.
- `src/acautotune/cli.py`: the `setups` report names the factor, or says
  that none fits.
- `tests/test_the_unit_a_setup_holds.py` and
  `tests/test_a_parameter_in_a_finer_unit.py` are new.

### The run that threw away forty minutes, and the three fixes it earned

The live run measured five stints and then stopped on a sixth that produced
three steady laps instead of four — one lap the game declined to count. The
gate refused it, the refusal was fatal, and because the evidence was written
only at the end, **every measurement went with it**: no evidence file, no
certificate, an hour of driving discarded.

Three things were wrong and each is now fixed with the test its failure
demands:

1. **A missing measurement is not a fault in the run.** The refusal is now
   `UnmeasurableSession`, which the optimizer records in `skipped` and steps
   over: the change stays in the car, the attempt counts as one that taught
   the search nothing, and the run carries on. Only an unmeasurable
   *baseline* stops it, because then there is nothing to compare against.
2. **Evidence is written as it is measured.** After every stint the file is
   rewritten and marked `partial` while the run is going, so a run that
   stops for any reason leaves what it measured. A run in progress is
   evidence in progress.
3. **The session file's copy is the authority.** The game rewrites
   `cfg/race.ini` when a session ends — after the process that asked for it
   has gone — so the run's byte-exact restore was overwritten by the game
   with our own Magione session. The copy at `var/session/race.ini.original`
   is written once and never replaced, and every take-over restores it
   before reading, which repairs whatever the last run or the game left. The
   owner's file was restored by hand after the failure and is theirs again.

The runbook now carries the command that survives contact with the game:
`--laps 8 --evaluations 6 --envelope --launch`. Eight laps leave a lap of
margin over the gate, and the command refuses fewer than seven before it
drives anything.

### Changed by this work

- `src/acautotune/optimization/telemetry.py`, `optimizer.py`,
  `run.py`: the skip, the `skipped` record, and the per-stint evidence.
- `src/acautotune/reference/session_config.py`: the copy as the authority.
- `tests/test_a_stint_that_cannot_be_measured.py` is new;
  `tests/test_optimization_run.py` and `tests/test_starting_a_session_file.py`
  gain the runs that would have caught all three.
- `docs/RUNNING_A_LIVE_SEARCH.md`: the working command.

### The one open identity question is settled

"Default AI driver" had two readings, and ADR-0053 left the choice open.
ADR-0056 settles it. The reading the project adopts: by default, an AI
drives — and the AI is the game's own autopilot on the player's car, the
reference driver every result already names. The other reading — the
stock AI opponents — is declined with its reasons on record: their setup
is not ours to change without writes R8 forbids, their telemetry does not
exist in the bridge, and the protocol would answer a different question.
The certificate path's one remaining item is empirical: measured laps
dense enough for the envelope to validate, which needs the game and the
owner's consent.

### The one-click optimize now certifies when the evidence allows

The GUI's `Find optimal setup` builds the sensitivity envelope from the
evidence on disk before the car turns a wheel, and hands it to the run when
it validates — that is the difference between a run that reports
`best_measured` and one that can claim `certified_epsilon_optimal`. The
envelope has to exist before the run because the run holds it while it
drives: it is built from earlier runs and the recorded sweeps, and this
run's own evidence joins the pile afterwards, so the certificate grows with
every run even though each run certifies on what came before it. A run
whose envelope build is refused goes ahead without one and measures the
fastest setup it tries, claiming nothing about the ones it did not.

### Changed by this work

- `src/acautotune/web/worker.py`: `_build_the_envelope` invokes the same
  `envelope` command the driver can run by hand and only a fresh, validated
  result is passed to `optimize --sensitivity-file` — a stale file from an
  older evidence pile is never picked up by accident.
- `tests/test_the_gui_envelope.py` is new: the validated envelope is handed
  to the run with the driver's identity on it, and a refused build means
  the run goes without.

### The envelope command now says what the evidence could already certify

`acautotune envelope` closes with the number the whole chain exists for:
the smallest epsilon a run holding this envelope could claim against the
measured evidence on disk. One region bound covers the whole unmeasured
grid, so the certificate hangs on one gap — the incumbent's slowest
plausible lap against the bound's promise about the untested — and that gap
is the answer. A driver who has just finished a day of sweeps can see,
before asking the game for anything, whether the evidence already closes
the question or where the next stint would have to dig.

### Changed by this work

- `src/acautotune/optimization/envelope.py`: `certifiable_epsilon` prices
  the gap; `acautotune envelope` prints it beside the sensitivities.
- `tests/test_optimization_envelope.py` gains the gap test, written on the
  five-point fixture whose arithmetic is exact, and the no-measurements
  case.











### The command line gets the page's head start

`optimize --envelope` does from the terminal what the one-click optimize
does from the page: build the sensitivity envelope from the evidence on
disk before the car turns a wheel, and certify the run with it when it
validates. A run whose build is refused goes ahead and reports
`best_measured`, claiming nothing about the setups it never tried. A
`--sensitivity-file` named explicitly always wins over the convenience
build, because a file the driver picked is a choice, not a default.

### Changed by this work

- `src/acautotune/cli.py`: `_envelope_before_the_run` builds the envelope
  through the same `envelope` command the driver can run by hand; the
  `optimize` command gains the `--envelope` flag.
- `tests/test_the_optimize_envelope_flag.py` is new: the flag builds and
  names the envelope, without it nothing is built, and a refused build
  means the run goes without.

### How tight a certificate a budget buys, measured on the same law

`scripts/check_certificate_tightness.py` probes the question a driver asks
before spending an evening on the game: how many stints before the
certificate is worth having? Two probes, three findings. First, the greedy
search stops at the same thirteen setups whatever the budget — once the
stages stop improving, leftover budget goes unspent, so tightness cannot
be bought by raising the budget alone. Second, coverage does not tighten a
global certificate: measuring the far corners reveals where the law is
steepest, one Lipschitz constant per axis must price that region
everywhere, and the pressure constant doubles (0.158 to 0.319 s per psi)
as the corners come in — the certificate loosens while becoming more
honest. The tighter-looking epsilon before coverage was interpolating
near the optimum, which is where the leave-one-out gate looks; the gate
validates interpolation, and the out-of-sample promise stays an
assumption, exactly as ADR-0054 says on the document's face.

The study also caught an estimator defect and fixed it. Full attribution
(ADR-0055) gave every differing axis the whole rise, so one distant pair
inflated every axis it touched. Equal sharing gives each differing axis
the same absolute reach, `rise / |D|`, which meets the bound's safety
condition exactly — the least attribution that still pays for every
measured pair. Mixed-evidence certificates get less conservative;
single-parameter evidence is unchanged, since one differing axis takes
the whole share anyway. `ADR-0057`.

The third finding names the next slice of P7: what tightens a certificate
is region-wise bounds — one constant per region of the grid, the
branch-and-bound shape ADR-0053 already names. The single-region envelope
is the honest floor: valid everywhere, tight nowhere far from the
measurements.

### Changed by this work

- `scripts/check_certificate_tightness.py` is new: the budget probe and
  the coverage ladder on the seeded law, reporting epsilon per evidence
  level and the three findings.
- `src/acautotune/optimization/envelope.py`: the estimator shares each
  pair's rise equally among its differing axes.
- `scripts/check_certificate_chain.py` reports the loose-certificate
  explanation accurately: tightness wants region-wise bounds, not more of
  the same evidence.
- `docs/decisions/ADR-0057-equal-share-attribution.md` records the
  amendment, the study's findings, and the refutation gate's limit.
- `tests/test_optimization_envelope.py`: the equal-share test replaces the
  full-rise one, and the epsilon test derives its expectation from the
  region bound instead of hand arithmetic.

## 2026-11-01 -- the agentic tuning run

The owner set the terms for an agent that tunes the car from his words: the
model comes from his NVIDIA key, with a downgrade chain of four
(step5, deepseek-v4.1-flash, glm5.3-flash, minimax-m3.1-flash) and a raised
error when all four time out; the agent may read every declared parameter,
search and fetch the web, change parameters, start the game, and read the
car's behaviour and lap times back; and it may touch the car only through
the tunnel the program provides, never the program itself.

What was built is `src/acautotune/agent/` (`ADR-0067`). The client walks the
chain on timeouts only — anything else stops at the model that said it —
and the four names are the endpoint's own names for the models the owner
named, pinned in a test. The tunnel is seven tools and nothing else:
`list_parameters`, `get_current_setup`, `set_parameter`,
`launch_session`, `run_stint`, `web_search`, `web_fetch`. Values are
validated against the car's own declaration before they travel the
request-numbered channel (R1, R2); a second change before the stint that
measures the first is refused (R3); the stint is measured exactly as
`diagnose` measures it. The model is never handed a file path or a shell —
the way it cannot modify the program is that nothing in its reach can.
The loop turns until the model writes its report, stops a run that has not
ended after forty turns, and keeps the whole conversation at
`var/agent/<car>__<track>.json`. The entry point is `acautotune agent
--car <car> --track <track> [--launch] [--goal "..."]`.

What is stood in for in the tests: the network (an httpx transport), the
game (a rig answering from a recorded session's slices), and the model (a
scripted client). What is real: the chain's order and refusals, the
tunnel's validation and its gate, the loop, and the measurement of a stint
from the recorded log.

Not done, and said so: the agent proposes and judges its own changes; it
does not extend the rule book, so the symptom set stays as finite as it
was. The agent's run is an engineer with stints, not a certificate over
the setup space.

## 2026-11-01 -- the program drives the stints, the model prescribes

The owner asked for the optimization half and the agent to be one thing: the
program drives a few stints by itself, hands each measurement to the agent,
and the agent improves lap time and driveability; and the agent talks with
him in conversation, turning what he says into changes. `ADR-0068`.

`agent.autotune` is the automatic run. It takes the session, drives the
baseline stint, and then asks for exactly one prescription per stint, giving
the model three turns to land one legal change -- a refused value costs a
turn, not a stint. Each measurement (counted lap times, steady laps,
symptoms, and the change it measures) goes back into the conversation. When
the stints are spent the model writes the report and the run writes
`autotune-result.ini` beside the optimizer's own. A change after the last
measurement is refused rather than obeyed, and a run that cannot read the
car's setup refuses to start rather than spending the budget with nothing to
write at the end.

`agent.conversation.Conversation` is the driver's side of the agent: one
history across his messages, tool calls on the way to words, and no request
that he drive. It is reached by `acautotune chat --agent` and by the page's
chat sidebar with agent mode ticked, which keeps one conversation per car and
track.

`agent --once` is the earlier single-report flow, unchanged. `agent` with no
flag is now the automatic run; `--stints` is the budget and the first stint
of it the baseline.

Checked here: 11 tests for the automatic run and the conversation, 6 for the
two doors into the agent, and the earlier 26 for the chain and the tunnel.
What is stood in for is the model, the network and the game; the tunnel's
validation, the measurement path, the run's control of when a stint happens
and the setup file it leaves are the real ones. The suite is green and ruff
is clean. Nothing here has driven the game: the first live run is the
owner's to make.

### The run hands over the best setup, not the last one

The first version wrote out whatever the car stood in when the budget ran
out, which is the wrong artifact: a model making five changes will usually
make one of them worse, and the file would hand the driver a slower car than
the run had already found.

The run now keeps an incumbent (`ADR-0068`, amendment). After each measured
stint it compares the stint with the best so far by the lap the game
counted, and separates stints the clock cannot tell apart by the number of
symptoms the car reported -- the order `optimize` uses when the clock stops
speaking. A stint that is not better has its change put back through the
channel before the next prescription, by a `restore` that is the program's
own act and does not arm the one-change gate, since the value restored is
one the car was already measured on. The verdict goes back to the model with
the measurement, and the file at the end carries the incumbent's values.
Every stint -- its change, lap times, symptoms, whole setup -- is written to
`var/agent/<car>__<track>-evidence.json` beside the transcript.

Checked: three new tests (a slower change is put back and not handed over, a
faster one is, and the evidence file carries what was measured), and the
earlier run tests updated where they had encoded the old rule. Full suite
green, ruff clean.

### The run checks the machine before it spends the hour

`agent --check` reads the four things a live run needs and starts nothing:
the NVIDIA key in the environment, the endpoint's own model list, the
telemetry bridge installed in the game against the build the tool was
written for, and the car's saved setup. Each is reported with where it is
and what makes it pass; a missing key is reported as a missing key rather
than making the endpoint look unreachable. Reading the model list also
catches one of the four chain names being renamed before the run slides
down the chain for a reason nobody can see.

Run on this machine, it reports the bridge at version 0.12.0 installed and
current, 60 setup values read from `last.ini`, and the key missing -- which
is the one thing the owner has to supply.

## 2026-11-01 -- the first live agent run

The owner said the program could be tested on its own from now on, and that a
real-game test was no longer blocked. The first live run found five things
reading the code would not have found (`ADR-0069`).

The game's own restart request is not taken: the run asked for the session to
start again between stints and the game kept the one it was in. So a stint
now measures the laps that began after it began, and after a change the ones
that began after the change; the session carries on, and the lap in progress
when a change lands is left out. The watcher counts the laps since it started
reading, so a stint that continues a session another run left open does not
count that session's laps as its own.

The session file must not go back while the game is still reading it: a run
that gave it back before the game had read it left the game joining the
owner's multiplayer session and failing its handshake. The file is held for
as long as the game may read it, and a game the program started is closed
before the file goes back.

The chain's models were measured against the owner's NVIDIA endpoint with the
key in the user's own environment block: a real agent turn took deepseek 295
s for one tool call, glm 302 s for no tool call at all, and minimax 76 s for
three. So the budget for a turn is 600 s, a model that did not answer is
asked last rather than never, a reply with neither words nor a tool call is
not an answer, and the key is read from the machine's own settings.

And the mechanism worked, with nobody driving:

```
stint 1 counted 8 laps, best 72.036 s
tool set_parameter({"key": "PRESSURE_LF", "value": 26}) -> ok
  change PRESSURE_LF: 16.0 -> 26.0
stint 2 counted 8 laps, best 72.789 s
  put back: stint 2 is not better than stint 1; PRESSURE_LF is put back to 16.0
```

The agent read the car, researched it, prescribed one change, the change was
applied to the car through the channel, the stint measured it, and the change
was slower -- so it was put back and the model was told why.

The evidence of a run is now written after every stint, not at the end: six
stints is an hour of driving, and a run stopped half way through has still
measured something.

## 2026-11-02 -- the game runs cheap, and a stint measures its own laps

Two more things the live runs found.

**The game is run windowed and cheap, and the owner's display is put back.**
The owner asked for it: in every real run the game runs windowed, at the
lowest quality and the smallest resolution, with the framerate limit as low
as it can go. The settings live in the user's own `cfg/video.ini`, so the
program changes the owner's copy and not the game; the original bytes are
kept in `var/display/video.ini`, written once and never replaced, and the
file is put back byte for byte. Checked on the owner's own file: reduced to
640x360 and windowed, and back byte for byte.

The framerate limit is left alone, and the reason is the owner's own
condition about the car's physics: the bridge writes one row of telemetry
per rendered frame, and the simulation runs at the frame rate, so a run
that measures the car keeps the owner's framerate and says so. A run that
only wants the game to use less may lower it.

**A stint measures the laps it drove.** The watcher counted the game's own
lap number, so a stint that continued a session another run left open
counted that session's laps as its own. The watcher now counts the laps
since it began reading, and the caller tells it which log the session had
before, because that is what the caller knows. A log that comes later is a
session that started again, and its laps are new ones.

**The word that the program is driving stays fresh while the model thinks.**
The word goes stale after a minute in the app in the game, and the app parks
the car when it goes stale -- so a stint that began after the model had
thought for five minutes found the car sitting in the pit box. The word is
now written again from a thread of the tunnel's own, for as long as the
session is held, and the thread is joined when the tunnel closes so that no
write lands after the program says it has stopped.

Checked: the whole suite green, ruff clean, and the display reduction
verified on the owner's own file.


## 2026-11-02 -- requirements R16 and R17: tune by dynamics across every loop, and restore the display after every run

The owner recorded two binding requirements (`R16`, `R17`, `ADR-0070`):

- **R16**: every tuning loop — the rule-book loop, the global optimizer, and
  the agentic run — tunes and judges the car from its dynamics and behaviour
  (corner-phase understeer ratios, per-corner balance, roll share, braking share
  and slip, power rear slip, tyre temperature spread and middle excess, hot
  tyre pressures, ride height, rake, dive, squat, bottoming, damper bands, and
  tyre grip), checking whether a change's predicted dynamic signature was
  confirmed or falsified before falling back to lap time.
- **R17** (and `R8` updated for `cfg/video.ini`): every real run, in testing or
  after deployment, runs the game in windowed mode at minimal resolution and
  quality with a physics-safe framerate limit, and restores the owner's
  `cfg/video.ini` byte for byte when the run ends.


### What changed in the code

- `src/acautotune/agent/tools.py`: `Toolkit._measure` now computes and returns a `dynamics` dictionary on every stint (overall and corner-phase understeer ratios, per-corner balance ratios and speeds, front and rear roll shares, braking load share and declared brake bias, braking front and rear slip, power rear slip, tyre temperature spread and middle excess, hot tyre pressures per wheel, ideal compound pressures per axle, bottoming count, minimum ride heights, mean rake, dive and squat under braking, damper band shares, tyre grip, lateral and braking G, top speed, acceleration, contacts, kerb strikes, and wheel lifts) together with `rule_book` (the causal rule book's prescription and predicted signature for the stint's actionable symptoms). When a stint measures a pending change, `Toolkit.run_stint` checks the change against the reference stint with `verify` and `compare_pace` and returns `behavior_check`.
- `src/acautotune/agent/autotune.py`: `StintRecord.beats` now checks `behavior_against` first, keeping a stint whose predicted dynamic signature was confirmed (or partly confirmed) even when the lap time was slower, and refusing and restoring a stint whose signature was falsified even when a lap was faster. When the behaviour is unclear, steady lap mean, symptom count, distance from neutral balance, and best lap decide in order. `_judge` calls `toolkit.keep_last_stint()` whenever a stint becomes the new incumbent so the next change is verified against that stint's balance and diagnosis.
- `src/acautotune/agent/loop.py`: `SYSTEM` and `AUTOMATIC_RUN` instruct the model to read `dynamics`, `rule_book`, and `behavior_check` and to judge every change by the car's dynamic response before the clock.
- `src/acautotune/optimization/guided.py` and `src/acautotune/cli.py`: `indication_from_plan` reads `before_stored` and `after_stored` from the real `prescribe.Change` object produced by `playbook.plan`; `DiagnosisGuidedPredictor` tracks `from_point` so indications after the first step steer relative to the point just measured; `cmd_optimize` passes the setup at the current point into `_steer_the_search` and looks up `predicted.get(before)` in `judge(before, after)`; `_verify_round` passes the track's named corners into `measure`.
- `src/acautotune/cli.py` and `src/acautotune/web/worker.py`: `_reduce_the_display` is idempotent while active and registers `atexit.register(_give_the_display_back)` when applied; `cmd_drive`, `cmd_tune`, `cmd_sweep`, `_drive_and_measure_again`, and `web/worker.py` reduce the display before launching the game and restore `cfg/video.ini` byte for byte in their `finally:` blocks.

The unit and integration tests in `tests/test_agent_autotune.py`, `tests/test_the_car_s_behaviour_steers_the_search.py`, and `tests/test_the_display_is_reduced_for_a_run.py` cover the new dynamic measurements, behavioural judging in `autotune`, multi-step guided search, and display reduction and byte-for-byte restoration.


## 2026-11-02 -- steady laps, finer-unit adoption, desktop isolation, and live AI conversation

Four refinements were made and verified across the agentic tuning and conversation layers:

1. **Steady laps exclude out-laps and pit stops in `Toolkit._measure`.** `Toolkit._measure` now calls `steady_laps(stint)` (`..diagnosis.pace`), ensuring that `steady_laps_s`, `mean_steady_s`, `best_lap_s`, and `pace_variation` exclude pit out-laps (`game_lap_number == 1`), stopped laps, and post-stop pull-away laps, falling back to `selection` only when `steady` is empty.
2. **Finer-unit parameter adoption in the agent toolkit (`ADR-0064`).** `Toolkit._stored_values()`, `Toolkit._adopted_parameter()`, and `_adopted_spec()` reconcile finer-unit parameter families (such as `CAMBER_LF = -27.0` stored in tenths of a degree against a `-5.0..-0.5` degree declaration) so that `list_parameters()`, `set_parameter()`, `restore()`, and `_rule_book_of()` operate on the adopted legal stored scale.
3. **Session heartbeat lifecycle and desktop isolation.** `autotune()` now guarantees `toolkit._stop_the_heartbeat()` in a `finally:` block so background heartbeat threads do not leak. `screen.py` adds `_ensure_default_desktop()`, enabling `EnumWindows` and window management to find the game on the interactive user desktop even when invoked from an isolated desktop session.
4. **Live conversation verified end-to-end with the real NVIDIA model.** Tested `Conversation` against `minimaxai/minimax-m3.1-flash`: the agent inspected the car parameters via `list_parameters`, read the running setup via `get_current_setup`, analysed front pressure and camber, and conversed with the user as an expert race engineer.


## 2026-11-02 -- web UI: consolidate mechanic chat to pure race engineer agent

The non-agent chat mode, the agent mode checkbox, and the mode descriptions were removed from the web interface, making the mechanic sidebar operate exclusively as an interactive AI race engineer agent that inspects telemetry, diagnoses the car, adjusts setups, and drives stints.

### What changed in the code

- `src/acautotune/web/page.html`: Removed `<input type="checkbox" id="chat-agent">`, the agent checkbox label, the hint text, and the onchange listener. Updated `sendChat()` to send `{message, car, track}` directly without the `agent` flag.
- `src/acautotune/web/server.py`: `/api/chat` validates that `car` and `track` are selected (returning HTTP 400 if either is missing) and immediately invokes `worker.start_agent_chat()`. Removed legacy non-agent chat machinery (`candidates`, `_build_facts()`, `_material_for()`, and `build_candidates()`).
- `src/acautotune/web/worker.py`: Removed unused `start_chat()` and `_answer()` legacy non-agent worker routines.
- `tests/test_the_agent_can_be_reached.py`: Updated `test_the_page_sends_a_message_to_the_agent` and `test_agent_mode_needs_a_car_and_a_track` to verify that all web chat messages route directly to the agent and require car and track.
- `tests/test_the_gui.py`: Updated `test_the_chat_refuses_without_car_and_track` to check HTTP 400 when car and track are missing, and removed obsolete `candidates` handler setup.

All 920 unit and integration tests pass, and `ruff` checks pass cleanly.


## 2026-11-02 -- catalog: load car and track list on startup and align display names (ADR-0071)

The car and track dropdowns in the web user interface previously displayed raw directory names from the game installation (`ks_ferrari_488_gt3`, `ks_barcelona`, `bmw_z4_gt3`, `monza`), resulting in inconsistent `ks_` prefixes, non-alphabetical grouping under "K", and on-demand disk rescans on each request.

### What changed in the code

- `src/acautotune/ac/catalog.py`: Added `Catalog`, `CarEntry`, and `TrackEntry` to read and cache all playable cars and tracks from the game install. Display names and brands are loaded from each item's `ui/ui_car.json` or `ui/ui_track.json`, stripping internal `ks_` prefixes, normalizing track layout names (e.g. `Barcelona GP`, `Brands Hatch GP`), and sorting alphabetically by aligned display name. Added tolerant resolution (`resolve_car`, `resolve_track`) to match canonical IDs, unprefixed IDs, or display names.
- `src/acautotune/web/server.py`: Server startup (`main()`) loads the `Catalog` upfront (taking ~50 ms for 98 cars and 22 tracks). `/api/cars` and `/api/tracks` return the preloaded entries with both canonical `id` and aligned `name`. Handlers resolve input car and track identifiers through `Catalog`.
- `src/acautotune/web/page.html`: Populated car and track select options with `<option value="${id}">${name}</option>`, displaying the clean aligned name while sending the canonical game ID in `select.value`.
- `docs/decisions/ADR-0071-catalog-car-and-track-names-on-startup.md`: Recorded context, architectural decision, and consequences.
- `tests/test_catalog.py` and `tests/test_the_gui.py`: Added unit and integration tests for catalog loading, display name alignment, natural sorting, and identifier resolution.


## 2026-11-02 -- fix: baseline setup synthesis and error propagation in web optimizer

When "Find optimal setup" was clicked in the web user interface, the run failed with `"the global optimizer did not produce a setup"`. Two root causes were identified and resolved:

1. **No fitted setup for unplayed cars:** When optimizing a car for which the driver had not yet saved a setup file on disk (`setups/<car>/generic/last.ini`), `_fitted_setup` returned `None`, halting `cmd_optimize` before the session could start.
2. **Missing `envelope` attribute and swallowed errors in the web worker:** The optimizer accessed `args.envelope` directly without fallback, and `_run_global_optimize` discarded the optimizer's console output upon failure, replacing the real error with a generic message.

### What changed in the code

- `src/acautotune/ac/setups.py`: Added `default_setup(spec: CarSpec) -> SetupValues` to synthesize a 100% legal baseline setup for any playable car from its declaration and tyres file, and expanded `last_setup_path` to search track-specific setup subdirectories.
- `src/acautotune/cli.py`: Updated `_fitted_setup` to fall back to `default_setup(spec)` when no setup file exists on disk and no game is live. Updated `cmd_optimize` to safely check `getattr(args, "envelope", False)`.
- `src/acautotune/web/worker.py`: Provided `envelope=False` in `args = Namespace(...)`, captured console output from `cmd_optimize`, and propagated the real error message to the web state on failure.
- `src/acautotune/agent/tools.py` and `src/acautotune/web/server.py`: Integrated `default_setup` fallback into `get_current_setup` and `_write_profile`.
- `src/acautotune/web/page.html`: Preselected the benchmark car (`BMW Z4 GT3`) and track (`Magione`) on startup if available in the dropdowns.
- `tests/test_setups.py`: Added tests verifying that `default_setup` synthesizes valid and legal baseline parameters across physical and click-index values.


## 2026-11-03 -- fix: skip pre-flight envelope build when optimization evidence does not exist

Clicking "Find optimal setup" in the web UI for a car and track combination without prior optimization evidence produced a red error message in the CLI:
`no evidence file was found at .../var/optimization/<car>__<track>.json; run optimize first or name the evidence with --evidence`.

### Root Cause

`_run_global_optimize` in `src/acautotune/web/worker.py` attempts a pre-flight build of the sensitivity envelope via `_build_the_envelope(paths, car_id, track_id)`. `_build_the_envelope` invoked `cmd_envelope(args)` unconditionally with empty `evidence=()`. `cmd_envelope` checks if `var/optimization/<car>__<track>.json` exists on disk, and when missing, prints an error directly to `cli.console` in red and returns 1. A similar check was missing in `cli.py` (`_envelope_before_the_run`).

### What changed in the code

- `src/acautotune/web/worker.py`: In `_build_the_envelope`, checked whether `var/optimization/{car_id}__{track_id}.json` exists on disk before invoking `cmd_envelope`. If not found, it returns `None` immediately. If present, it specifies `evidence=(str(evidence_file),)` and suppresses CLI console output during the pre-flight build so that envelope validation refusals do not pollute the terminal.
- `src/acautotune/cli.py`: In `_envelope_before_the_run`, checked whether `var/optimization/{car}__{track}.json` exists and whether `getattr(args, "evidence", ())` is non-empty before invoking `cmd_envelope`. If missing, returns `None` immediately. Forwarded `getattr(args, "evidence", ())` into `envelope_args`.
- `tests/test_the_gui.py`: Added `test_build_the_envelope_skips_when_evidence_missing` and `test_envelope_before_the_run_skips_when_evidence_missing` to verify that both pre-flight checks cleanly return `None` when evidence does not exist.


## 2026-11-03 -- fix: desktop-tolerant window discovery for automated stint launch

When "Find optimal setup" was activated, `cmd_optimize` launched Assetto Corsa (`acs.exe`) but timed out after 120 seconds with:
`the game did not come up within 120 seconds: its window did not appear, so the program has nothing to press Drive on`.

### Root Cause

`_ensure_default_desktop()` in `src/acautotune/reference/screen.py` unconditionally forced the calling thread onto desktop `"default"`. When the web worker thread or background process was running on an isolated desktop session, `subprocess.Popen` launched `acs.exe` on that session's desktop. Calling `_ensure_default_desktop()` permanently stranded the thread on `"default"`, preventing `EnumWindows` from seeing `acs.exe`'s window on the current desktop.

### What changed in the code

- `src/acautotune/reference/screen.py`: Added `_scan_windows_desktop_tolerant` which inspects the thread's current desktop first, and only falls back to `"default"` if no matching windows were found. Restores the original desktop handle if neither yields results. Updated `game_windows()`, `windows_of()`, and `visible_windows()` to use this desktop-tolerant scanning.
- `tests/test_the_gui.py`: Added `test_optimize_endpoint_starts_global_search` verifying that `/api/optimize` starts global optimization with the requested car, track, and lap count and updates page state.
- All 54 unit and integration tests across GUI, screen automation, catalog, and agent pass cleanly.


## 2026-11-03 -- fix: car-adaptive crawl speed threshold, error extraction, and game process lifecycle

Clicking "Find optimal setup" launched Assetto Corsa and completed the driving stint, but raised the notification `Optimizer: global search: vehicle prior and adaptive model the owner's display settings are back`, leaving the game stalled on track without producing a setup.

### Root Causes

1. **False "stopped" lap classification**: `RACING_SPEED_KMH` in `src/acautotune/telemetry/features.py` was hardcoded to `60.0 km/h` and `PIT_LAP_SLOW_S` in `src/acautotune/diagnosis/pace.py` was `2.0 s`. Slow road cars (e.g. Abarth 500) negotiate the tightest corners at Magione at ~46 km/h, spending 6.7 seconds below 60 km/h on every racing lap. This caused `steady_laps()` to mark every lap as "stopped", providing 0 steady laps and triggering `UnmeasurableSession: a setup needs at least 4 steady laps; the session provided 0`.
2. **Masked error reason in web worker**: In `src/acautotune/web/worker.py`, `_run_global_optimize` took `lines[-1]` of `capture.getvalue()` on failure. Because `cmd_optimize` restores display settings in `finally:` by printing `"the owner's display settings are back"`, that harmless cleanup message masked the actual error message.
3. **Stalled game left running**: In `src/acautotune/cli.py`, `_close_the_game_this_process_started()` in `finally:` was guarded by `if not _a_session_opened(paths, args):`. When an error aborted the run mid-session, the autopilot was disengaged (`write_drive(False)`), and because `_a_session_opened` was True, the game window was left running with the car stalled on track in a 640x360 window.

### What changed in the code

- `src/acautotune/telemetry/features.py`: Changed `RACING_SPEED_KMH` from `60.0` to `30.0 km/h`. Across all car classes and circuits, normal cornering apex speeds remain above 40 km/h, while actual pit stops, spins, and stalls drop to 0-15 km/h for multiple seconds.
- `src/acautotune/diagnosis/pace.py`: Clarified crawling speed threshold comments and documentation.
- `src/acautotune/agent/autotune.py`: In `StintRecord.beats()`, prevented a stint with fewer steady laps from beating an incumbent on mean lap time when its best lap was slower.
- `src/acautotune/web/worker.py`: Filtered out cleanup messages (`the owner's display settings are back`, `written`, `certificate:`, etc.) when extracting failure reasons, ensuring the actual `optimization stopped:` reason is surfaced.
- `src/acautotune/cli.py`: Called `_close_the_game_this_process_started()` when `_STARTED_THE_GAME` is True upon exiting `cmd_optimize`, ensuring automated runs close the game window they launched and restore machine state cleanly.
- `tests/test_optimization_telemetry.py`: Added `test_road_car_hairpin_laps_are_steady_laps()` verifying road car hairpin cornering laps are recognized as steady laps.
- `tests/test_the_gui.py`: Added `test_global_optimize_error_filtering_ignores_display_cleanup()` verifying error extraction ignores display restoration logs.


## 2026-11-03 -- fix: correct repository root resolution for optimization evidence in web worker

Clicking "Find optimal setup" in the web UI for the Cadillac CT5-V Blackwing completed the optimization and generated the setup, but raised the error:
`[Errno 2] No such file or directory: 'C:\Users\zshha\Documents\SimRacingAutoTune\src\var\optimization\cadillac_ct5v_blackwing_c__magione.json'`.

### Root Cause

`src/acautotune/web/worker.py` used `Path(__file__).resolve().parents[2]` to construct paths into the `var/` directory. Because `worker.py` is nested three levels under `src/` (`src/acautotune/web/worker.py`), `.parents[2]` resolved to `<repo>/src` rather than `<repo>`, pointing paths to `src/var/` instead of `var/`. Consequently, when `_run_global_optimize` completed and attempted to read `evidence_path`, it failed with `FileNotFoundError` even though the optimization succeeded and wrote the setup and evidence to `var/optimization/`.

### What changed in the code

- `src/acautotune/web/worker.py`: Defined `_REPO_ROOT = Path(__file__).resolve().parents[3]`, pointing cleanly to the repository root. Replaced all occurrences of `Path(__file__).resolve().parents[2]` for `var/optimization`, `var/envelopes`, and `var/agent` with `_REPO_ROOT`.
- `tests/test_the_gui.py`: Added `test_global_optimize_reads_evidence_from_repo_root()` verifying that `_run_global_optimize` finds and reads evidence from the true repo root without raising `FileNotFoundError`, and correctly updates page state.
- Simulated end-to-end "find optimal setup" execution, verifying that `autotune-result.ini` and evidence JSON are correctly generated and that page state completes with `stage: done: best_measured` and `error: ""`.


## 2026-11-03 -- fix: WebUI profile synchronization, profile lifecycle, and frontend alignment

When "Find optimal setup" finished in the web UI, the status banner displayed the optimization result (`result 74.956 s ...`), but the newly generated setup profile (`autotune-result.ini`) did not appear in the setup profiles table below.

### Root Causes

1. **Missing profile refresh on run completion**: In `src/acautotune/web/page.html`, `poll()` updated `#run-card` with the optimizer stage and lap count, but never invoked `loadProfiles()` when a run finished. The profile list remained completely static.
2. **Car dropdown reset on reload**: In `page.html` `loadCars()`, the car dropdown was unconditionally reset to `bmw_z4_gt3` on page load. When navigating or reloading after optimizing the Cadillac CT5-V, the car dropdown switched to the BMW, which had no setups in `magione/`, rendering an empty profile table.
3. **Setup visibility restriction**: In `src/acautotune/web/server.py`, `_list_profiles` only queried `setups_root / car / (track or "generic")`. If a track was selected, setups in `setups_root / car / generic/` (including `last.ini` and universal presets) were hidden; if a track directory did not exist yet, the profile list was empty even when generic setups existed.
4. **No-op profile selection**: In `page.html`, `pickProfile` only added a local chat message without showing the setup parameters, highlighting the profile, or applying the setup to the game.
5. **Profile cloning and save misalignment**: In `server.py`, `_write_profile()` defaulted to `generic/last.ini` as the base setup when saving a profile, ignoring `autotune-result.ini` and the track folder. Saving the newly tuned setup saved the un-tuned default instead.
6. **Dead code**: `loadParameters()` in `page.html` referenced a non-existent `parameter` DOM element from legacy non-agent mode.
7. **Chat thinking and synchronization desynchronization**: `poll()` sliced backend messages based on the DOM children count of `#chat-log`, causing local messages to throw off the message index and swallow mechanic replies. Backend thinking state was not rendered.

### What changed in the code

- `src/acautotune/web/server.py`:
  - `_list_profiles()`: Aggregates setups from both track-specific and generic directories. Tags profiles as `optimal` (`autotune-result.ini`), `active` (`last.ini`), `track`, or `generic`, with ISO modified timestamps, sorting optimal setups to the top.
  - `_write_profile()`: Intelligently falls back through candidates (`autotune-result.ini` -> `last.ini` -> default setup) and respects `source_profile` / `values` so saving "current as profile" correctly clones the optimal setup.
  - Added `POST /api/profile/apply`: Reads the specified profile and writes it as `last.ini` in the track and generic setups folders, so Assetto Corsa immediately loads the setup on launch or track entry.
  - `_delete_profile()`: Accepts `folder` to delete profiles in either track or generic folders while preventing deletion of protected `last.ini`.
- `src/acautotune/web/page.html`:
  - Automatically calls `loadProfiles()` when a background run completes (`wasRunning && !s.run.running`).
  - Persists car and track selections in `localStorage` across page reloads.
  - Added full setup inspector panel: clicking any profile row or "Inspect" button displays its parameter values and allows one-click "Apply to Game".
  - Tags profiles with clear colored badges (`Optimal`, `Active`, `Track`, `Generic`).
  - Disables the "Find optimal setup" button while a run is in progress and shows loading text.
  - Decoupled mechanic chat syncing from DOM child counts, added thinking indicator bubble, and disabled send button while the mechanic model is processing.
  - Removed dead `loadParameters()` and non-existent element references.
- `tests/test_the_gui.py`:
  - Added `test_list_profiles_combines_track_and_generic_with_tags` verifying track and generic setups are unified with tags and values.
  - Added `test_profile_apply_writes_last_ini` verifying `/api/profile/apply` writes to `last.ini`.
  - Added `test_save_profile_uses_optimal_setup_as_base` verifying saving current profile without explicit values captures `autotune-result.ini`.
  - All 18 GUI tests pass cleanly.


## 2026-11-03 -- feat: Strict boundaries and validation for auxiliary parameters (ABS, TC, TYRES, FUEL, Gears)

### Landed

- **Car-declared boundaries for electronics and auxiliary controls**:
  - Implemented `car_all_parameters` in `src/acautotune/ac/cars.py` to extract exact car-declared boundaries for electronic controls (`ABS`, `TRACTION_CONTROL`), compound selection (`TYRES`), fuel tank limits (`FUEL`), brake power (`BRAKE_POWER_MULT`), engine limiter (`ENGINE_LIMITER`), and transmission ratios (`INTERNAL_GEAR_*`, `FINAL_RATIO`).
  - `ABS` and `TRACTION_CONTROL` read directly from `electronics.ini` and their respective curve lookup tables (`.lut`), resolving exact level counts (e.g. 0..1 binary for Cadillac, 0..11 discrete levels for BMW Z4 GT3).
- **Frontend protection against negative or out-of-bound values**:
  - In `src/acautotune/web/page.html`, added a non-negative floor (`min: 0`) for all non-angle adjustments, preventing steppers or typed inputs from ever reaching negative values.
  - When reaching minimum (e.g. `ABS = 0`), the decrement button `[-]` is disabled.
  - Typing a number below minimum or outside legal clicks automatically snaps to the nearest legal bound on blur/input.
  - Added an `ELECTRONICS` tab in the inspector tab bar to group electronic adjustments cleanly.
- **Backend enforcement**:
  - Upgraded `/api/parameters` in `src/acautotune/web/server.py` to use `car_all_parameters`.
  - Added strict validation in `_write_profile` and `_apply_profile` refusing negative values or out-of-range click indices with HTTP 400.
- **Startup pre-reading of parameter boundaries**:
  - In `src/acautotune/web/server.py`, added `preload_all_car_boundaries` and `get_car_boundaries`. At server startup (`load_catalog`), the server pre-reads and caches the possible range of parameters for all cars in the catalog into an indexed boundary table (`_CAR_BOUNDARIES`).
  - In `src/acautotune/web/page.html`, right at startup (`loadCars`), parameter boundaries are loaded for the active car and pre-cached across the catalog (`allCarsParametersCache`), setting strict bounds (`min`, `max`, `step`, discrete click intervals) on every interactive widget.
  - Number inputs immediately clamp to `[minBound, maxBound]` on direct typing and blur, and steppers disable when at boundaries.
  - Added `test_car_parameter_boundaries_preloaded_at_startup` in `tests/test_the_gui.py`. All 29 GUI tests pass cleanly.


## 2026-11-03 -- fix: Resolve stall at menu screen during automated stint launch

### Root Causes

1. **Premature pit guard in `releaseTheCar` (`lua/ACAutoTune/ACAutoTune.lua`)**:
   `releaseTheCar` contained `if car.isInPit ~= true then stillSince = 0.0; return end`. In Assetto Corsa, `car.isInPit` only becomes true if the car is inside an active pit-stop trigger box. On tracks such as Mugello (or spawn points along pitlane walls), `car.isInPit` evaluates to `false` even while the car is parked in the pitlane at session startup. As proven by `custom_shaders_patch.log`:
   `ACAutoTune: car 0 ai true user false pit false speed 0.0 gear 0 autopilot true`
   Every second `stillSince` was reset to 0.0, completely preventing `ac.tryToStart(true)` from being called.
2. **Missing menu drive trigger in `drive_the_laps` (`src/acautotune/reference/session.py`)**:
   In `drive_the_laps`, if the car failed to move (`moved == False`), the watcher simply waited up to 180 seconds (`FIRST_LAP_TIMEOUT_S`) before raising `DriveError`, without calling `press_drive()`.
3. **Bypass of `press_drive()` in `_wait_for_the_session` (`src/acautotune/cli.py`)**:
   `_wait_for_the_session` assumed that CSP publishing `public_state(index)` meant a session was already active on track. However, CSP publishes `public_state(index)` even while the session is paused at the in-game pit menu. As a result, `press_drive()` was never invoked.

### Changes Landed

- **`lua/ACAutoTune/ACAutoTune.lua`**:
  - Removed the `car.isInPit ~= true` requirement from `releaseTheCar`. Any stationary car at session launch (`speedKmh <= 1.0` for 3.0 seconds) triggers `ac.tryToStart(true)` to dismiss the pit menu.
  - Added retry logic: if `startPressed` was set but the car remains stationary after `PIT_START_WAIT_S + 5.0` seconds, `startPressed` resets and retries.
  - Added `car.isInPitlane` to telemetry logging in `apply()`.
- **`src/acautotune/reference/session.py`**:
  - Added optional `on_menu: object | None = None` callback to `drive_the_laps`.
  - When `not moved` and `now - started > 5.0` seconds, `drive_the_laps` automatically invokes `on_menu()` up to 3 times (spaced 8 seconds apart) to drive the pit menu and press Drive.
- **`src/acautotune/reference/rig.py`**:
  - Bound `on_menu=press_drive` into the `the_game(index)` rig's drive delegate, ensuring all optimizer stints automatically dismiss the menu if stationary.
- **`src/acautotune/cli.py`**:
  - Passed `on_menu=press_drive` to `drive_the_laps` in `cmd_drive`.
- **`tests/test_session.py`**:
  - Added `test_drive_the_laps_drives_menu_when_car_has_not_moved`, verifying that a stationary car invokes `on_menu()`.
  - All 69 session/screen tests and all 29 GUI tests pass cleanly.

## 2026-11-03 -- fix: Resolve session restart timeout between optimization stints

### Root Causes

1. **Unnecessary session restart wait**:
   Assetto Corsa with Content Manager / CSP does not create a new session or new telemetry CSV file when continuing stints during a running session; the car remains active on track and appends telemetry rows to the ongoing session log file.
   However, `cmd_optimize` in `src/acautotune/cli.py` called `rig.restart()` and invoked `rig.drive(...)` with default `restart_expected=True`.
   In `drive_the_laps` (`src/acautotune/reference/session.py`), `if restart_expected and previous_log is not None and watcher.path == previous_log:` waited up to 120 seconds (`SESSION_RESTART_TIMEOUT_S`) for a new CSV file to appear. Because the game kept the existing session file, it timed out with:
   `DriveError: the session did not start again: the game kept the session it was in, so the laps of this round are not there to be counted`.

2. **JSON serialization error during evidence export**:
   `on_step` callback was passed inside `metadata`, causing `_write_evidence` and `_evidence` to fail with `TypeError: Object of type function is not JSON serializable` when serializing `metadata` to `var/optimization/*.json`.

### Changes Landed

- **`src/acautotune/cli.py`**:
  - Removed `rig.restart()` between stints in `cmd_optimize`.
  - Passed `restart_expected=False` to `rig.drive(...)`.
  - Sliced `analysis.laps` by `[-len(report.laps):]` so metrics and behaviour are evaluated only on the laps driven for that specific stint.
  - Passed `on_step` as an explicit parameter to `optimize(...)`.
- **`src/acautotune/optimization/run.py`**:
  - Added `on_step: Callable[[int, Measurement, Measurement], None] | None = None` parameter to `optimize(...)`.
  - Added `_clean_metadata` to exclude callables from serialized JSON evidence documents.
- **`src/acautotune/web/worker.py`**:
  - In `_optimize`, removed redundant `session_control.restart()`, passed `restart_expected=False` to `rig.drive(...)`, and sliced `timed` to the current stint's valid laps.
  - In `_run_global_optimize`, copied `autotune-result.ini` to the active starting profile on each step.
- **`tests/test_optimize_stints.py`**:
  - Added end-to-end test verifying multi-stint `cmd_optimize` execution with ongoing session continuation (`restart_expected=False` and 0 restarts).

## 2026-11-03 -- fix: Resolve baseline reporting gap and live stint lap tracking in optimizer

### Root Causes

1. **Baseline omitted from `on_measured` callback in `StructuredOptimizer`**:
   `StructuredOptimizer.run` evaluated `baseline = evaluate(self.space.baseline)` but only called `self.on_measured(measured)` inside the subsequent proposal loop. Consequently, when Stint 1 (the baseline) completed:
   - `remember(baseline)` was never called.
   - `seen` remained empty during Stint 2.
   - `on_step` was never triggered for Stint 1, leaving the Web UI's step counter frozen at `0`.
   - No setup or evidence was recorded for Stint 1 if the run was interrupted during Stint 2.

2. **Missing live lap progress and stint context during driving**:
   In `drive_the_laps` and `Rig.drive`, lap completion (`watcher.laps`) was not reported to any callback, and `state.run.counted` in `cmd_optimize` was never updated.
   Because stints continue within the running session without restarting CSP (avoiding session restart timeouts), Stint 2 was driving laps 9-16. But with the Web UI frozen at `0 / 8 laps` on step 0, seeing the game on cumulative lap 13 appeared as if Stint 1 was stuck in an endless loop.

### Changes Landed

- **`src/acautotune/optimization/optimizer.py`**:
  - Invoked `self.on_measured(baseline)` immediately after baseline evaluation, recording baseline evidence, updating `autotune-result.ini`, advancing the step counter, and refreshing the active profile.
- **`src/acautotune/reference/session.py` & `src/acautotune/reference/rig.py`**:
  - Added `on_lap` callback parameter to `drive_the_laps` and `Rig.drive`, invoked whenever a new lap is recorded with `(counted, laps, watcher.count)`.
- **`src/acautotune/cli.py`**:
  - Added `stint_index` and informative stint labels (`Stint 1 (baseline)`, `Stint 2 (parameter=value)`).
  - Passed `_on_lap` to `rig.drive`, updating lap counts and status stage text (`Stint N (...): lap X of Y (session lap Z)`).
- **`src/acautotune/web/worker.py`**:
  - Handled `kind == "lap"` events to update `state.run.counted` and `state.run.laps` live.
  - Reset `state.run.counted = 0` on `"step"` events.
- **`tests/test_optimize_stints.py` & `tests/test_the_gui.py`**:
  - Updated `test_optimize_stints.py` to assert live lap events and step events across stints.
  - Added `test_run_global_optimize_end_to_end` in `tests/test_the_gui.py` verifying full end-to-end optimal setup search execution, profile synchronization, evidence generation, and state transitions.

## 2026-11-04 -- feat: Allow multi-parameter changes per experiment

### Root Causes

1. **`SessionEvaluator` single-change gate**:
   `SessionEvaluator.__call__` called `space.single_change(self.physical_point, point)` and raised `SearchSpaceError("a live evaluator may apply only one setup parameter per stint")` if more than one parameter changed.
2. **`cmd_optimize` single-change assumption**:
   In `cmd_optimize`, `apply(point)` called `space.single_change(physical, point)` which only allowed applying one parameter per stint, and `drive(point)` called `space.single_change(space.baseline, point)` to generate the status label. As soon as the search improved a parameter and moved `current`, subsequent proposals differed from `space.baseline` by two or more parameters, crashing with `SearchSpaceError: one experiment must change exactly one declared parameter`.

### Changes Landed

- **`docs/decisions/ADR-0072-allow-multi-parameter-changes-per-experiment.md`**:
  - Documented context, decision, and consequences for allowing experiments to change more than one parameter.
- **`src/acautotune/optimization/search.py`**:
  - Added `SearchSpace.changes(before, after) -> tuple[SingleChange, ...]` returning all parameter differences.
  - Delegated `single_change` to `changes`, raising `SearchSpaceError` when called directly on non-unitary transitions for backwards compatibility.
- **`src/acautotune/optimization/session.py`**:
  - Removed single-parameter restriction from `SessionEvaluator.__call__`. If `point != self.physical_point`, it calls `apply_setup(point)` and updates `physical_point` directly.
- **`src/acautotune/cli.py`**:
  - In `apply(point)`, iterated over all changes returned by `space.changes(physical, point)` to apply every modified parameter (and grouped members) sequentially via `rig.ask`.
  - In `drive(point)`, formatted stint labels using all changed parameters rather than calling `space.single_change(space.baseline, point)`.
- **`tests/test_optimization_session.py` & `tests/test_optimize_stints.py`**:
  - Updated `test_session_evaluator_allows_multi_parameter_changes` to verify multi-parameter setup evaluations.
  - Added `test_cmd_optimize_supports_multi_parameter_domain_without_single_change_error` verifying multi-parameter search domains without single-change errors.

## 2026-11-04 -- feat: Disallow auto-tuning to change tyre compound

### Context and Rationale

- Softer tyre compounds have higher friction coefficients and produce faster lap times on fresh rubber. An automated tuning loop allowed to alter tyre compound will always migrate towards the softest compound, regardless of stint length, ambient track temperature, or race regulations.
- Tyre compound is an operational scenario decision (prescribed by race strategy, stint length, temperature, and sporting regulations), not a chassis setup parameter.
- Auto-tuning should optimize the car's dynamic balance, suspension, alignment, and tyre pressures for the specific compound chosen for the scenario, rather than trivializing lap-time improvements by swapping compounds.

### Changes Landed

- **`docs/decisions/ADR-0073-disallow-auto-tuning-tyre-compound.md`**:
  - Recorded architecture decision disallowing automated changes to tyre compound while preserving manual compound selection.
- **`src/acautotune/optimization/search.py`**:
  - In `SearchSpace.from_car`, excluded `TYRES` and keys containing `COMPOUND` from axes. If explicitly requested via `keys`, raised `SearchSpaceError` explaining that compound selection belongs to the session scenario.
  - Because `SearchSpace.setup_for` applies changes relative to `baseline_setup`, the driver's chosen tyre compound in their profile is preserved throughout optimization.
- **`src/acautotune/web/worker.py`**:
  - In `_first_stage_domain`, filtered out tyre compound keys from candidate search domain parameters.
- **`src/acautotune/cli.py`**:
  - In `cmd_sweep`, refused sweeping `TYRES` or compound keys with an explanation.
- **`src/acautotune/agent/tools.py`**:
  - In `Toolkit.set_parameter` and `Toolkit.restore`, refused modifying `TYRES` or compound keys.
- **`src/acautotune/web/server.py` & `src/acautotune/web/page.html`**:
  - In `_list_parameters`, included `compound_names` from `spec.compounds` for the `TYRES` parameter.
  - In `page.html`, displayed compound names in `getPhysicalReadout` and compound lists in `getRangeReadout`.
- **`tests/test_search.py`**:
  - Added `test_search_space_disallows_tyre_compound` verifying `SearchSpaceError` when requested explicitly, and exclusion from search axes when building whole-car spaces.

## 2026-11-04 -- feat: Disallow auto-tuning to modify ABS and Traction Control

### Context and Rationale

- Anti-lock braking (`ABS`) and traction control (`TC` / `TRACTION_CONTROL`) are electronic driver aids rather than vehicle chassis dynamics parameters.
- They modulate pedal and throttle actuator inputs to prevent lockups and wheelspin according to driver preference, experience, and sporting regulations, but do not configure mechanical or aerodynamic vehicle balance (spring rates, ride heights, roll stiffness, alignment, damping, aero rake).
- Auto-tuning should focus purely on mechanical and aerodynamic setup optimisation for the car, leaving electronic driver aids to driver preference.

### Changes Landed

- **`docs/decisions/ADR-0074-disallow-auto-tuning-abs-and-traction-control.md`**:
  - Documented decision and rationale for excluding electronic driver aids from auto-tune while retaining manual control in user profiles.
- **`src/acautotune/optimization/search.py`**:
  - In `SearchSpace.from_car`, excluded `ABS`, `TC`, and `TRACTION_CONTROL` parameters from search axes. If requested explicitly via `keys`, raised `SearchSpaceError` stating that driver aids belong to driver preference and are less related to chassis dynamics.
  - As `setup_for` derives candidates from `baseline_setup`, the driver's chosen ABS and TC values are preserved byte-for-byte in the tuned setup.
- **`src/acautotune/web/worker.py`**:
  - In `_first_stage_domain`, excluded `ABS` and `TRACTION_CONTROL` from candidate search domain parameters.
- **`src/acautotune/cli.py`**:
  - In `cmd_sweep`, refused sweeps targeting `ABS`, `TC`, or `TRACTION_CONTROL`.
- **`src/acautotune/agent/tools.py`**:
  - In `Toolkit.set_parameter` and `Toolkit.restore`, refused requests to modify `ABS`, `TC`, or `TRACTION_CONTROL`.
- **`tests/test_search.py`, `tests/test_sweep.py`, `tests/test_agent.py`**:
  - Added test coverage ensuring search space, sweeps, and agent toolkit refuse ABS and TC adjustments and exclude them from search axes.

## 2026-11-04 -- feat: Default stint length to 4 laps and 3 steady laps

### Context and Rationale

- Running 8 laps per evaluation required 10–12 minutes per stint, slowing down parameter exploration.
- Reducing default stint length to 4 laps accelerates the search loop by ~50%.
- A 4-lap stint starting from the pits yields 3 steady flying laps after pit exit (`game_lap_number != 1`), which satisfies sample variance and standard error requirements for statistical pace comparisons.

### Changes Landed

- **`docs/decisions/ADR-0075-default-stint-length-four-laps.md`**:
  - Documented decision to use 4-lap default stints and 3 steady racing laps threshold.
- **`src/acautotune/optimization/telemetry.py`**:
  - Updated `MIN_STEADY_LAPS = 3` so 4-lap stints provide sufficient evidence.
- **`src/acautotune/cli.py`**:
  - Updated `MIN_LAPS_ASKED_FOR = 3`, `LEAST_LAPS_PER_STINT = 4`, and `--laps` CLI default to 4 in `cmd_optimize`.
- **`src/acautotune/web/worker.py` & `src/acautotune/web/page.html`**:
  - Updated default stint length to 4 laps in web worker, API dispatch payload, and UI indicator.
- **`src/acautotune/agent/tools.py`**:
  - Updated default stint laps in `Toolkit` to 4.

## 2026-11-04 -- feat: Hybrid Multi-Pass Optimization Architecture with Physical State Gating

### Context and Rationale

- Single-pass staged optimization (`stages: 1 -> 2 -> 3 -> 4 -> 5`) cannot resolve cross-stage physical couplings (e.g., changes to spring stiffness and ride height in Stage 2 alter dynamic chassis roll, which shifts optimal tyre camber and cold-to-hot pressure equilibrium in Stages 1 and 3).
- Per ADR-0076, a 3-layer hybrid architecture was designed:
  1. Multi-Pass Cyclic Outer Loop (`max_passes: int = 2` by default) that re-evaluates contact patch stages (Stage 1: pressures, Stage 3: alignment) on the incumbent platform achieved after Pass 1. Early-exits if no improvement is found.
  2. Physical Telemetry Target Gating in `judge(before, after)` enforcing Rule R16 (dynamics over stopwatch): rejects proposals that induce severe bottoming/platform collapse (`now.bottoming_events > was.bottoming_events + 2`) or tyre crown overheating (`now.tyre_temperature_middle_excess > was.tyre_temperature_middle_excess + 4.0`), regardless of whether a lucky lap showed a lower lap time.
  3. Bayesian Residual Surrogate retaining cross-parameter observations across passes to learn coupling effects without modifying the prior vehicle model.
- Rule R7 ("The LLM interprets and narrates. It does not choose numbers") strictly keeps the LLM out of the numerical parameter exploration loop; the LLM remains strictly in narrative and diagnostic reporting.

### Changes Landed

- **`docs/decisions/ADR-0076-hybrid-multi-pass-optimization-architecture.md`**:
  - Documented the 3-layer hybrid architecture decision, context, and consequences.
- **`src/acautotune/optimization/optimizer.py`**:
  - Added `max_passes: int = 1` (default 1 for backward compatibility) to `StructuredOptimizer.__init__` with validation (`max_passes >= 1`).
  - Implemented outer cyclic pass loop (`for pass_index in range(1, self.max_passes + 1):`) in `run()`. Pass 1 iterates all declared stages; Pass 2 re-evaluates coupled contact patch stages 1 and 3 from the incumbent. Early break if no improvement occurs.
- **`src/acautotune/optimization/run.py`**:
  - Added `max_passes: int = 2` to `optimize()`, forwarding to `StructuredOptimizer`.
- **`src/acautotune/cli.py`**:
  - Added `--passes` (default 2) CLI argument to the `optimize` subcommand.
  - Forwarded `max_passes=getattr(args, "passes", 2)` in `cmd_optimize`.
  - In `judge(before, after)`, implemented physical state target validation checks for chassis bottoming and tyre crown middle excess overheating before falling back to rule signatures and lap time.
- **`tests/test_optimizer.py` & `tests/test_optimization_run.py`**:
  - Added test verifying cyclic multi-pass optimization resolves cross-parameter coupling ($x_{\text{spring}} \times x_{\text{pressure}}$) to reach the coupled global optimum where single-pass search stalled.
  - Added test verifying physical dynamic judge rejection overrides an objectively faster lap time and preserves the incumbent setup.
  - Added end-to-end test verifying `optimize()` cyclic multi-pass execution and artifact generation.

## 2026-11-04 -- feat: Parallel Track Layouts in Web UI and Catalog

### Context and Rationale

- In Assetto Corsa, many tracks feature multiple distinct layouts (e.g. Silverstone GP, International, National; Nürburgring GP, Sprint; Nordschleife Tourist, Endurance; Vallelunga Classic, Club, Extended).
- Previously, `_load_tracks()` collapsed all layouts of a track into a single entry with the primary layout name, hiding all other layouts from the Web UI dropbar.
- Per ADR-0077, all declared layouts of each track are now discovered and exposed in parallel in `catalog.tracks` and the Web UI `<select id="track">` dropdown.

### Changes Landed

- **`docs/decisions/ADR-0077-parallel-track-layouts-in-web-catalog.md`**:
  - Documented decision and design for parallel track layout discovery and integration.
- **`src/acautotune/ac/catalog.py`**:
  - Updated `TrackEntry` with `track_id` and `layout_id`.
  - In `_load_tracks()`, iterated over `list_layouts(install_root, track_id)` to load every layout with its canonical ID `f"{track_id}/{layout_id}"` and specific layout name from `content/tracks/<track_id>/ui/<layout_id>/ui_track.json`.
  - In `Catalog.load()`, indexed entries in `tracks_by_id` by canonical ID (`f"{track_id}/{layout_id}"`), hyphenated ID (`f"{track_id}-{layout_id}"`), and bare `track_id` (pointing to the primary layout).
  - Updated `resolve_track()` to resolve to canonical IDs.
- **`src/acautotune/web/server.py`**:
  - Added `_parse_track()` helper to parse any track reference into `(track_id, layout_id)`.
  - Updated `/api/profiles`, `/api/optimize`, `/api/chat`, `/api/profile/apply`, and `/api/profile/delete` to resolve setups under `paths.setups_root / car / track_id` and forward `layout_id` to worker execution.
- **`src/acautotune/web/worker.py`**:
  - Updated `start_global_optimize`, `start_sweep`, and `start_agent_chat` to accept and propagate `layout_id`.
  - Passed `layout=layout_id` to `cmd_optimize` and `read_track(..., layout_id)` so sessions launch into the exact layout and telemetry reads the layout-specific racing line and corners.
- **`src/acautotune/agent/tools.py`**:
  - Added `layout_id: str = ""` to `Toolkit` and updated `_corners` to read the layout-specific track data.
- **`src/acautotune/web/page.html`**:
  - Updated selection restore to match by `t.id` or fallback to `t.track`.
- **`tests/test_catalog.py`**:
  - Added unit test `test_catalog_lists_all_track_layouts_in_parallel` verifying multi-layout discovery and resolution.

















---

## 2026-11-04 — Fix fuel parameter and unbind tyre pressures

### Context

- Fuel (`FUEL`) is a session strategy and stint length parameter. Allowing automated search to optimize fuel load trivializes search by simply draining mass, violating Rule R16 (dynamics over scoreboard).
- Track corners are often biased to the left or right, creating asymmetric tyre heating and lateral workloads. Achieving optimal hot tyre pressures across all four corners requires unbinding tyre pressures so left and right cold pressures can be tuned independently.
- Per ADR-0078, `FUEL` is fixed and excluded from auto-tuning, and Stage 1 tyre pressures are decoupled across axles.

### Changes Landed

- **`docs/decisions/ADR-0078-fix-fuel-and-unbind-tyre-pressures.md`**:
  - Documented decision to fix fuel level as strategy parameter and decouple tyre pressures per corner.
- **`src/acautotune/optimization/search.py`**:
  - Added disallowed check for `FUEL` in `SearchSpace.from_car` and `_is_disallowed`.
  - Removed Stage 1 (pressures) from `coupled_stages` (`coupled_stages = frozenset({2, 4})`), leaving `PRESSURE_LF`, `PRESSURE_RF`, `PRESSURE_LR`, and `PRESSURE_RR` as independent per-corner axes.
- **`src/acautotune/cli.py`**:
  - Refused `key == "FUEL"` in `cmd_sweep` with error code 2 and user message.
  - Excluded parameters starting with `PRESSURE_` from axle sibling mirroring during sweeps.
- **`src/acautotune/web/worker.py`**:
  - Filtered `FUEL` from candidate parameters in `_is_disallowed`.
  - Excluded `PRESSURE_` parameters from axle sibling mirroring in worker `_optimize`.
- **`src/acautotune/agent/tools.py`**:
  - Fixed field order in `Toolkit` dataclass so non-default fields precede defaulted fields.
  - Refused `FUEL` modifications in `Toolkit.set_parameter` and `Toolkit.restore`.
- **`tests/test_search.py`**:
  - Added `test_search_space_disallows_fuel`.
  - Added `test_search_space_unbinds_left_and_right_tyres`.
- **`tests/test_sweep.py`**:
  - Added `test_cmd_sweep_refuses_fuel`.
- **`tests/test_agent.py`**:
  - Added `test_fuel_changes_are_refused`.

---

## 2026-11-05 — Mechanic session reset and cross-car/track awareness

### Context

- Users needed a way in the Web UI sidebar to reset the mechanic agent session, remove persisted conversation history for the selected car and track, and restart cleanly.
- When conversing with the mechanic agent, the agent needs awareness of other cars and tracks in the game installation to compare baseline parameters, suspension geometries, and saved setup profiles.
- However, live game interactions (launching sessions, driving test stints, and adjusting in-game parameters) must be strictly confined to the currently active car and track session to avoid invalid game commands or session conflicts.

### Changes Landed

- **Web UI Session Reset**:
  - Added a "Reset" button in `.chat-head` of the Web UI sidebar in [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html).
  - Implemented `POST /api/chat/reset` in [server.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/server.py).
  - Added `reset_agent_chat` in [worker.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/worker.py) to discard in-memory conversation state, close active toolkits, remove persisted JSON transcripts (`var/agent/web__<car>__<track_tag>.json`), and reset the UI chat log.
- **Cross-Car and Track Inspection Tools**:
  - Added `list_cars()` and `list_tracks()` tools to [Toolkit](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/tools.py) to discover content in the game installation.
  - Added `list_setups(car, track)` to list saved profiles on disk for any car and track.
  - Enhanced `list_parameters(car=None)` and `get_current_setup(car=None, track=None, profile=None)` to inspect and adapt parameter ranges and setups across cars.
- **Session Protection and Execution Restriction**:
  - Enforced strict active car/track guards on `launch_session`, `run_stint`, `set_parameter`, and `restore` in [Toolkit](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/tools.py), refusing live session actions or adjustments targeted at any car or track other than the active session.
  - Updated agent prompt in [conversation.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/conversation.py) and tool function schemas to clarify cross-car reading vs active-session live test restrictions.
- **Tests**:
  - Added `test_toolkit_cross_car_and_track_reading_and_restriction` in [test_agent.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_agent.py).
  - Added `test_chat_reset_endpoint` in [test_the_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_gui.py).

---

## 2026-11-05 — Active car/track prompt context, optimal setup detection, and model badge

### Context

- The mechanics agent did not previously receive the current car and track name in its system prompt, causing it to hallucinate or query unrelated car IDs (such as `bmw_m3_e30_grpa`).
- When inquiring about current setups, the agent needs to know whether the setup found is the program-obtained optimal setup (`autotune-result.ini`).
- The agent also needs single-call tools to list both cars and tracks (`list_cars_and_tracks`), and retrieve setups by specifying car and track names/IDs (`get_setup_for_car_and_track`), with fuzzy catalog resolution.
- The user requested that the sidebar inform which model is used as the agent backend.

### Changes Landed

- **Prompt Context**:
  - In [conversation.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/conversation.py), implemented `make_conversation_prompt` which dynamically injects the active car name and ID, the active track name, ID, and layout, and the full active car setup (values, source, and program optimal indicator) into `CURRENT ACTIVE SESSION:` in the system prompt.
  - In `Conversation.say`, refreshed the system prompt before each turn so changes made during the session immediately update the agent's context.
- **Unified Car and Track Discovery**:
  - Added `list_cars_and_tracks()` in [tools.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/tools.py), returning active session details, all cars, and all tracks in one call.
- **Setup Inspection and Optimal Detection**:
  - Added `get_setup_for_car_and_track(car, track, profile=None)` and enhanced `get_current_setup()` in [tools.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/tools.py) to resolve human-readable names via `Catalog.resolve_car` and `Catalog.resolve_track` (with normalized punctuation matching in [catalog.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/ac/catalog.py)).
  - Evaluated whether the returned setup matches `autotune-result.ini`, returning `"is_optimal_setup": bool` and `"optimal_setup_available": bool`.
- **Sidebar Backend Model Display**:
  - In [server.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/server.py), updated `/api/chat/history` to return `model` and `chain`.
  - In [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html), added `#chat-model-badge` in `.chat-head` displaying the active backend model.
- **Tests**:
  - Added `test_conversation_prompt_identifies_active_car_and_track`, `test_toolkit_list_cars_and_tracks`, and `test_toolkit_get_setup_for_car_and_track_with_optimal_detection` in [test_agent.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_agent.py).
  - Added `test_chat_history_includes_model_info` in [test_the_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_gui.py).




---

## 2026-11-05 — Switch default backend model to google/gemma-4-31b-it and abolish downgrade chain

### Context

- The multi-model downgrade chain (`stepfun-ai/step-5-preview`, `deepseek-ai/deepseek-v4.1-flash`, `z-ai/glm-5.3-flash`, `minimaxai/minimax-m3.1-flash`) was continuously timing out or hanging, causing turns to take minutes across probe and fallback stages.
- The user requested abolishing the downgrade chain and switching to `google/gemma-4-31b-it` on NVIDIA NIM (`https://build.nvidia.com/google/gemma-4-31b-it`).

### Changes Landed

- **ADR-0079**:
  - Documented decision to abolish the downgrade chain and use `google/gemma-4-31b-it` as the single default model in [ADR-0079-abolish-downgrade-chain-use-gemma-4-31b-it.md](file:///c:/Users/zshha/Documents/SimRacingAutoTune/docs/decisions/ADR-0079-abolish-downgrade-chain-use-gemma-4-31b-it.md).
- **Default Model and Fast Execution**:
  - In [client.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/client.py), set `DEFAULT_MODEL = "google/gemma-4-31b-it"` and `DEFAULT_CHAIN = (DEFAULT_MODEL,)`.
  - Updated `NvidiaClient.complete` to bypass the `_choose_a_model` probe round when only a single model is configured (`len(self._chain) <= 1`), eliminating probe overhead and failing fast on real errors rather than cascading through slow fallback chains.
- **Preflight and Tests**:
  - Updated [test_agent.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_agent.py) to assert `DEFAULT_CHAIN == ("google/gemma-4-31b-it",)` and account for probe bypass in single-model client tests.
  - Verified live endpoint completion and tool calling against NVIDIA NIM's `google/gemma-4-31b-it`, completing turns in 6–7 seconds.


---

## 2026-11-06 — NVIDIA NIM text-to-text benchmark and stream output enablement

### Context

- The user requested testing all text-to-text models on NVIDIA NIM APIs to determine which can stably respond within 90 seconds, and enabling stream output if possible.

### Changes Landed

- **Full NIM Model Benchmark**:
  - Benchmarked all 84 models exposed by `GET https://integrate.api.nvidia.com/v1/models` using streaming completions (`stream: True`) and a 90.0-second timeout.
  - Saved raw run artifacts in `var/nim_benchmark_full.json` and documented results in [ADR-0080-nvidia-nim-model-benchmark-and-streaming-output.md](file:///c:/Users/zshha/Documents/SimRacingAutoTune/docs/decisions/ADR-0080-nvidia-nim-model-benchmark-and-streaming-output.md).
  - Identified 17 stably responding models (< 90s across consecutive passes), of which 9 support structured tool calling (`google/gemma-4-31b-it`, `nvidia/nemotron-3.5-bolt-e4b`, `google/diffusiongemma-26b-a4b-it`, `poolside/laguna-xs-2.1`, `nvidia/nemotron-3-ultra-550b-a55b`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `minimaxai/minimax-m3.1-flash`, `mistralai/mistral-large-4-1t-a52b`, `meta/muse-glimmer-30b`).
  - Confirmed 6 models continuously timeout (> 90s), explaining earlier hang issues with `stepfun-ai/step-5-preview`, `deepseek-ai/deepseek-v4.1-flash`, and `z-ai/glm-5.3-flash`.
  - Identified 61 models as 404/unsupported for chat completions on this account.
- **Stream Output Enablement**:
  - In [client.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/client.py), added `stream=True` default to `NvidiaClient`, parsing SSE chunk streams (`data: ...`), reassembling tool calls across chunks, and delivering live tokens to an `on_chunk` callback.
  - In [loop.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/loop.py) and [conversation.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/conversation.py), wired `on_chunk` through `drive_turn`, `run`, and `Conversation.say`.
  - In [worker.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/worker.py), streamed assistant tokens incrementally into `state.chat.said`.
  - In [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html), updated polling to refresh every 250ms during active generation and dynamically render streaming text in the chat bubble.
- **Tests**:
  - Added `test_streaming_sse_yields_tokens_and_tool_calls` in [test_agent.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_agent.py).
  - Verified 91/91 tests pass across agent, preflight, and GUI test suites.


---

## 2026-11-06 — Independent scrolling for main profile area and mechanic sidebar

### Context

- Scrolling while hovering over the sidebar previously caused the entire browser viewport/page to scroll rather than scrolling the sidebar chat independently.
- CSS Grid items defaulted to `min-height: auto`, expanding the `.app` container beyond `100vh` to fit tall setup profile tables and inspector grids.

### Changes Landed

- **Viewport and Grid Container Locking**:
  - In [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html), set `html, body` to `height: 100%; overflow: hidden;`.
  - Locked `.app` to `grid-template-rows: 100vh; height: 100vh; max-height: 100vh; overflow: hidden;`.
- **Independent Scrolling Panes**:
  - Configured `.main` with `min-height: 0; height: 100%; overflow-y: auto; overflow-x: hidden;`, allowing car parameters and profiles to scroll on their own.
  - Configured `.side` with `min-height: 0; height: 100%; max-height: 100%; overflow: hidden;`.
  - Pinned `.chat-head` and `.chat-input` with `flex-shrink: 0`, and set `.chat-log` to `flex: 1 1 0; min-height: 0; overflow-y: auto; overflow-x: hidden;` for independent message scrolling.
  - Added clean dark scrollbar styles.
- **Tests**:
  - Verified all 32 tests in [test_the_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_gui.py) pass.


---

## 2026-11-07 — Fix Web UI polling crash and enable realtime setup change notifications during optimization

### Context

- During a 16-lap optimal setup search (`ferrari_458` at `ks_laguna_seca`), the Web UI status bar froze on `"Optimizer: Starting optimization from last.ini... Analyzing starting setup last.ini..."` and never showed setup change notifications.
- Investigation revealed two root causes:
  1. **Frontend `poll()` ReferenceError**: In [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html), `const s = await getJSON("/api/state");` was scoped inside `try { ... }`, while `const pollDelay = (s && s.chat && s.chat.thinking) ? 250 : 1000;` was evaluated outside `try { ... }`. The first poll threw `ReferenceError: s is not defined` before `setTimeout(poll, pollDelay)`, permanently halting the polling loop.
  2. **Missing setup change notifications and early return on tracks without corner definitions**: In [cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py), `apply(point)` never emitted an `on_progress` event when applying parameter changes, `_steer_the_search` returned early without updating `thought` when a track had no corner definitions (`overlays.ini`), and `on_step` only wrote to `stage` which was immediately overwritten (< 1 ms later) by the next stint's `drive()` stage update.

### Changes Landed

- **Frontend Polling Fix ([page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html))**:
  - Declared `let s = null;` before the `try` block in `poll()` so `s` remains in scope when computing `pollDelay`.
  - Updated `pollDelay` to poll every 250ms whenever `s.run.running` or `s.chat.thinking` is true.
  - Added `white-space: pre-line;` to `.thought-bubble` so multi-line progress messages (active setup change, diagnosis/search reason, and recent stint summaries) render cleanly.
- **Realtime Setup Change & Stint Progress Reporting ([cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py))**:
  - Updated `apply(point)` in `cmd_optimize` to report applied parameter changes (`Setup change applied: <PARAM>: <before> -> <after>`) to both `stage` and `thought`.
  - Updated `drive(point)` in `cmd_optimize` to update `thought` with the active stint's setup change (`Testing setup change in Stint N: <PARAM>: <before> -> <after>` or baseline restoration notice).
  - Updated `_on_step` in `cmd_optimize` to retain the last 4 completed stint summaries (`Stint N complete (...): mean lap ... (best ...)`) in the `thought` message so completed stint times remain visible while the next stint drives.
  - Updated `_steer_the_search` to emit a `thought` update (`Searching next setup candidate by lap time (no corner definitions for this track).`) when `corners` is empty.
- **Tests**:
  - Updated [test_optimize_stints.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_optimize_stints.py) and [test_the_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_gui.py) to verify setup change notifications in `thought` events and the `poll()` scope fix.


---

## 2026-11-09 — Create launch branch, build native desktop GUI, and consolidate active codebase

### Context

- The user requested creating a new `launch` branch, building a local native desktop GUI (not a web UI) with full feature parity with the web UI, migrating only active code, and organizing the codebase structure.
- In [ADR-0081-desktop-gui-and-codebase-consolidation.md](file:///c:/Users/zshha/Documents/SimRacingAutoTune/docs/decisions/ADR-0081-desktop-gui-and-codebase-consolidation.md), we established the native desktop GUI architecture using standard `tkinter` / `ttk`.

### Changes Landed

- **Launch Branch Creation**:
  - Created and checked out new branch `launch`.
- **Native Desktop GUI Package ([acautotune.gui](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/gui/))**:
  - Implemented [app.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/gui/app.py) (`AcAutoTuneApp`) with a sleek dark motorsport theme (`#0d1117`, `#161b22`, `#21262d`).
  - **Catalog & Selectors**: Header comboboxes dynamically populated with all cars and tracks from the game install (`Catalog.load`).
  - **One-Click Staged Global Optimizer**: "Find optimal setup" action with live stage tracking, counted laps display, best lap scoreboard, certificate status, and real-time thought bubble displaying parameter changes, balance diagnosis, and completed stint summaries.
  - **Setup Profile Manager**: Discovers `last.ini` (active), `autotune-result.ini` (optimal), and custom saved setups; allows inspecting, editing, saving as new setups, and applying directly to the game (`last.ini`).
  - **Setup Parameter Inspector**: Tabbed parameter editor (`TYRES`, `SUSPENSIONS`, `ALIGNMENT`, `DAMPERS`, `ELECTRONICS`, `AERO`, `GEARS`, `OTHER`), enforcing strict car-defined physical ranges and click-index validity (`param.is_legal(val)`).
  - **AI Mechanic Assistant Sidebar**: Real-time conversation panel powered by NVIDIA NIM (`google/gemma-4-31b-it`), complete with streaming token updates, session reset, tool-call tracking, and thinking indicator.
- **CLI Entry Point Integration ([cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py))**:
  - Updated `acautotune gui` command to launch the native desktop GUI window by default.
  - Added `--web` flag (`acautotune gui --web`) to retain the browser web server option.
- **Testing**:
  - Added [test_the_local_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_local_gui.py) with 6 comprehensive tests verifying catalog discovery, legal bound parameter rendering, modification and validation, apply to game, poll state sync, and CLI argument parsing. All 6 tests pass in 1.18s.

---

## 2026-11-09 — Add "Stop searching optimal setup" button across local GUI and Web UI

### Context

- The user requested a "stop searching optimal setup" button. When clicked, it must immediately stop searching, stop the game test, and keep the current setup as the final result.

### Changes Landed

- **Optimizer Early Stop Mechanism ([optimizer.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/optimization/optimizer.py) & [run.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/optimization/run.py))**:
  - Added `OptimizationUserStop` exception and optional `should_stop: Callable[[], bool] | None` predicate to `StructuredOptimizer` and `optimize()`.
  - When `should_stop()` fires, `StructuredOptimizer.run()` breaks immediately out of evaluate/restore/proposal loops, keeps the best/current measurement as the result, and returns an `OptimizationRun`. If stopped before baseline completes, it writes `space.baseline` to `setup_path` (`autotune-result.ini`) and partial evidence.
- **Game Test Termination ([session.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/reference/session.py) & [rig.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/reference/rig.py))**:
  - Added `user_stopped: bool = False` to `DriveReport`.
  - Passed `should_stop` into `drive_the_laps` and `Rig.drive`. When triggered, `drive_the_laps` immediately disengages autopilot with `channel.write_drive(False)` and returns `DriveReport(user_stopped=True)`.
- **CLI & Cleanup Guarantees ([cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py))**:
  - Checked `should_stop` and `report.user_stopped` in `drive(point)` to raise `OptimizationUserStop` and halt subsequent stints.
  - Handled `OptimizationUserStop` in `cmd_optimize`, executing all cleanups in `finally:` (`channel.write_drive(False)`, `rig.close()`, session and video settings restoration byte-for-byte per R8 and R17) and exiting cleanly with code 0.
- **Worker & State Management ([worker.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/worker.py) & [state.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/state.py))**:
  - Added `stop_requested: bool` to `RunState` and exposed it in `PageState.snapshot()`.
  - Added `worker.stop_optimize(state)` which sets `stop_requested = True`, stages message `"stopping search..."`, and calls `channel.write_drive(False)`.
  - When stopped, `_run_global_optimize` ensures `autotune-result.ini` is synced to `target_ini` (`starting_profile`) and `last.ini` so Assetto Corsa keeps the final result, and transitions status to `"stopped: kept current setup"`.
- **Native Desktop GUI ([app.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/gui/app.py))**:
  - Added `self.btn_stop = ttk.Button(header, text="⏹ Stop searching", command=self._stop_optimize)`.
  - Dynamically enabled while `state.run.running` is true and disabled otherwise. On click, stops the search, disengages the game stint, and updates UI status.
- **Web UI & Server ([page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html) & [server.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/server.py))**:
  - Added `#opt-stop-btn` ("⏹ Stop searching") to the optimizer status card `#run-card`, displayed when `run.running` is active.
  - Added `POST /api/optimize/stop` route calling `worker.stop_optimize(self.state)`.
- **Tests**:
  - Added `test_desktop_gui_stop_button_interaction` in `tests/test_the_local_gui.py`.
  - Added `test_stop_optimize_endpoint` in `tests/test_the_gui.py`.
  - Added `test_drive_the_laps_stops_immediately_when_requested` in `tests/test_session.py`.
  - Added `test_optimizer_stops_early_and_keeps_incumbent` and `test_optimize_run_stops_and_writes_result_setup` in `tests/test_optimizer.py`.
  - All 52 tests across the test suite pass cleanly.

## 2026-11-09 -- Release v0.1 and Portable Distribution Packaging

### Goal

Package the program into a self-contained portable distribution with a native Windows launcher executable (`ACAutoTune.exe`) that launches the local native desktop GUI directly on double-click, and publish release `v0.1` in the git repository.

### Changes Landed

- **Portable Root & Path Discovery ([paths.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/paths.py))**:
  - Added `app_root()` helper that resolves application parent directory when frozen or running in portable layout, and falls back to project repository root.
  - Updated all reference, telemetry, web, and agent modules to anchor file lookups to `app_root()` rather than brittle relative paths.
  - Made Windows known-folder `ctypes` imports resilient with graceful fallback to scanning.
- **Entry Points & Local GUI Launch ([cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py) & [run_app.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/run_app.py))**:
  - Configured `cli.main()` without arguments to default directly to `gui_app.main()`, opening the desktop GUI immediately upon double-clicking.
  - Created `run_app.py` wrapper to configure `sys.path` and ensure clean exception logging (`crash.log`).
- **Windows Executable & Batch Launcher ([launcher.c](file:///c:/Users/zshha/Documents/SimRacingAutoTune/launcher.c) & [ACAutoTune.bat](file:///c:/Users/zshha/Documents/SimRacingAutoTune/ACAutoTune.bat))**:
  - Built `ACAutoTune.exe` Windows launcher that opens `ACAutoTune.bat` with arguments.
  - Built `ACAutoTune.bat` with automatic Python / Conda runtime discovery and passthrough for CLI commands and GUI.
  - Created `setup_env.bat` and `requirements.txt` for one-click dependency installation.
- **Portable Distribution Bundle with Embedded Runtime**:
  - Bundled a standalone, self-contained Python 3.12 interpreter and dependencies (`rich`, `numpy`, `scipy`, `pandas`, `scikit-learn`, `optuna`, `pymoo`, `matplotlib`, and `tkinter`) directly inside `runtime/`.
  - Updated `ACAutoTune.bat` to prepend `runtime`, `runtime\Library\bin`, and `runtime\Scripts` to `PATH`, allowing the entire application and local GUI to run out-of-the-box on client machines without any Python or Conda installation.
  - Packaged and published `dist/ACAutoTune-v0.1-portable.zip` (136.03 MB) as the official asset for GitHub Release `v0.1`.

## 2026-11-09 — Fix Telemetry Folder Mismatch and Stint Stall in Optimal Setup Search

### Problem

- In optimal setup search (Stint 1 baseline), the user encountered: `DriveError: the game counted 0 of 4 laps and then the log the bridge writes stopped growing, so the game was not simulating. A game pauses itself when another window takes the focus, and a paused game counts no laps`.
- When running from the portable distribution (or extracted outside the git repo), `app_root()` resolved to `<portable_dir>`. `_telemetry_folder()` and `channel.py` looked in `<portable_dir>\var\telemetry`.
- Meanwhile, the in-game Assetto Corsa bridge (`actelemetry.py`) reads its output folder from `assettocorsa/apps/python/actelemetry/config.ini`, writing session CSVs and looking for control/setup channel files there.
- Because the paths diverged, the portable application's `LiveLaps` never received any rows from the game, remained at 0 counted laps, and timed out after `FIRST_LAP_TIMEOUT_S (180s)`, shutting down the session.

### Root Cause & Fix

1. **Dynamic Telemetry Directory Discovery ([paths.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/paths.py))**:
   - Implemented `telemetry_root(install_root)` which reads `output_dir` from the in-game bridge's actual `apps/python/actelemetry/config.ini` when installed and accessible.
   - Falls back gracefully to `<app_root>\var\telemetry` and `%LOCALAPPDATA%\ACAutoTune\telemetry` if absent.
   - Exposed `AcPaths.telemetry_root`.
2. **Channel & Telemetry Path Synchronization ([cli.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/cli.py), [tools.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/agent/tools.py), [channel.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/reference/channel.py))**:
   - Added `sync_channel_folder(folder)` to `channel.py` so that `CHANNEL_FILE`, `SETUP_FILE`, `SETUP_RESULT_FILE`, `SETUP_CURRENT_FILE`, and `DRIVE_FILE` always reside in the exact same folder where the telemetry bridge is writing.
   - `_telemetry_folder()` in `cli.py` and `tools.py` now resolves via `telemetry_root()` and synchronizes `channel` paths automatically.
3. **In-game Bridge Fallback ([actelemetry.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/bridge/actelemetry/actelemetry.py) & [build_bridge_zip.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/scripts/build_bridge_zip.py))**:
   - Added fallback in `_open_log()` in `actelemetry.py`: if `config["output_dir"]` cannot be created or accessed with `os.makedirs`, it falls back to `DEFAULT_OUTPUT_DIR` (`%LOCALAPPDATA%\ACAutoTune\telemetry`) instead of silently failing and writing nothing.
   - Updated `build_bridge_zip.py` so that packaged distribution zips for Content Manager do not hardcode developer machine absolute paths into end-user installs.
4. **Stall & Lap Timeout Headroom ([session.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/reference/session.py))**:
   - Increased `FIRST_LAP_TIMEOUT_S` from 180s to 300s to allow adequate headroom for track loading, grid countdown, and long out-laps.
   - Reset `stalled_once = False` whenever `watcher.rows != rows_seen` so subsequent stalls can be recovered by bringing the window back to front.
   - Used `timeout_s` as the timeout limit for subsequent laps once `counted > 0`.
5. **Portable Distribution Refresh**:
   - Re-synced updated sources into `dist/ACAutoTune-v0.1-portable/` and regenerated `dist/ACAutoTune-v0.1-portable.zip` (134.55 MB).
   - Added `tests/test_telemetry_folder_discovery.py` covering bridge config parsing, fallback, and channel synchronization.

---

## 2026-11-10 — Add and Delete Setup Profiles in Desktop GUI and Web UI

### Landed

1. **Native Desktop GUI Setup Management ([app.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/gui/app.py))**:
   - **➕ Add Setup Toolbar Button & Dialog (`_add_setup_dialog`)**: Prompts user for setup name with filename validation, allows selecting destination scope (track-specific folder or generic car-wide folder), and choice of baseline values (copy current inspected parameters vs clean car factory default setup).
   - **Programmatic `add_setup()` API**: Accepts `name`, `folder`, `values`, and `use_default`, writes setup using `_write_profile`, refreshes treeview, and selects the newly created setup.
   - **🗑️ Delete Setup Toolbar Button & Dialog (`_delete_setup_dialog`)**: Prompts for confirmation before permanent deletion. Strictly guards game active session setup `last.ini` against deletion.
   - **Programmatic `delete_setup()` API**: Verifies setup file boundary inside car setup directory, unlinks file from disk, and refreshes profile treeview with fallback selection.
   - **Right-Click Context Menu & Shortcut**: Added `menu_profile` on `tree_profiles` for right-click quick access ("➕ Add New Setup...", "🗑️ Delete Selected Setup", "💾 Save As...", "✓ Apply to Game (last.ini)"), plus bound `<Delete>` key.
2. **Web UI & Server Parity ([server.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/server.py), [page.html](file:///c:/Users/zshha/Documents/SimRacingAutoTune/src/acautotune/web/page.html))**:
   - Extended `_write_profile` with `dest_folder` and `use_default` parameters, supporting creation from car factory default specifications.
   - Added `derive_stored_scale` fallback verification in `_write_profile` ensuring legitimate stored angle formats (e.g. tenths of a degree for GT3 camber per ADR-0005) pass validation.
   - Updated Web UI setup profile section with scope selector (`track` vs `generic`), "➕ Save as profile", "➕ New from default", and deletion confirmation prompt.
3. **Tests & Verification ([test_the_local_gui.py](file:///c:/Users/zshha/Documents/SimRacingAutoTune/tests/test_the_local_gui.py))**:
   - Added `test_desktop_gui_add_and_delete_setup_lifecycle` testing track and generic creation, factory default creation, `last.ini` deletion protection, and disk removal.
   - Verified all 8 GUI tests and 34 Web/integration tests pass cleanly.
4. **Portable Sync**:
   - Synchronized updated `app.py`, `server.py`, and `page.html` to `dist/ACAutoTune-v0.1-portable/src/`.



