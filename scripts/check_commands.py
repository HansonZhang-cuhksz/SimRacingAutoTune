"""Run every command that works without the game, and say which crashed.

The game commands cannot be exercised on a machine that is not driving, but
everything that reads the install, the user's folders and a recorded log can
be. A command that crashes is a command the driver would have found first, so
this is the integration check that is available at any time.

    python scripts/check_commands.py
    python scripts/check_commands.py var/telemetry/ac-20261027-214411.csv

Each command is run in its own process, against the real install. The log a
command is given is the newest one in `var/telemetry` that holds a lap the
game counted, because a log without one is a log every measurement refuses,
and a refusal is the right answer rather than a fault. A log named on the
command line is used instead, which is how this is pointed at a session known
to produce a prescription.

What is checked is that a command either did its work or refused plainly. A
refusal is a command that exits non-zero with a message and no traceback; a
fault is a traceback, nothing printed at all, or the command line's own handler
for an exception it did not expect. That third one is how a crash used to pass
for a refusal here: the handler prints `SomeError: message` and exits 1, which
looks exactly like an honest refusal unless the shape of the message is read.
The exit code is the number of faults.

The one file a check can change is the standing instruction: `diagnose` hands
the driver an instruction and writes it down as the standing one, which is that
command doing its job, and a check of it would leave the project's record
naming a session nobody is going to drive. So it is read before the run and put
back afterwards, and the check says that it did.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TELEMETRY = ROOT / "var" / "telemetry"
STANDING = ROOT / "var" / "instruction.json"
CAR = "bmw_z4_gt3"
TRACK = "magione"

#: How the command line prints an exception it did not expect: the exception's
#: own name, then its message. A refusal is written in words the tool chose and
#: never looks like this.
UNEXPECTED = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception): ", re.MULTILINE
)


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


def put_the_record_back(before: bytes | None) -> bool:
    """Put the standing instruction back the way the check found it.

    A check is not a prescription. `diagnose` writes the instruction because
    that is what handing one to a driver means, so running it here replaces the
    record the loop left, and the next round would then read an instruction
    that names a different session and say so. The file is the project's own
    record and the check has no business keeping what it wrote.
    """
    now = STANDING.read_bytes() if STANDING.is_file() else None
    if now == before:
        return False
    if before is None:
        # The check made the file; it was not there before and is not part of
        # the record.
        STANDING.unlink(missing_ok=True)
    else:
        STANDING.write_bytes(before)
    return True


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    log = Path(given[0]) if given else log_with_a_lap()
    if log is not None and not log.is_file():
        print(f"{log} is not a file, so there is nothing to check the commands against")
        return 1
    if log is None:
        print("no log in var/telemetry holds a counted lap, so the commands that need")
        print("one are skipped: drive a session, or pass one in by hand")
    else:
        print(f"the log the commands are given: {log.name}")
    print()

    before = STANDING.read_bytes() if STANDING.is_file() else None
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
        crashed = "Traceback" in result.stderr or bool(UNEXPECTED.search(result.stdout))
        if crashed:
            state = "CRASHED"
        elif result.returncode != 0:
            state = f"refused ({result.returncode})"
        else:
            state = "ok"
        print(f"  {name:22s} {state:18s} {len(printed):3d} lines")
        if crashed or not printed:
            detail = result.stderr.strip() or result.stdout.strip()
            faults.append((name, result.returncode, detail[-600:]))

    if put_the_record_back(before):
        print(f"\nthe standing instruction in {STANDING} is put back as it was")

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
