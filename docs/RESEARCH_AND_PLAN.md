# Assetto Corsa Setup Auto-Tuning: Prior Art, System Architecture, and Development Plan

## Core judgment

The gap this project fills is real. As of October 2026 no public tool takes an Assetto Corsa car and track and returns an optimized setup. What exists is complementary rather than competitive: AC Pro Engineer provides a complete telemetry and setup-data layer without an optimizer, the LLM-based "AI Setup Engineer" returns directions to a human rather than numbers, and LapXcel, a student capstone, fits models to AC telemetry to suggest driving inputs rather than a setup parameter vector [1][2]. The evaluator and optimizer pair is genuinely unbuilt for Assetto Corsa.

The premise needs one correction before any code is written. "The fastest setup" is not a property of a car and a track. It is a property of the setup together with the racing line, the driver, the tyre thermal state and the fuel load. Two setups can be equally quick on different lines, and a setup tuned for a smooth, consistent AI driver can be undriveable for a human. Any optimizer that does not fix the line and the driver model is optimizing the wrong object, and the setup it returns will not transfer to the person who asked for it. Fixing the reference driver and the reference line is therefore a design input, not a detail left to the end.

The architecture follows from one number: the cost of a single lap-time evaluation. Inside the game a lap plus an out-lap plus a setup change costs on the order of one to three minutes of wall clock, while a quasi-static simulation of the same lap costs milliseconds. That gap decides the shape of the system. The search runs in a cheap surrogate and the finalists are validated in the real game, because a search conducted entirely in-game over the full legal adjustment space is not a hobby-scale activity.

That leads to a sequencing conclusion that runs against the intuitive one. The first deliverable is not the optimizer, it is the evaluator: a rig that measures lap-time repeatability, the cost of applying a setup without restarting the game, and the sensitivity of the lap to individual adjustments. Teams that start with the optimizer end up optimizing noise.

## System architecture

Six stages carry the pipeline: parameter-space discovery, a car model, a track model, a driver model, an evaluator, and an optimizer that writes a setup file back into the game. Each stage is small on its own. The value of separating them is that every stage can be tested against the game independently, and each can be replaced without touching the others.

### Parameter space discovery

The single most useful fact about Assetto Corsa setups is that the legal adjustment space is machine-readable and defined per car. A saved setup is an INI file under `Documents/Assetto Corsa/setups/<car>/<track>/`, with one section per adjustment and a `VALUE` under it, such as `[SPRING_RATE_LF] VALUE=12` [3][4][5]. The adjustments a car exposes are declared in that car's own `setup.ini`, covering pressures, camber, toe, fuel, brake bias, wings, anti-roll bars, spring rates, damper bump and rebound rates, ride height through rod length, differential power and coast, final ratio and individual gear ratios [3].

How a `VALUE` is stored depends on the parameter, and the car's own `setup.ini` says which. A parameter declaring `SHOW_CLICKS=0` stores its physical value; a parameter declaring any other value stores a click index, with the physical value at `MIN + index * STEP`. This was settled against real saved setups on the reference machine rather than inferred: the Cadillac CT5V's `PRESSURE_LF` declares `MIN=10`, `MAX=40`, `STEP=1`, `SHOW_CLICKS=0`, and the saved setup holds `VALUE=23`, which read as a physical value is 23 psi cold and lands on the 30 psi the car's own `tyres.ini` calls ideal; the BMW Z4 GT3's `ARB_FRONT` declares `MIN=19000`, `MAX=154000`, `STEP=9000`, `SHOW_CLICKS=2`, and its saved setup holds `VALUE=4`, which read as a click index is 55 000 N/m and read as a physical value is 4 N/m, which is not a stiffness.

Three consequences follow. The search space is discrete, finite and auto-discoverable for every car including mods, so a generic tool is feasible rather than a per-car hand-tuning project. The parameter vocabulary differs between cars, so it must be read from each car rather than hardcoded: one car declares `[GEARS]`, another `[GEAR_1]`..`[GEAR_6]` with `[FINAL_GEAR_RATIO]`, another `[DIFF_PRELOAD]`. And a value written in the wrong representation loads without any error, which is not hypothetical: the community setup repository documents entries such as `arb_front: 109000`, a stiffness in N/m copied from a page rather than the click index the game reads [6]. An optimizer must carry the representation with every value and must refuse to write anything outside the declared range.

### Installed game data sources

Everything needed to model the car and the track is already on the user's disk, which means no asset redistribution and no database to maintain.

| Source | Content | Notes |
|---|---|---|
| `content/cars/<id>/data/setup.ini` | Which adjustments the car has | Read directly, or unpacked from `data.acd` [7] |
| `content/cars/<id>/data/tyres.ini` | Per-axle and per-compound `PRESSURE_IDEAL`, reference stiffness, pressure and temperature response, wear curve | The car's own numbers beat any hardcoded table [7] |
| `content/cars/<id>/data.acd` | Packed physics for Kunos cars | Obfuscated, with the key derived from the car's folder name; a wrong key yields noise, so every decoded value needs a sanity range [7] |
| `content/cars/<id>/ui/ui_car.json` | Display name, class, specifications, torque and power curves | Some shipped files contain raw newlines and are invalid JSON as written [8] |
| `content/tracks/<id>/ai/fast_lane.ai` | The AI racing line | Version 7 header, then 20-byte points of x, y, z and distance along the line [8] |
| `content/tracks/<id>/data/sections.ini` | Corner names with their normalized in and out positions | Turns "sector 2" into "La Source" [8] |
| `content/tracks/<id>/data/map.ini`, `map.png` | World-to-map alignment and track outline | Scale factor and offsets; a layout folder overrides the parent track [8] |
| `Documents/Assetto Corsa/setups/<car>/<track>/*.ini` | Saved setups, in track, `generic` and `downloaded` folders | Track-specific setups win over generic ones [4][5] |

One caveat belongs here rather than in a footnote. The reference implementation deliberately does not decode road width out of `fast_lane.ai`, because that block's layout was never confirmed against real files, and a guessed road edge draws the track boundary in the wrong place, which is worse than drawing none [8].

### Driver model

The driver is a first-class parameter of the objective, and Assetto Corsa offers three viable sources of one. The built-in AI follows `fast_lane.ai` and can be constrained from Custom Shaders Patch through calls such as `physics.setAIThrottleLimit` and `physics.setAITopSpeed`, which in one CSP release were affected by a known API bug [10]. A purpose-built autopilot written in CSP Lua is the most controllable option: the Lua API exposes `ac.setSteer`, `ac.setGas`, `ac.setBrake`, `ac.setClutch`, `ac.setGearRequest` and `ac.getCar(0)`, and `script.update(dt)` runs every physics frame, so a pure-pursuit controller on the reference line is a few hundred lines [9]. A human driver is the third option and is what the finished product most likely needs, but it introduces variance that has to be measured rather than assumed.

The CSP app shelf also removes two practical obstacles. Pocket Technician edits the car setup live in offline practice sessions, and Setup Exchange shares and downloads setups from the car setup menu [11]. AC_SetupSaver, an MIT-licensed CSP app, exploits exactly this combination: it saves the current setup whenever a personal best is set, naming the file `ss_<track layout>_<lap time>.ini`, and ships a diff window whose own documentation points at Pocket Technician for loading a setup back into the car, while noting that switching the live setup while on track is impossible in multiplayer [12].

### Evaluation and setup delivery

Delivery is the easy part and deserves no more than a paragraph. Writing a setup INI into the setups folder is enough for the game to list it, and the reference implementation rescans those folders every ten seconds specifically so that a setup saved mid-session appears without restarting the game [13]. For shared setups, the community repository defines the interchange format: a `manifest.json` listing every car with its setup count and authors, a per-car JSON file holding the setups as a list, plus `tools/import_setup.py` to convert a game INI into an entry and `tools/validate.py` to check it [6]. The same documentation warns that roughly forty fields have names that differ from the INI section names, `FRONT_BIAS` becoming `brake_bias` and `TOE_OUT_LF` becoming `toe_lf`, and that a typo there yields a setup that loads with one wrong value and no error at all [6]. The reference implementation also shows how to confirm which setup the car actually loaded, by matching fuel, brake bias and tyre pressures between the file and live telemetry and requiring a score of 45 out of a possible 75 [13]. That check is worth copying, because it is the only reliable way to know that the thing being measured is the thing being optimized.

Lap times do not have to come from a live sensor. Assetto Corsa writes result files that carry a `__quickDrive` marker, sessions and laps with times in milliseconds, sector splits, tyre compound and cut counts, and community tools already parse them [15]. An in-game app that logs lap times per car and track together with the setup in force covers the same ground from the other side [16]. A separate community channel exists for distributing setups through issues and a GitHub workflow [17].

One thing could not be established from the available sources: whether a session can be started and laps restarted without human involvement. No reliable source was found for an unattended session start. The reference recorder script instructs the operator to start the game and drive, and the reinforcement-learning driver projects all assume a session that a person has already launched [14][27][28]. The practical reading is that the first version should assume a human starts the session and the bot drives the laps, with full automation treated as a later goal rather than a premise.

## Existing work and reuse verdicts

The prior art falls into three groups: projects that solve the problem, projects that solve the surrounding problem, and repositories that only look like they solve it.

| Project | What it actually provides | Reuse verdict |
|---|---|---|
| AC Pro Engineer [3] | Rust terminal UI plus a CSP overlay: AC and ACC shared-memory telemetry, setup INI parsing and generation, car and track data readers, corner decomposition from a trace, a community setup browser, a documented UDP feed, and a simulator binary that writes plausible AC telemetry into shared memory so the whole pipeline can be exercised without the game | Read it as the reference implementation of every file format involved. Do not vendor it: AGPL v3 from version 0.3.7, MIT up to 0.3.6 |
| Content Manager and actools [18] | The canonical C# libraries for Assetto Corsa content: cars manager, game launcher, lap-time readers, custom showroom | Use as a format reference; MS-PL licensed and x86-oriented, heavier than this project needs |
| Rgosh/ac-setups [6] | The community setup corpus with manifest and import tooling | Adopt the JSON interchange format. Do not expect a seed corpus: the repository is effectively empty |
| AC_SetupSaver [12] | CSP Lua app that saves the setup on a personal best and diffs setups | MIT and small; adopt the naming and diff conventions rather than the code |
| Custom Shaders Patch [9][11] | The in-game extension point: input override, live setup editing, setup exchange, time rewind, AI behaviour control | A dependency, not a competitor |
| AI Setup Engineer [2] | LLM workflow over setup knowledge documents for Competizione, with an embedding store, returning directions instead of numbers | Copy the domain-document and embedding idea for the explanation layer, not the chat product |
| LapXcel [1] | University of Ottawa capstone: AC telemetry to machine learning to driving advice, on FastAPI, PostgreSQL, Optuna and MLflow, MIT | The closest published "AI plus AC" artifact; it optimizes driving inputs, not setups |
| PurpleSector [19] | Django and Inertia with a Rust collector, gRPC telemetry pipeline, setup-aware analysis | A telemetry pipeline reference; AGPL-3.0 with a commercial licence |
| F1-car-setup-optimizer [20] | Streamlit workbench with Bayesian optimization, NSGA-II and PPO | Architecture reference only; it trains on synthetic data and uses a BO library that is now archived |
| BayesRace [21] | Bayesian optimization of the racing line with a Gaussian-process surrogate of model mismatch, MIT | The algorithmic template for the surrogate and the line computation |
| RacingLineGenerator, TreCorsa, RaceLineCalc [22][23][24] | Racing-line generation: a Blender pipeline with an evolutionary strategy, a track editor with an auto-optimize step that exports `fast_lane.ai`, and a flat-model calculator sold on Steam | Input to the line model. TreCorsa's auto-optimize and export path is the cheapest route to a good line; the commercial calculator ignores elevation, banking and weather |
| "AC Setup Assistant" and "performance-tuner" repositories [25][26] | HTML marketing pages with download links and no code | Ignore. They are also evidence that the niche is underserved |
| AssettoCorsaBot and Assetto-Corsa-RL [27][28] | Reinforcement-learning drivers, PPO and SAC, over shared memory and a virtual gamepad | Driver-model prior art. They optimize policies, which is a different problem from optimizing a parameter vector |

The pattern is that the strongest existing work stops exactly where this project begins. AC Pro Engineer can read every file, every struct and every setup, and it can install a community setup into the running game without a restart, but it has no optimizer: its engineer reasons from telemetry and prints advice to a driver [3]. The optimizer projects live in other games, train on synthetic data, or optimize driving behavior. The genuinely new work is the evaluator, the optimizer over index space, and the discipline of shipping the line and the driver model alongside the setup.

One prior-art signal deserves separate mention because it will waste a day if missed. The terms "assetto corsa setup assistant", "assetto corsa performance tuner" and "AC setup optimizer" return a cluster of repositories with impressive star counts and no code at all, only marketing copy and installer links [25][26]. Any search for this project will surface them prominently.

## Evaluation cost model

The optimizer choice follows from the arithmetic, so the arithmetic comes first.

| Evaluator | Cost per candidate | Fidelity | Role |
|---|---|---|---|
| Quasi-static speed profile along the reference line | Milliseconds | Ranks well; misses tyre thermal lag, transient weight transfer, combined slip and kerbs | Inner search loop |
| Transient surrogate calibrated against game telemetry | Tens of milliseconds | Close to the game when calibrated per car and track | Search plus pre-screening |
| The real game with a reference driver | Roughly one to three minutes | The truth | Final validation of a handful of candidates |

A Bayesian optimization run over an effective dimension of about fifteen discrete adjustments, with 150 evaluations at two minutes each, is around five hours for a single car and track pair. That is acceptable once and impossible across a catalogue of cars and tracks, which is what a useful tool needs to do. Running the search against the quasi-static evaluator instead brings the same run into seconds and makes a catalogue plausible. The hybrid is therefore not a compromise; it is the design.

Two measurement gaps have to close before the numbers mean anything. The first is lap-time variance. No published figure for Assetto Corsa lap-time repeatability was found, so the spread has to be measured, and a candidate must be timed over several laps and compared against that spread rather than against a single run. A difference of a couple of tenths of a second is plausibly inside the noise of a driven lap, and an optimizer that cannot separate signal from noise will happily report a winner that does not exist. The second gap is the cost of applying a setup. If changing the setup requires returning to the garage and reloading, that cost may exceed the lap itself and change the whole evaluation budget.

## Surrogate simulation and optimization method

### Vehicle model assembly

The car model is assembled from the car's own files rather than from a generic vehicle database, because those files already encode the same physics the game runs. Mass, geometry and inertia come from the packed car data; the tyre model comes from `tyres.ini` with its `PRESSURE_IDEAL` per axle and compound, its reference stiffness, its pressure and temperature response and its wear curve [7]; aerodynamics comes from the coefficient file and its sensitivity to wing angle; and the engine comes from the torque and power curves in `ui_car.json` [8]. Gearing enters the model twice, once as the physical ratios the drivetrain uses and once as the setup's own final ratio and per-gear ratios, since changing them is a legal setup action.

A Pacejka-style Magic Formula tyre is the standard choice here, and the acceleration and load-transfer terms are what separate a usable model from a spreadsheet. The published route to higher accuracy runs through direct trajectory optimization of the minimum-lap-time problem with a Pacejka tyre model and a single-track or double-track plant, which is computationally expensive per solve and therefore unsuitable as an inner loop but valuable as an accuracy ceiling to compare against.

### Evaluator construction

The inner evaluator computes a speed profile along the reference line. A backward pass establishes the braking-limited speed at every point from the grip limit and the line curvature, and a forward pass establishes the traction and power-limited speed, with the two meeting at the optimum. Aero changes the speed limit with speed, so the profile has to be solved iteratively rather than in one pass, and gearing enters through the ratio and final drive at each point. The result is a lap time in milliseconds.

What this model cannot do is predict the difference between two setups whose lap times differ by a few tenths, because the dominant error sources are exactly what a quasi-static model omits: tyre temperature at the start of the lap, weight transfer under braking and traction, and grip loss from combined slip. The response is to treat the quasi-static model as a ranking device, calibrate it against game telemetry per car, and add a learned correction rather than a more elaborate physics model. The published Bayesian-optimization racing-line work takes the same shape, fitting a Gaussian process to the mismatch between a cheap kinematic model and the real dynamics and then correcting the model with it [21].

### Optimizer selection

Bayesian optimization is the primary algorithm, for a reason about cost rather than fashion. Each evaluation is expensive, the parameter vector is discrete, and the objective is noisy, which is the regime where a surrogate over evaluated points beats blind sampling. Optuna is the practical choice: it handles integer and categorical parameters, supports conditional search spaces through its define-by-run interface, ships a TPE sampler with pruning, and is MIT licensed with an active maintenance cadence in the tracker consulted here, its most recent release on 2026-06-01 and last commit on 2026-08-21 [30]. A Gaussian-process implementation such as BoTorch is the alternative when direct control of the surrogate is wanted, and it is also actively maintained [30].

CMA-ES is the secondary algorithm, useful because it is a strong global optimizer with no surrogate to mis-specify and because the reference implementation of the racing-line generator used an evolutionary strategy for the same reason [22]. pymoo supplies it together with NSGA-II, NSGA-III and the decomposition-based family in a single library, at version 0.6.2 released 2026-06-28, with CMA-ES compatibility restored for current NumPy [29]. The licence deserves a check before any commercial use, since the project asks profit-making users to make contact rather than granting an unconditional permissive grant [29].

One library should not be chosen: scikit-optimize is recorded as archived since February 2024 and is no longer maintained [30]. The F1 setup optimizer above still uses it, which is a good illustration of why the currency of a dependency list matters for a project that will live for years.

Reinforcement learning belongs in a different role and should be kept there. It is the right tool for learning a driving policy and the wrong tool for setting a spring rate, because it optimizes a policy rather than a parameter vector, and every reinforcement-learning project in Assetto Corsa exists in order to produce a driver [27][28]. Where a learned model earns its place is as the calibrated correction on the physics surrogate.

### Parameter-group decomposition

The legal adjustment space of a modern car is on the order of forty discrete values, and a blind search over forty dimensions is hopeless regardless of how good the optimizer is. Real setup work is not blind either: it proceeds in the order that the physics couples the parameters. Aerodynamic balance comes first, since downforce sets the speed at which the rest of the car is asked to work. Balance and roll come next, through the anti-roll bars and the damping, because those decide how the car transitions between corners. Springs and ride height follow, then the differential and gearing, which decide how the power reaches the ground, and tyre pressures last, as a correction applied to whatever the rest produced.

Optimizing in that order, one group at a time with the previous groups frozen, turns a forty-dimensional problem into a sequence of four-to-eight dimensional ones, and it matches the way a setup is actually understood. It also makes the result explainable, which matters for a tool whose output is a set of numbers a driver has to trust.

## Technology stack

The stack has one unusual constraint: the licence of the code that already knows how to read these files.

| Layer | Selection | Rationale and alternatives |
|---|---|---|
| Orchestration and optimization | Python 3.14 | Matches the toolchain already present, and pymoo has shipped Python 3.14 wheels since version 0.6.1.6 [29]. Rust is worth considering only for the shared-memory reader, where the reference implementation chose it for a reader costing about a tenth of a percent of one core [3] |
| Bayesian optimization | Optuna | MIT, actively maintained, and well suited to discrete and conditional spaces [30]. BoTorch when the surrogate itself needs controlling [30] |
| Evolutionary and multi-objective | pymoo | CMA-ES, NSGA-II and NSGA-III in one place [29]; check the licence before commercial use |
| Excluded | scikit-optimize | Archived since February 2024 [30] |
| Numeric and vehicle model | NumPy, SciPy, scikit-learn | The tyre curve is implemented directly; the calibrated correction is a small regression model |
| Optimal control, optional | CasADi | The accuracy ceiling for validation, not for the inner loop |
| Game interface | Shared-memory reader over the physics and graphics mappings, a CSP Lua app for input override and live setup edits, a Python app for logging | Struct layouts are documented by existing tools [3][31] |
| Evaluation ledger | SQLite plus Parquet | Every candidate setup, lap time, tyre temperature and trace stored once; this table is the training set for the calibrated correction and the audit trail for the result |
| Interfaces | Command line plus a Markdown or HTML report first | A desktop application is not a first-version deliverable; a web interface can come later |
| Testing | pytest, and a shared-memory simulator | The reference implementation writes plausible AC telemetry into shared memory so the full pipeline can be exercised with no game installed [3] |

Licence discipline is the governing constraint on the stack rather than a footnote. The reference implementation of the AC formats is AGPL v3 from version 0.3.7 and MIT only up to 0.3.6 [3], PurpleSector is AGPL-3.0 with a commercial option [19], and actools is MS-PL [18]. The safest structure for an open-source project is a thin, independently written layer that talks to the documented file formats, with the AGPL repositories outside the dependency graph entirely.

## Development plan

The phases are sequenced so that each one can fail loudly before the next one depends on it.

| Phase | Deliverable | Exit gate | Effort |
|---|---|---|---|
| 0 | Measurement rig: a shared-memory logger, one car and track, a fixed driver | Known lap-time spread, known cost per evaluation, and a confirmed way to apply a setup without restarting the game | About one week |
| 1 | Data layer: car model parser including `setup.ini` ranges, index-to-physical decoding and `data.acd` unpacking; track model; setup reader and writer | For any car, print every legal adjustment with its physical range, and round-trip a setup file byte-stable | One to two weeks |
| 2 | Surrogate evaluator and its validation harness | Across three to five car and track pairs and a spread of setups, absolute lap-time error inside a stated tolerance with a strong rank correlation against the game | Two to three weeks |
| 3 | Reference driver: pure pursuit on the line, either inside the surrogate or as a CSP Lua autopilot | The bot completes a run of clean laps with repeatability better than a driven lap | One to two weeks |
| 4 | Bayesian optimization in index space, staged by parameter group, seeded from a baseline setup | A setup that beats the baseline in the real game by more than the Phase 0 noise, on at least three pairs | Two to three weeks |
| 5 | Delivery: a setup INI in the game, a JSON entry in the shared format, and a report | Another user can load the setup and reproduce the time | One to two weeks |
| 6 | Race setup as a multi-objective problem, Competizione support, a shared corpus | Product decisions rather than engineering ones | Later |

Phase 2 is the gate that decides what the project becomes. If the surrogate cannot rank candidate setups correctly, the honest fallback is not a better optimizer but a different product: a coordinate descent over the parameter groups that runs directly in the game, at perhaps forty to sixty evaluations per pair, which is slow but real, and which a human driver would recognise as an assisted tuning session. That fallback is worth shipping if the surrogate fails.

Phase 5 matters more than it looks. The artifact a user needs is three things together: the setup file the game loads, a JSON entry carrying the same values in the shared format so the setup can travel, and a report stating the reference driver, the reference line, the tyre state assumed, the measured noise and the expected gain. A setup without its assumptions is a trap for whoever loads it next, which is the failure mode the community setup repository explicitly warns about when it asks for setups that someone has actually driven [6].

## Risks and fallback product

The risks are not independent; two of them determine which product this becomes.

| Risk | Consequence | Mitigation |
|---|---|---|
| Session control | No unattended session start or lap restart was found in the available sources [14][27][28] | Ship the first version as human-in-the-loop, with the human starting the session and the bot driving the laps. Treat full automation as a stretch goal rather than an assumption |
| Surrogate error | The search optimizes the wrong function and reports a wrong winner | Make Phase 2 a hard gate with a stated tolerance, and fall back to in-game coordinate descent if it fails |
| Driver coupling | The optimum is optimal for the bot and not for the person using the setup | Make the reference driver an explicit reported input, search for flat regions rather than a knife-edge optimum, and ship the line next to the setup |
| Index and physical values | A wrong value loads silently and corrupts every measurement | Validate each value against the car's declared range, refuse to write out-of-range values, and never accept a physical quantity where an index belongs |
| Licence contamination | AGPL code pulled into an open-source project | Keep the AC-facing layer independently written against the documented formats, and keep AGPL repositories out of the dependency graph |
| Objective drift | A setup optimized for a cold, dry, low-fuel hotlap is the wrong setup for a race | Make the objective a declared parameter from the start, and treat the race case as a multi-objective variant rather than a redefinition |

Two structural cautions belong with these. The first is that the line and the setup are co-optimal: a setup found for one line is not optimal for another, so the line has to be versioned alongside the setup or the pair becomes meaningless within a season. The second is that the community corpus is nearly empty and its norms are strict, since setups copied from elsewhere without permission are explicitly excluded from the shared repository [6]. A tool that publishes optimized setups needs an authorship and provenance rule before it publishes anything, not after.

The practical shape of the work therefore follows a fixed order: measure the evaluator, model the car and the track from the files the game already ships, build a surrogate that can rank setups, and only then let an optimizer loose on the index space. Each of those four steps is verifiable on its own, and the first one costs about a week.

## References

1. LapXcel: Sim Racing Telemetry Optimizer, project wiki, https://github.com/LapXcel/LapXcel/wiki
2. AI Setup Engineer, https://github.com/andreasntr/open-ai-setup-engineer
3. AC Pro Engineer, project README, https://github.com/Rgosh/ac-pro-engineer
4. AC Pro Engineer, setup parsing and generation, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/setups.rs
5. AC Pro Engineer, install and Documents path resolution, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/paths.rs
6. ac-setups, the community setup corpus and its tooling, https://github.com/Rgosh/ac-setups
7. AC Pro Engineer, car data reader, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/car_data.rs
8. AC Pro Engineer, track and car metadata reader, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/tracks.rs
9. AC Gamepad FX, Custom Shaders Patch Lua API reference, https://github.com/rolling-codes/AC-Gamepad-FX/blob/master/CLAUDE.md
10. Assetto Corsa Realistic Trackday, Custom Shaders Patch AI control, https://github.com/dreasgrech/AssettoCorsaRealisticTrackday
11. Custom Shaders Patch 0.2.0 changelog archive, https://c1xtz.github.io/csp-logs/0-2-0
12. AC Setup Saver, https://github.com/otherchriso/AC_SetupSaver
13. AC Pro Engineer, setup manager, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/setup_manager.rs
14. AC Pro Engineer, session recording script, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/tools/record-session.sh
15. actimes-dj, Assetto Corsa result file parser, https://github.com/mnapoleon/actimes-dj
16. Assetto Corsa Lap Logger, https://github.com/progklb/assetto-corsa-lap-logger
17. setupsBank, community setup sharing, https://github.com/habby1337/setupsBank
18. Content Manager and actools, https://github.com/gro-ove/actools
19. PurpleSector, https://github.com/chrismarth/PurpleSector
20. F1 car setup optimizer, https://github.com/rembertdesigns/F1-car-setup-optimizer
21. BayesRace, Bayesian-optimization racing line (Jain and Morari, IEEE CDC 2020), https://github.com/linklab-uva/bayesrace
22. Racing Line Generator, https://github.com/ShravanK55/RacingLineGenerator
23. TreCorsa AI Lines documentation, https://trecorsa.com/docs/?cat=ailines
24. RaceLineCalc on Steam, https://store.steampowered.com/app/5234300
25. assetto-corsa-performance-tuner, marketing-only repository, https://github.com/Richard18A/assetto-corsa-performance-tuner
26. AC-Setup-Forge, marketing-only repository, https://github.com/Thurz1n/AC-Setup-Forge
27. AssettoCorsaBot, PPO driving agent, https://github.com/mikyu39/AssettoCorsaBot
28. Assetto-Corsa-RL, SAC driving pipeline, https://github.com/SamuelOrtizV/Assetto-Corsa-RL
29. pymoo documentation and release notes, https://www.pymoo.org/
30. Optuna tool comparison and maintenance status, https://zairalabs.ai/guide/tools/optuna
31. Assetto Corsa Mods, shared-memory application thread, https://www.assettocorsamods.net/threads/how-do-i-make-this-work-app-using-shared-memory-not-working.3451/
