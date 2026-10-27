"""Turning a session's measurements into a complaint the playbook can answer.

The rule book is keyed on a symptom: understeer, oversteer, a lockup, a
ride problem, a hot tyre. A human can say those words. A log cannot, so
this module decides them from the measurements -- and it refuses to decide
when the evidence will not carry the weight.

That refusal is the point of requirement R5. A car that understeers and a
driver who turns in early produce the same trace, and a wrong answer
sends the driver to change a setup that was never the problem. So the
gate has two halves.

**Enough laps.** Below four laps the answer is "cannot tell".

**The car's behaviour, or the driving.** The test is what happens to the
symptom when the pace goes up. A car that pushes pushes harder the more
it is pushed, so its symptom is strongest on the quick laps. A driver who
turns in early fights the car and the car slows down, so the symptom that
belongs to the driving is strongest on the slow laps. The same test
separates the two, and it is the same test the kerb strikes had to pass:
the kerb habit is strongest on the slow laps, so it belongs to the
driving, and the balance is strongest on the quick laps, so it belongs to
the car.

Both halves use the median rather than the mean, because a lap that went
wrong is worth a lot to the mean and nothing to the median.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..telemetry.balance import BalanceReport
from ..telemetry.features import SessionAnalysis

#: The laps below which the answer is "cannot tell".
MIN_LAPS = 4

#: The pace variation below which the car and the driver cannot be told apart.
MIN_PACE_VARIATION = 0.01

#: How far the balance may sit from neutral before it counts as a symptom.
BALANCE_TOLERANCE = 0.05

#: How much a measure may fall when the pace goes up before the symptom is
#: judged to belong to the driving rather than to the car.
PACE_TOLERANCE = 0.02

#: How far the measured braking load may sit from the brake bias the car
#: declares, as a fraction of the bias, before it counts as a symptom.
BRAKE_BIAS_TOLERANCE = 0.05


@dataclass(frozen=True)
class Symptom:
    """What the log says the car is doing.

    `persists` says whether the symptom survives the pace. A symptom that
    comes and goes with the driving has no setup change behind it, and the
    rule book says so: those rules carry no candidates, because the honest
    answer is a change of technique.
    """

    symptom_class: str
    phase: str = "any"
    speed_regime: str = "any"
    persists: bool | None = None
    confidence: float = 0.0
    evidence: tuple[str, ...] = ()

    @property
    def is_actionable(self) -> bool:
        """Whether a setup change could answer this symptom."""
        return self.persists is not False


@dataclass(frozen=True)
class Diagnosis:
    """The verdict on a session, and the numbers it was made from.

    `symptoms` holds every symptom that was found, the strongest first. A
    session can show more than one: a car that bottoms out and pushes is
    two findings, and hiding the second because the first was found first
    would be a kind of lying.
    """

    symptoms: tuple[Symptom, ...]
    reason: str
    measurements: tuple[tuple[str, float], ...] = ()

    @property
    def symptom(self) -> Symptom | None:
        """The strongest symptom, or None when nothing was found."""
        return self.symptoms[0] if self.symptoms else None

    @property
    def actionable(self) -> bool:
        """Whether there is a symptom a setup change could answer."""
        return any(symptom.is_actionable for symptom in self.symptoms)


def _median(values: list[float]) -> float | None:
    """The middle value, which a ruined lap cannot move."""
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _halves_by_pace(report: BalanceReport) -> tuple[list, list]:
    """The quicker half of the laps and the slower half."""
    ordered = sorted(report.laps, key=lambda lap: lap.lap_time_s)
    middle = len(ordered) // 2
    return ordered[:middle], ordered[middle:]


def _attribution(report: BalanceReport, name: str) -> tuple[bool | None, float]:
    """Whether a measure belongs to the car, and by how much.

    The measure is compared between the quick half of the laps and the slow
    half. A ratio of one or more means the measure does not fade when the
    pace goes up, which is the car's signature; a ratio below one means it
    fades, which is the driving's.
    """
    fast, slow = _halves_by_pace(report)
    fast_values = [getattr(lap, name) for lap in fast if getattr(lap, name) is not None]
    slow_values = [getattr(lap, name) for lap in slow if getattr(lap, name) is not None]
    if len(fast_values) < 2 or len(slow_values) < 2:
        return None, 0.0
    fast_median = _median([float(value) for value in fast_values])
    slow_median = _median([float(value) for value in slow_values])
    if not fast_median or not slow_median:
        return None, 0.0
    ratio = fast_median / slow_median
    return ratio >= 1.0 - PACE_TOLERANCE, ratio


#: How many standard errors a difference has to clear to count as a result.
SIGNIFICANCE = 2.0

#: How much worse a part of a corner has to be, as a fraction of the other
#: part, before it is worth naming.
PHASE_MARGIN = 0.02

#: Which attribute of a corner holds each phase's ratio.
_PHASE_ATTRIBUTE = {
    "entry": "entry_understeer_ratio",
    "mid_corner": "midcorner_understeer_ratio",
    "exit": "exit_understeer_ratio",
}

#: What the phases are called when the tool talks to the driver.
_PHASE_WORDS = {
    "entry": "turn-in",
    "mid_corner": "mid-corner",
    "exit": "the exit",
}


def _standard_error(values: list[float]) -> float:
    """How much the mean of these values moves by chance."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance) / math.sqrt(len(values))


def _phase_and_regime(report: BalanceReport) -> tuple[str, str, str]:
    """Which part of the corner the car pushes in, and at what speed.

    A car that pushes on turn-in and a car that pushes mid-corner are
    different complaints, and the rule book answers them differently. The
    phases are compared with the same test the car-versus-driver question
    uses: a difference smaller than the scatter of the laps is not a
    result, and the phase stays unnamed.

    The speed regime comes from the corners themselves: the corners the
    game names, split by their own speed, and the regime whose corners push
    more.
    """
    values: dict[str, list[float]] = {}
    for phase, attribute in _PHASE_ATTRIBUTE.items():
        collected = [
            float(value)
            for value in (getattr(lap, attribute) for lap in report.laps)
            if value is not None
        ]
        if len(collected) >= MIN_LAPS:
            values[phase] = collected
    if len(values) < 2:
        return "any", "any", ""

    medians = {phase: _median(collected) for phase, collected in values.items()}
    worst = max(medians, key=lambda phase: medians[phase])
    others = [phase for phase in values if phase != worst]
    if not others:
        return "any", "any", ""
    runner_up = max(others, key=lambda phase: medians[phase])

    # The comparison is paired: the same lap, two parts of it, so what is
    # tested is the difference lap by lap and not two sets of laps.
    differences = []
    for lap in report.laps:
        first = getattr(lap, _PHASE_ATTRIBUTE[worst])
        second = getattr(lap, _PHASE_ATTRIBUTE[runner_up])
        if first is not None and second is not None:
            differences.append(float(first) - float(second))
    if len(differences) < MIN_LAPS:
        return "any", "any", ""
    difference = _median(differences)
    error = _standard_error(differences)
    if difference <= SIGNIFICANCE * error:
        return "any", "any", ""
    # And the difference has to be worth naming: a part of the corner that
    # is a fraction of a percent worse is not a complaint.
    if difference < PHASE_MARGIN * medians[runner_up]:
        return "any", "any", ""

    regime = _regime_of(report, worst)
    evidence = (
        f"the car pushes most on {_PHASE_WORDS[worst]}: "
        f"{medians[worst]:.3f} against {medians[runner_up]:.3f} "
        f"{_PHASE_WORDS[runner_up]}"
    )
    return worst, regime, evidence


def _regime_of(report: BalanceReport, phase: str) -> str:
    """Whether the corners that push most are the slow ones or the fast ones."""
    corners = [corner for lap in report.laps for corner in lap.corners]
    corners = [corner for corner in corners if corner.mean_speed_kmh > 0]
    if len(corners) < 4:
        return "any"
    middle = _median([corner.mean_speed_kmh for corner in corners])

    groups: dict[str, list[float]] = {"low": [], "high": []}
    attribute = {
        "entry": "entry_ratio",
        "mid_corner": "midcorner_ratio",
        "exit": "exit_ratio",
    }[phase]
    for corner in corners:
        ratio = getattr(corner, attribute)
        if ratio is None:
            continue
        group = "low" if corner.mean_speed_kmh < middle else "high"
        groups[group].append(ratio)
    usable = {name: group for name, group in groups.items() if len(group) >= MIN_LAPS}
    if len(usable) < 2:
        return "any"
    low = _median(usable["low"])
    high = _median(usable["high"])
    return "low" if low > high else "high"


def _balance_diagnosis(report: BalanceReport) -> Symptom | None:
    """The car's balance, and whether it belongs to the car."""
    ratios = [
        lap.understeer_ratio for lap in report.laps if lap.understeer_ratio is not None
    ]
    if len(ratios) < 4:
        return None
    balance = _median([float(ratio) for ratio in ratios])
    if balance is None:
        return None
    if abs(balance - 1.0) <= BALANCE_TOLERANCE:
        return None

    belongs_to_car, pace_ratio = _attribution(report, "understeer_ratio")
    if belongs_to_car is None:
        return None

    if balance > 1.0:
        symptom_class = "understeer"
        side = "the front"
    else:
        symptom_class = "oversteer"
        side = "the rear"

    agreeing = sum(
        1 for ratio in ratios if (float(ratio) > 1.0) == (balance > 1.0)
    )
    confidence = agreeing / len(ratios)
    phase, regime, phase_evidence = _phase_and_regime(report)
    evidence = (
        f"{side} axle slides {abs(balance - 1.0) * 100:.0f} % more than the other",
        f"on the quicker half of the laps the measure is {pace_ratio:.2f} of the slower half",
        f"{agreeing} of the {len(ratios)} laps agree",
    )
    if phase_evidence:
        evidence = evidence + (phase_evidence,)
    return Symptom(
        symptom_class=symptom_class,
        phase=phase,
        speed_regime=regime,
        persists=belongs_to_car,
        confidence=confidence,
        evidence=evidence,
    )


def _braking_diagnosis(
    report: BalanceReport, declared_bias: float | None
) -> Symptom | None:
    """Whether the braking is further forward than the car declares."""
    if declared_bias is None:
        return None
    shares = [
        lap.braking_front_share
        for lap in report.laps
        if lap.braking_front_share is not None
    ]
    if len(shares) < 4:
        return None
    measured = _median([float(share) for share in shares])
    if measured is None:
        return None
    declared = declared_bias / 100.0
    if abs(measured - declared) <= BRAKE_BIAS_TOLERANCE:
        return None
    belongs_to_car, pace_ratio = _attribution(report, "braking_front_share")
    if belongs_to_car is None:
        return None
    if measured < declared:
        symptom_class = "braking"
        evidence = (
            f"the front axle carries {measured * 100:.0f} % of the braking load, "
            f"the car declares {declared_bias:.0f} %",
            f"on the quicker half of the laps the measure is {pace_ratio:.2f} of the slower half",
        )
    else:
        symptom_class = "braking"
        evidence = (
            f"the front axle carries {measured * 100:.0f} % of the braking load, "
            f"the car declares {declared_bias:.0f} %",
            f"on the quicker half of the laps the measure is {pace_ratio:.2f} of the slower half",
        )
    return Symptom(
        symptom_class=symptom_class,
        phase="entry",
        persists=belongs_to_car,
        confidence=len(shares) / len(report.laps),
        evidence=evidence,
    )


def _ride_diagnosis(session: SessionAnalysis | None) -> Symptom | None:
    """Whether the car is bottoming out on its stops."""
    if session is None:
        return None
    laps = session.valid_laps
    if len(laps) < 4:
        return None
    bottoming = sum(lap.bottoming_events for lap in laps)
    if not bottoming:
        return None
    return Symptom(
        symptom_class="ride",
        persists=True,
        confidence=min(1.0, bottoming / len(laps)),
        evidence=(
            f"the suspension is at the bottom of its travel {bottoming} times "
            f"over {len(laps)} laps",
        ),
    )


def diagnose(
    report: BalanceReport,
    session: SessionAnalysis | None = None,
    declared_brake_bias: float | None = None,
) -> Diagnosis:
    """Decide what the session says about the car.

    The order matters: the ride is looked at first because it is a fact
    about the car that does not depend on how the driver drove, and then
    the balance, and then the braking.
    """
    laps = len(report.laps)
    if laps < MIN_LAPS:
        return Diagnosis(
            symptoms=(),
            reason=(
                f"only {laps} laps the game counted; {MIN_LAPS} are needed before "
                "the car and the driver can be told apart"
            ),
        )
    if report.pace_variation < MIN_PACE_VARIATION:
        return Diagnosis(
            symptoms=(),
            reason=(
                f"the lap times vary by {report.pace_variation * 100:.2f} %, which is "
                "too little to tell a car that behaves the same from a driver who "
                "behaves the same"
            ),
        )

    measurements = tuple(
        (name, float(value))
        for name, value in (
            ("understeer_ratio", report.understeer_ratio),
            ("front_roll_share", report.front_roll_share),
            ("braking_front_share", report.braking_front_share),
            ("power_rear_slip", report.power_rear_slip),
        )
        if value is not None
    )

    found = [
        symptom
        for symptom in (
            _ride_diagnosis(session),
            _balance_diagnosis(report),
            _braking_diagnosis(report, declared_brake_bias),
        )
        if symptom is not None
    ]
    if not found:
        return Diagnosis(
            symptoms=(),
            reason="nothing in the session points at the car",
            measurements=measurements,
        )

    found.sort(key=lambda symptom: (-symptom.confidence, symptom.symptom_class))
    reasons = []
    if any(symptom.persists is False for symptom in found):
        reasons.append(
            "a symptom is strongest on the slower laps, so that part belongs to the "
            "driving rather than to the car"
        )
    return Diagnosis(
        symptoms=tuple(found),
        reason="; ".join(reasons),
        measurements=measurements,
    )
