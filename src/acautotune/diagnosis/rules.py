"""The mechanic's playbook, stored as data.

A rule is one symptom and what to do about it: the mechanism behind it, the
setup changes that could address it, and -- the part that makes it worth
having -- a falsifier, a statement of what would prove the rule wrong.

The rules live in YAML files under `diagnosis/rules/` rather than in Python,
because the knowledge is the thing that changes. A mechanic who disagrees with
a rule should be able to edit the rule, not ask a programmer.

Every rule must say:

* `id` -- a stable name, unique across the directory
* `symptom` -- `class`, `phase`, `speed_regime` and `persists`
* `mechanism` -- why the car does this
* `candidates` -- the changes that could address it, each with the signature
  the change is expected to produce and the cost of making it
* `falsifier` -- what would prove the rule wrong
* `prerequisites` -- what must be true before the rule applies
* `order` -- where the rule sits in the global tuning order

Two conventions are worth stating plainly.

The `change` verb on a candidate is deliberately coarse (`softer`, `stiffer`,
`more`, `less`, `higher`, `lower`, `any`): which direction "more" means
depends on the parameter and on the car, so the direction is spelled out in
the candidate's own `expected` text, where the mechanic reads it.

The `amount` is in the parameter's own unit -- one click for a click-index
parameter, the parameter's declared unit for a physical one. It is never a
percentage of the range, because the range differs from car to car. A
candidate may say `amount_unit: physical` to ask for the amount in the
declared unit of a parameter that stores a click index; without it, the
amount of a click-index parameter counts clicks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

#: Where the shipped rules live.
RULES_DIR = Path(__file__).parent / "rules"

#: The symptom vocabulary a rule may use.
SYMPTOM_CLASSES = (
    "understeer",
    "oversteer",
    "lockups",
    "over_rotation",
    "braking",
    "thermal",
    "ride",
    "balance",
    "damper",
)

#: Where in the corner the symptom shows up.
PHASES = ("entry", "mid_corner", "exit", "any")

#: The speed band the symptom belongs to.
SPEED_REGIMES = ("low", "medium", "high", "any")

#: The verbs a candidate may use to describe a change.
CHANGE_VERBS = ("softer", "stiffer", "more", "less", "higher", "lower", "any")

#: The units an amount may be given in.
AMOUNT_UNITS = ("click", "physical")

#: The ways a measure may move.
DIRECTIONS = ("falls", "rises")


@dataclass(frozen=True)
class Signature:
    """What a change is expected to move, and which way.

    The `expected` prose says what should happen. This says what to look
    at, so that the claim can be checked against a measurement instead of
    being taken on trust. A change with no signature cannot be verified,
    and the tool says so rather than pretending.
    """

    measure: str
    direction: str

# The stages of the global tuning discipline.
ORDER_PRESSURES = 1
ORDER_SPRINGS = 2
ORDER_ALIGNMENT = 3
ORDER_DAMPERS = 4
ORDER_AERO = 5
ORDER_OTHER = 6

_REQUIRED_FIELDS = (
    "id",
    "symptom",
    "mechanism",
    "candidates",
    "falsifier",
    "prerequisites",
    "order",
)
_REQUIRED_SYMPTOM_FIELDS = ("class", "phase", "speed_regime", "persists")
_REQUIRED_CANDIDATE_FIELDS = ("parameter", "change", "expected", "counter_effect")

_PARAMETER_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


class RuleError(ValueError):
    """Raised when a rule file cannot be read or does not say what it must say."""


@dataclass(frozen=True)
class Candidate:
    """One setup change a rule proposes.

    `expected` is the signature the change should produce in the telemetry,
    and `counter_effect` is what it costs. A change without a signature cannot
    be checked, and a change without a cost is a lie.
    """

    parameter: str
    change: str
    amount: float | None = None
    expected: str = ""
    counter_effect: str = ""
    amount_unit: str = "click"
    signature: tuple[Signature, ...] = ()


@dataclass(frozen=True)
class Rule:
    """One symptom and what to do about it.

    `persists` says whether the symptom survives across laps. A symptom that
    comes and goes follows the driving rather than the car, and for those the
    honest prescription is a technique change -- so `candidates` is empty and
    the advice sits in `mechanism`.
    """

    id: str
    symptom_class: str
    phase: str
    speed_regime: str
    persists: bool | None
    mechanism: str
    candidates: tuple[Candidate, ...]
    falsifier: str
    prerequisites: tuple[str, ...]
    order: int
    keywords: tuple[str, ...] = ()


def load_rules(directory: Path) -> tuple[Rule, ...]:
    """Read every rule file in a directory, in file-name order.

    A file that is not valid YAML, or that is missing a field, raises
    `RuleError` naming the file and the field: a playbook that silently skips
    a broken rule is a playbook that quietly stops giving advice.
    """
    if not directory.is_dir():
        raise RuleError(f"no rule directory at {directory}")

    rules: list[Rule] = []
    for path in sorted(directory.glob("*.yaml")):
        rules.append(_load_rule(path))
    return tuple(rules)


def default_rules() -> tuple[Rule, ...]:
    """The rules that ship with the tool."""
    return load_rules(RULES_DIR)


def _load_rule(path: Path) -> Rule:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RuleError(f"{path.name}: cannot read the rule file: {error}") from error

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise RuleError(f"{path.name}: is not valid YAML: {error}") from error

    if not isinstance(data, dict):
        raise RuleError(f"{path.name}: a rule must be a mapping, not {type(data).__name__}")

    for field in _REQUIRED_FIELDS:
        if field not in data:
            raise RuleError(f"{path.name}: missing required field {field!r}")

    symptom = data["symptom"]
    if not isinstance(symptom, dict):
        raise RuleError(f"{path.name}: field 'symptom' must be a mapping")
    for field in _REQUIRED_SYMPTOM_FIELDS:
        if field not in symptom:
            raise RuleError(f"{path.name}: missing required field 'symptom.{field}'")

    rule_id = _text(path, data["id"], "id")
    symptom_class = _choice(path, symptom["class"], SYMPTOM_CLASSES, "symptom.class")
    phase = _choice(path, symptom["phase"], PHASES, "symptom.phase")
    speed_regime = _choice(path, symptom["speed_regime"], SPEED_REGIMES, "symptom.speed_regime")

    persists = symptom["persists"]
    if persists is not None and not isinstance(persists, bool):
        raise RuleError(f"{path.name}: field 'symptom.persists' must be true or false")

    mechanism = _text(path, data["mechanism"], "mechanism")
    falsifier = _text(path, data["falsifier"], "falsifier")

    candidates = data["candidates"]
    if not isinstance(candidates, list):
        raise RuleError(f"{path.name}: field 'candidates' must be a list")
    parsed_candidates = tuple(
        _load_candidate(path, index, entry) for index, entry in enumerate(candidates)
    )

    prerequisites = data["prerequisites"]
    if not isinstance(prerequisites, list):
        raise RuleError(f"{path.name}: field 'prerequisites' must be a list")
    parsed_prerequisites = tuple(_text(path, entry, "prerequisites") for entry in prerequisites)

    order = data["order"]
    if not isinstance(order, int) or isinstance(order, bool):
        raise RuleError(f"{path.name}: field 'order' must be a whole number")

    keywords = data.get("keywords", [])
    if not isinstance(keywords, list):
        raise RuleError(f"{path.name}: field 'keywords' must be a list")
    parsed_keywords = tuple(str(word).strip().lower() for word in keywords if str(word).strip())

    return Rule(
        id=rule_id,
        symptom_class=symptom_class,
        phase=phase,
        speed_regime=speed_regime,
        persists=persists,
        mechanism=mechanism,
        candidates=parsed_candidates,
        falsifier=falsifier,
        prerequisites=parsed_prerequisites,
        order=order,
        keywords=parsed_keywords,
    )


def _load_candidate(path: Path, index: int, entry: object) -> Candidate:
    where = f"candidates[{index}]"
    if not isinstance(entry, dict):
        raise RuleError(f"{path.name}: field {where} must be a mapping")
    for field in _REQUIRED_CANDIDATE_FIELDS:
        if field not in entry:
            raise RuleError(f"{path.name}: missing required field '{where}.{field}'")

    parameter = _text(path, entry["parameter"], f"{where}.parameter")
    if not _PARAMETER_NAME.fullmatch(parameter):
        raise RuleError(
            f"{path.name}: field '{where}.parameter' must be an upper-case setup "
            f"parameter name, not {parameter!r}"
        )

    change = _choice(path, entry["change"], CHANGE_VERBS, f"{where}.change")

    amount = entry.get("amount")
    if amount is not None and not isinstance(amount, int | float):
        raise RuleError(f"{path.name}: field '{where}.amount' must be a number")

    amount_unit = _choice(
        path,
        entry.get("amount_unit", "click"),
        AMOUNT_UNITS,
        f"{where}.amount_unit",
    )

    expected = _text(path, entry["expected"], f"{where}.expected")
    counter_effect = _text(path, entry["counter_effect"], f"{where}.counter_effect")

    signature = _load_signature(path, entry.get("signature", []), where)

    return Candidate(
        parameter=parameter,
        change=change,
        amount=float(amount) if amount is not None else None,
        expected=expected,
        counter_effect=counter_effect,
        amount_unit=amount_unit,
        signature=signature,
    )


def _load_signature(path: Path, value: object, where: str) -> tuple[Signature, ...]:
    """The signature of a candidate: what it should move, and which way."""
    if not isinstance(value, list):
        raise RuleError(f"{path.name}: field '{where}.signature' must be a list")
    parsed = []
    for index, entry in enumerate(value):
        spot = f"{where}.signature[{index}]"
        if not isinstance(entry, dict):
            raise RuleError(f"{path.name}: field '{spot}' must be a mapping")
        measure = _text(path, entry.get("measure"), f"{spot}.measure")
        direction = _choice(path, entry.get("direction"), DIRECTIONS, f"{spot}.direction")
        parsed.append(Signature(measure=measure, direction=direction))
    return tuple(parsed)


def _text(path: Path, value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RuleError(f"{path.name}: field {field!r} must be a non-empty string")
    return value.strip()


def _choice(path: Path, value: object, allowed: tuple[str, ...], field: str) -> str:
    if not isinstance(value, str):
        raise RuleError(f"{path.name}: field {field!r} must be one of {', '.join(allowed)}")
    chosen = value.strip().lower()
    if chosen not in allowed:
        raise RuleError(
            f"{path.name}: field {field!r} must be one of {', '.join(allowed)}, not {chosen!r}"
        )
    return chosen
