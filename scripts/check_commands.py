"""Run every command that works without the game, and say which crashed.

The game commands cannot be exercised on a machine that is not driving, but
everything that reads the install, the user's folders and a recorded log can
be. A command that crashes is a command the driver would have found first, so
this is the integration check that is available at any time.

    python scripts/check_commands.py

Each command is run in its own process, against the real install. The log a
command is given is the newest one in `var/telemetry` that holds a lap the
game counted, because a log without one is a log every measurement refuses,
and a refusal is the right answer rather than a fault.

What is checked is that a command either did its work or refused plainly. A
refusal is a command that exits non-zero with a message and no traceback; a
fault is a traceback, or nothing printed at all. The exit code is the number
of faults.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TELEMETRY = ROOT / "var" / "telemetry"
CAR = "bmw_z4_gt3"
TRACK = "magione"


def log_with_a_lap() -> Path | None:
    """The newest log in the telemetry folder that holds a counted lap.

    Newest first, so the commands are checked against the session a person
    would look at. A log that holds no counted lap is one every measurement
    refuses, and checking against it would report honest refusals as faults.
    """
    if not TELEMETRY.is_dir():
        return None

    sys.path.insert(0, str(ROOT / "src"))
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    found = sorted(TELEMETRY.glob("*.csv"), key=lambda path: path.stat().st_mtime)
    for path in reversed(found):
        try:
            if analyse(read_log(path)).valid_laps:
                return path
        except Exception:
            continue
    return None


def commands(log: Path | None) -> list[tuple[str, list[str]]]:
    """Every command that can run without the game, with real arguments."""
    without_a_log = [
        ("paths", ["paths"]),
        ("cars list", ["cars"]),
        ("cars one", ["cars", "--car", CAR]),
        ("tracks list", ["tracks"]),
        ("tracks one", ["tracks", "--track", TRACK]),
        ("setups", ["setups", "--car", CAR, "--track", "generic"]),
        ("bests", ["bests"]),
        ("sessions", ["sessions"]),
        ("telemetry", ["telemetry"]),
        ("atlas", ["atlas", "--car", CAR, "--at", TRACK]),
        ("help", ["--help"]),
    ]
    if log is None:
        return without_a_log
    return without_a_log + [
        ("laps", ["laps"]),
        ("analyse", ["analyse", "--file", str(log)]),
        ("diagnose", ["diagnose", "--file", str(log), "--car", CAR, "--at", TRACK]),
        ("predict", ["predict", "--car", CAR, "--at", TRACK, "--file", str(log)]),
        (
            "predict a change",
            ["predict", "--car", CAR, "--at", TRACK, "--file", str(log), "--set", "WING_2=6"],
        ),
        ("grip", ["grip", "--car", CAR, "--file", str(log)]),
    ]


def main() -> int:
    log = log_with_a_lap()
    if log is None:
        print("no log in var/telemetry holds a counted lap, so the commands that need")
        print("one are skipped: drive a session, or pass one in by hand")
    else:
        print(f"the log the commands are given: {log.name}")
    print()

    faults: list[tuple[str, int, str]] = []
    for name, arguments in commands(log):
        result = subprocess.run(
            [sys.executable, "-m", "acautotune", *arguments],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        printed = [line for line in result.stdout.splitlines() if line.strip()]
        crashed = "Traceback" in result.stderr
        if crashed:
            state = "CRASHED"
        elif result.returncode != 0:
            state = f"refused ({result.returncode})"
        else:
            state = "ok"
        print(f"  {name:22s} {state:18s} {len(printed):3d} lines")
        if crashed or not printed:
            faults.append((name, result.returncode, result.stderr.strip()[:600]))

    print()
    total = len(commands(log))
    if not faults:
        print(f"all {total} commands ran or refused plainly")
        return 0
    print(f"{len(faults)} of {total} command(s) faulted:")
    for name, code, error in faults:
        print(f"  {name}: exit {code}")
        if error:
            print(f"    {error}")
    return len(faults)


if __name__ == "__main__":
    sys.exit(main())
