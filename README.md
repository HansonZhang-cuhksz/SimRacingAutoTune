# SimRacingAutoTune

Diagnose how an Assetto Corsa car is behaving, and prescribe the fastest setup it will take on a track — using the reasoning of a race engineer rather than a spreadsheet.

The program takes a car and a track, reads the game's own data files and a telemetry session, works out the car's dynamic state (balance, thermal condition, aero rake, roll, braking, and whether the problem is the car or the driver), and then prescribes **one** setup change at a time, in the order the parameters are physically coupled, with a falsifiable prediction attached to each one.

## Why it is not a lap-time optimizer

A lap-time optimizer searches a parameter vector for the smallest number. It cannot say why the car behaves the way it does, has no vocabulary for "the car is nervous on turn-in", and happily finds a setup that is optimal for a driving style nobody else has.

This project does the diagnosis first and the number second. Lap time is the scoreboard, not the diagnosis.

## Status

Under active development. Phase **P0 (foundations and the data layer)** is in progress — see [`PLAN.md`](PLAN.md) for the full plan and the exit gates.

| Document | What it holds |
|---|---|
| [`PLAN.md`](PLAN.md) | The canonical development plan, phases, exit gates, live status, open questions |
| [`AGENTS.md`](AGENTS.md) | The operating contract: requirements, environment, how to work, licence posture |
| [`docs/RESEARCH_AND_PLAN.md`](docs/RESEARCH_AND_PLAN.md) | Prior-art survey and the optimization architecture |
| [`docs/MECHANIC_ASSISTANT_DESIGN.md`](docs/MECHANIC_ASSISTANT_DESIGN.md) | The assistant architecture, causal knowledge-base schema, LLM/mathematics split |
| [`docs/TEARDOWN_PLAN.md`](docs/TEARDOWN_PLAN.md) | Competitive reference work (benchmarking only — see [ADR-0001](docs/decisions/ADR-0001-build-from-scratch.md)) |
| [`docs/decisions/`](docs/decisions/) | Architecture decision records |
| [`docs/progress/PROGRESS.md`](docs/progress/PROGRESS.md) | Running log of what landed and what is next |

## Setup

The project targets a conda environment named `ACAutoTune` (Python 3.12).

```powershell
conda env create -f environment.yml     # or: conda create -n ACAutoTune python=3.12 pip
conda activate ACAutoTune
pip install -e ".[dev]"
```

Assetto Corsa and Content Manager are discovered automatically. The defaults match this machine:

- Assetto Corsa — `C:\SteamLibrary\steamapps\common\assettocorsa`
- Content Manager — `C:\Users\zshha\OneDrive\Desktop\Content Manager.exe`
- User data — `%USERPROFILE%\Documents\Assetto Corsa`

All three can be overridden by the `--install`, `--documents` and `--content-manager`
flags, or by the environment variables `ACAUTOTUNE_AC_INSTALL`,
`ACAUTOTUNE_AC_DOCUMENTS` and `ACAUTOTUNE_CONTENT_MANAGER`. The discovery is in
[`src/acautotune/paths.py`](src/acautotune/paths.py).

## What it does so far

```
acautotune paths                      # where the game, the data and Content Manager are
acautotune cars --car bmw_z4_gt3      # every adjustment the car declares, with its range
acautotune tracks --track monza       # the AI line, the corner names, the DRS zones
acautotune setups --car bmw_z4_gt3 --track generic
acautotune bests                      # the personal bests the game has recorded
acautotune sessions --driver Hanson   # one driver's laps, best, and pace variation
acautotune nudge --car bmw_z4_gt3 --track generic --key ARB_FRONT --clicks 1
acautotune telemetry                  # the logs the in-game bridge wrote
acautotune laps                       # the laps of the last session, from the telemetry the game wrote itself
acautotune analyse --file <log>       # the per-lap features of a log
acautotune diagnose --file <log> --car bmw_z4_gt3      # the diagnosis, and the one change the order asks for
acautotune predict --car bmw_z4_gt3 --at magione --file <log> --set WING_2=6
                                       # what the time layer says a change is worth, before it is driven
acautotune grip --car bmw_z4_gt3 --file <log>
                                       # the grip the tyres made, with the temperature divided out
acautotune sweep --car bmw_z4_gt3 --track magione --parameter PRESSURE_LF --values 24,26,28
                                       # one setting at several values, the same car and driver throughout
acautotune atlas --car bmw_z4_gt3 --at magione          # what this car has been told here, and what one step of a change does
acautotune verify --file <log> --car bmw_z4_gt3        # check a prescription against the session that followed it
acautotune drive --car bmw_z4_gt3 --track magione      # the car driven by the game's own autopilot
acautotune tune --car bmw_z4_gt3 --track magione       # drive, measure, change one thing, drive again
acautotune optimize --car bmw_z4_gt3 --track magione   # staged global setup search
acautotune chat --file <log> --car bmw_z4_gt3          # talk about the car with the assistant
```

The `nudge` command is a dry run unless `--save` is given, and it writes a
*new* setup file rather than touching the one the game is using.

`diagnose` prints the damper histogram as well: the bands are the boundaries the
car declares in its own suspension file, and the samples are sorted by the rate the
travel moves at, with the counts of the samples the log cannot show.

`predict` is the time layer. It works from a lap the car actually drove, adds the
car's own aerodynamic tables, and says what a setup change is worth in lap time
before the stint that would test it. It prices the wings and the ride height, which
are the adjustments the car's aero describes, and it says so rather than inventing a
number for a spring, a damper or a pressure. On the Z4 GT3 at Magione it reproduces
the measured lap to eight milliseconds; a change written in a unit the car does not
declare is refused, and the ride height's unit is derived from the car's own files
(`docs/decisions/ADR-0023-*.md`).

`grip` is the measure a sweep compares two settings by: the sideways force the tyres
made over the load they carried, on the samples where the car was cornering hard,
with the car's own temperature curve divided out. It reports the pressure and load
range it was measured over, because a grip figure is only comparable with another if
those were comparable too.

`sweep` is the instrument for measuring a law rather than a change. One adjustment,
several values, and the car, the track and the reference driver the same at every
value, so that the setting is the only thing that differs. It says which value was
fastest and whether that is a result: the difference has to clear the scatter of the
sweep's own points, and a sweep whose points scatter by more than the gap reports
that it found nothing.

`optimize` builds the car's finite setup space from its own declarations, uses the
vehicle model and measured laps to rank one-change experiments, and writes
`autotune-result.ini` plus an evidence file under `var/optimization/`. It reports
`best_measured` unless `--sensitivity-file` supplies a validated JSON envelope with
matching `car_id`, `track_id`, `driver: "project_reference_ai"`, and one sensitivity
in seconds per physical unit for every declared parameter. Only that envelope path
can produce `certified_epsilon_optimal`; the certificate is conditional on the
envelope's independent validation.

`drive`, `tune` and `sweep` need the game running and the telemetry bridge
installed, and they refuse to start a stint when the installed bridge is not the
build the tool was written against, or when the app that hands the car to the
game's own autopilot is not in the game. The app lives in this project's
`lua/ACAutoTune` folder and belongs in the game's `apps/lua/ACAutoTune` folder;
`acautotune telemetry` says which of the two the game has.

`chat` needs a log and a model that answers; it does not need the game. It reads
the session from the log, and it reaches the game only when you type `apply` and
the game happens to be running, which is what puts the change into the car
without loading a file by hand.



## Layout

```
src/acautotune/     the package
  paths.py           locate the install, the Documents folder, the user's setups
  ac/                the game's data model: cars, setup.ini, data.acd, tracks, setups, lap times
  telemetry/         ingest -> response features
  diagnosis/         the causal knowledge base
  assistant/         the conversation layer
  optimization/      the time layer: the reference lap, the car, the speed profile, what a change is worth
  reference/         the game as it is found: settings, the session control, the Lua app, the shared-memory channel
bridge/              code that runs inside the game (Python 3.3 compatible)
scripts/             build and check tools: the bridge zip, the command smoke check
tools/teardown/      competitive reference tooling
tests/               the test suite
docs/                design documents, decisions, progress
```

`python scripts/check_commands.py` runs every command that works without the game
and says which crashed. A refusal is not a fault: a command that cannot do its
work exits non-zero with a message, and that is the right answer. A traceback, or
nothing printed at all, is what the check is looking for.

`python scripts/check_intake.py` asks the model on this machine to read a set of
realistic driver complaints and says which of them it read as something else. It
needs a model that answers, it costs a request per line, and the answers are not
deterministic, so it is a check and not a test. What it measures is whether the
agent hears the driver before the rule book tries to answer: "it won't turn in"
and "the back steps out" are different cars.

`python scripts/check_complaints.py` asks the rule book the whole complaint space
-- every symptom it holds, at every phase and every speed regime -- against two
cars, one that has the adjustments and one that does not. A complaint either gets
a change the car can make or declines, and a decline is clean when it says why.
What it reports is how many of each, and any candidate that vanished without a
reason.

`python scripts/check_answers.py` runs the conversation's whole non-interactive
path over a set of complaints -- the model reads the complaint, the rule book
prescribes, the facts are built, the model narrates -- and prints each answer.
What it counts is the answers that carried a number the tool did not take. Its
own name detection is coarse, so the answers are printed and have to be read.

## Requirements the code must honour

The non-negotiables are in [`AGENTS.md`](AGENTS.md). The three that shape every line of code:

- **Values are written in the representation the car declares.** `SHOW_CLICKS=0` parameters store the physical value; click-index parameters store an index. Never assume which.
- **The LLM narrates; the mathematics decides.** The model may not choose numbers, and may not attribute a symptom to the car without enough evidence.
- **One change at a time, in a fixed order.** Pressures, then springs and ride height, then alignment, then dampers, then aerodynamics.

## Licence

MIT for the project's own code. Third-party licences are tracked in the decision records; note that the reference implementation of Assetto Corsa's file formats (AC Pro Engineer) is AGPL v3 and is read but never vendored.
