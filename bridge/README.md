# The in-game bridge

Code that runs **inside** Assetto Corsa. It is separated from the rest of the
project because it runs on a different interpreter with different rules.

## The one rule

Assetto Corsa's embedded Python is **3.3** (`python33.zip` in the install
root). Everything under `bridge/` must therefore be Python 3.3 compatible:

- no f-strings -- use `.format()`
- no type annotations
- no dataclasses, no `enum`, no `pathlib`
- `os.path`, not `pathlib`

`tests/test_bridge.py` enforces this by parsing the sources with a 3.4 feature
version, which rejects f-strings and annotations outright.

## The app

`actelemetry/` is a Python app that logs the car's state to a CSV, so the
diagnosis layer has the channels that describe how the car is behaving rather
than how fast it is going: per-wheel slip angles and loads, ride height,
inner/middle/outer tyre temperatures, camber, toe and pressure.

The channel list is read from the game's own `acsys.CS` constants, and the
shape of each channel -- all four wheels at once, one per corner, or a single
number -- is discovered at run time, so a channel that behaves differently in
a different car does not produce a mismatched file.

## Installing it

The app has to live in the game's `apps/python` folder, so **you** install it,
not the tool. Two ways:

1. Drag a zipped copy onto Content Manager, which installs it for you.
2. Copy the `actelemetry` folder into `assettocorsa/apps/python/`.

Then enable it in `Documents/Assetto Corsa/cfg/python.ini`:

```ini
[ACTELEMETRY]
ACTIVE=1
```

To build the zip for Content Manager:

```
python scripts/build_bridge_zip.py
```

## Checking that it works, before driving

A bridge that cannot write a row does not fail. It writes a header and then
stops, and the log looks exactly like a session that never happened. On 26
October 2026 that cost a sixteen-minute stint.

So the tool checks the copy that is actually in the game, by driving it the
way the game drives it, with a stand-in for the game's API, in a temporary
folder:

```
acautotune telemetry
```

It prints one of two things:

- `self-test: the bridge in the game writes rows (5 rows, 94 channels, version 0.3.0)`
- `self-test failed: the bridge raised out of acUpdate: TypeError(...)`

The first means the next stint will be logged. The second means it will not,
and the tool says so before you drive rather than after.

The check writes nothing into the game and nothing into your real telemetry
folder: it copies the file to a temporary folder and points that copy at
another temporary folder.

## Where the data goes

`config.ini` beside the app names the output folder. The app writes a CSV per
session there, and a `.meta` file beside it with the session's settings and
the car's minimum ride height.

The app writes **nothing** inside Assetto Corsa and nothing inside the game's
own data folder. If the output folder cannot be created, the app stays quiet
rather than failing the session.

## What still needs a human

Starting a session, choosing a car and track, and driving the reference
corners. Nothing in the tool can do those, and the plan is explicit about
not pretending otherwise.
