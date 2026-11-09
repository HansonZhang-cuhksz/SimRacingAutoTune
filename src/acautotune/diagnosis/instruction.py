from __future__ import annotations

import contextlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# The one standing instruction.
#
# A prescription that asks the driver to drive is a contract, and there is
# only ever one of them. The contract is written down when it is made, and
# the verification reads it, so the thing that is checked is the thing that
# was asked for: the same adjustment, the same direction, the same rule and
# the same prediction.
#
# It is one file, because there is one instruction at a time. A new
# prescription replaces it, and the replaced one is named in the progress
# log, so the history of what was asked for stays in the record rather than
# in a file that grows.

from ..paths import app_root

#: Where the instruction is kept, inside the project's own `var/` folder.
DEFAULT_PATH = app_root() / "var" / "instruction.json"


class InstructionError(RuntimeError):
    """Raised when the standing instruction cannot be read or does not say what it must."""


@dataclass(frozen=True)
class Expectation:
    """One thing the rule says should move, and which way."""

    measure: str
    direction: str


@dataclass(frozen=True)
class Instruction:
    """The standing instruction: what to change, and what should happen.

    `rule_id` is the rule that made the prescription, because the same
    change can be prescribed by several rules and they predict different
    things from it. `log` is the session the prescription was made from,
    which is the session the change is measured against.

    `setup` is the whole setup the car was running when the prescription
    was made. A session that ran something else is not a measurement of
    this change alone, and the tool cannot tell that from the log: the
    game writes down what it ran, and this is the record of what was
    expected.

    `predicted_s` is what the time layer said the change was worth, when it
    had something to say. It is written down with the instruction so that
    the session which follows can score the model itself and not only the
    rule.
    """

    car_id: str
    track_id: str
    rule_id: str
    parameter: str
    before: float
    after: float
    log: str
    written_at: str
    expectations: tuple[Expectation, ...] = ()
    sibling: tuple[str, float, float] | None = None
    expected: str = ""
    counter_effect: str = ""
    setup: dict[str, float] = field(default_factory=dict)
    predicted_s: float | None = None

    @property
    def changes(self) -> tuple[tuple[str, float, float], ...]:
        """Every adjustment the instruction changes, with its before and after."""
        moves = [(self.parameter, self.before, self.after)]
        if self.sibling is not None:
            moves.append(self.sibling)
        return tuple(moves)

    def describes(self, parameter: str, before: float, after: float) -> bool:
        """Whether this instruction is the change being verified."""
        if parameter.strip().upper() != self.parameter.upper():
            return False
        return abs(before - self.before) < 1e-9 and abs(after - self.after) < 1e-9


def says_something_else(
    instruction: Instruction | None,
    parameter: str,
    before: float,
    after: float,
) -> str | None:
    """Why the standing instruction does not describe this change, or None.

    There is only ever one standing instruction, so a check made against a
    change it does not describe is a check of the wrong thing. That is a fact
    about the record and the drive disagreeing, and it is said rather than
    averaged over: a session checked against a prescription nobody made is how
    a tool reports a result for a change that was never asked for.

    No instruction at all is a different case and not a disagreement -- the
    first round of a loop has not written one yet -- so it answers None and the
    caller says so in its own words.
    """
    if instruction is None:
        return None
    if instruction.describes(parameter, before, after):
        return None
    return (
        f"the standing instruction names {instruction.parameter} "
        f"{instruction.before:g} -> {instruction.after:g}, and this change is "
        f"{parameter} {before:g} -> {after:g}. The instruction and the drive "
        f"disagree, and the instruction is the record of what was asked for"
    )


def write(path: Path, instruction: Instruction) -> Path:
    """Write the standing instruction out, so that there is only ever one.

    The file is written to a temporary name in the same folder and then
    moved into place, so a crash cannot leave half an instruction behind.
    """
    document = {
        "car_id": instruction.car_id,
        "track_id": instruction.track_id,
        "rule_id": instruction.rule_id,
        "parameter": instruction.parameter,
        "before": instruction.before,
        "after": instruction.after,
        "log": instruction.log,
        "written_at": instruction.written_at,
        "expectations": [
            {"measure": item.measure, "direction": item.direction}
            for item in instruction.expectations
        ],
        "sibling": (
            {"parameter": instruction.sibling[0], "before": instruction.sibling[1], "after": instruction.sibling[2]}
            if instruction.sibling is not None
            else None
        ),
        "expected": instruction.expected,
        "counter_effect": instruction.counter_effect,
        "setup": dict(instruction.setup),
        "predicted_s": instruction.predicted_s,
    }
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(name).unlink()
        raise
    return path


def retract(path: Path) -> Instruction | None:
    """Take the standing instruction back, and say which one it was.

    An instruction is a contract with the driver, so it is not edited into
    something else. When the change it asked for is undone, the instruction that
    asked for it is removed and named, because a contract left in place would go
    on asking for a change the car no longer has.

    There is only ever one, so removing it leaves no standing instruction, which
    is what `load` reports as no instruction rather than as a broken one.
    """
    standing = load(path)
    if standing is None:
        return None
    path.unlink(missing_ok=True)
    return standing


def load(path: Path) -> Instruction | None:
    """The standing instruction, or None when there is not one yet.
    A file that is there but cannot be read is an error: a broken
    instruction that is quietly treated as no instruction would let the
    tool check a change nobody asked for.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise InstructionError(f"cannot read the instruction at {path}: {error}") from error

    if not raw.strip():
        return None

    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        raise InstructionError(
            f"the instruction at {path} is not valid JSON: {error}"
        ) from error
    if not isinstance(document, dict):
        raise InstructionError(f"the instruction at {path} must be a JSON object")

    try:
        sibling = document.get("sibling")
        return Instruction(
            car_id=_text(document, "car_id", path),
            track_id=_text(document, "track_id", path),
            rule_id=_text(document, "rule_id", path),
            parameter=_text(document, "parameter", path),
            before=_number(document, "before", path),
            after=_number(document, "after", path),
            log=_text(document, "log", path),
            written_at=_text(document, "written_at", path),
            expectations=tuple(
                Expectation(
                    measure=_text(item, "measure", path),
                    direction=_text(item, "direction", path),
                )
                for item in document.get("expectations", [])
            ),
            sibling=(
                (
                    _text(sibling, "parameter", path),
                    _number(sibling, "before", path),
                    _number(sibling, "after", path),
                )
                if isinstance(sibling, dict)
                else None
            ),
            expected=str(document.get("expected", "")),
            counter_effect=str(document.get("counter_effect", "")),
            setup=_setup(document.get("setup"), path),
            predicted_s=_optional_number(document.get("predicted_s"), path),
        )
    except (AttributeError, TypeError) as error:
        raise InstructionError(f"the instruction at {path} is not shaped as it must be: {error}") from error


def _setup(value: object, path: Path) -> dict[str, float]:
    """The setup the instruction expected, when it recorded one."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InstructionError(f"the instruction at {path} needs 'setup' to be an object")
    setup: dict[str, float] = {}
    for key, number in value.items():
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise InstructionError(
                f"the instruction at {path} needs a number for the setup value {key!r}"
            )
        setup[str(key).upper()] = float(number)
    return setup


def _text(entry: dict, key: str, path: Path) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InstructionError(f"the instruction at {path} needs a text {key!r}")
    return value.strip()


def _number(entry: dict, key: str, path: Path) -> float:
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InstructionError(f"the instruction at {path} needs a number {key!r}")
    return float(value)


def _optional_number(value: object, path: Path) -> float | None:
    """A number the instruction may or may not carry.

    An older instruction was written before the time layer existed, and it
    has no prediction in it. That is an absence and not a fault, so it reads
    as no prediction rather than as a broken file.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InstructionError(
            f"the instruction at {path} needs a number for 'predicted_s' or nothing"
        )
    return float(value)
