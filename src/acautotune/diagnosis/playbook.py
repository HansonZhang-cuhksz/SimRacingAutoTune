"""Turning a complaint into one prescription.

The playbook is the conversation a race engineer has with a driver who says
"the car pushes wide through the hairpin". The engineer does not answer with a
setup file; the engineer answers with a mechanism and a single change, plus
the statement of what would show the change did not work.

Two things decide which rule answers a complaint:

* how specifically the rule matches the complaint -- a rule that names the
  phase the driver named beats a rule that says "anywhere";
* where the rule sits in the global tuning order -- pressures before springs
  before alignment before dampers before aero, because the order the
  parameters are physically coupled in is not the order they are comfortable
  to change in.

The second is a gate, not a preference. `apply_order` enforces it on the
candidates inside a rule, so a rule that lists a wing change before a
pressure change still has the pressure change made first.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .rules import (
    ORDER_AERO,
    ORDER_ALIGNMENT,
    ORDER_DAMPERS,
    ORDER_OTHER,
    ORDER_PRESSURES,
    ORDER_SPRINGS,
    Candidate,
    Rule,
    default_rules,
)

#: How much of a difference the driving alone could have made.
#:
#: The difference of two rounds carries the scatter of both of them, so a
#: difference has to clear twice the scatter of a single round before it is
#: called a result. Two places ask the question -- whether a direction should be
#: offered again, and whether a change should be taken back out of the car --
#: and they ask it of the same numbers, so they use the same limit here rather
#: than each writing the factor down.
LOSS_LIMIT = 2.0

#: Which stage of the tuning discipline a parameter name belongs to.
#:
#: The mapping is by name prefix because the set of parameters differs from
#: car to car: the vocabulary is the only thing every car agrees on.
_PARAMETER_ORDER: tuple[tuple[str, int], ...] = (
    ("PRESSURE", ORDER_PRESSURES),
    ("SPRING_RATE", ORDER_SPRINGS),
    ("ROD_LENGTH", ORDER_SPRINGS),
    ("CAMBER", ORDER_ALIGNMENT),
    ("TOE_OUT", ORDER_ALIGNMENT),
    ("DAMP", ORDER_DAMPERS),
    ("WING", ORDER_AERO),
)


def order_key(parameter: str) -> int:
    """The stage of the global tuning order a parameter belongs to.

    Pressures are 1, springs and ride height are 2, alignment is 3, dampers
    are 4, aerodynamics are 5, and everything else -- gearing, differential,
    electronics, brakes -- is 6.
    """
    name = parameter.strip().upper()
    for prefix, order in _PARAMETER_ORDER:
        if name.startswith(prefix):
            return order
    return ORDER_OTHER


def apply_order(candidates: Sequence[Candidate]) -> tuple[Candidate, ...]:
    """Sort candidates into the global tuning order.

    The sort is stable, so two changes in the same stage keep the order the
    rule listed them in.
    """
    return tuple(sorted(candidates, key=lambda candidate: order_key(candidate.parameter)))


@dataclass(frozen=True)
class Complaint:
    """What the driver said, normalised.

    `context` is free-form -- "at the hairpin", "after five laps", "the rear
    is dancing" -- and is used only to make a match more specific, never to
    exclude one.

    `persists` says whether the symptom survives across laps. A symptom
    that comes and goes follows the driving rather than the car, and the
    rules that say so carry no candidates, because the honest answer for
    those is a change of technique. When a complaint names it, only the
    rules that agree apply.
    """

    symptom_class: str
    phase: str = "any"
    speed_regime: str = "any"
    context: tuple[str, ...] = ()
    persists: bool | None = None


@dataclass(frozen=True)
class Prescription:
    """What the engineer says back.

    Only `first_change` is to be made now. The rest of the candidates are
    what to try if the first one did not work, and `falsifier` is the
    statement of what would show that it did not.
    """

    rule_id: str
    mechanism: str
    candidates: tuple[Candidate, ...]
    falsifier: str
    prerequisites: tuple[str, ...]
    order: int = 6

    @property
    def first_change(self) -> Candidate | None:
        """The one change to make first, or None when there is nothing to change."""
        return self.candidates[0] if self.candidates else None


class Playbook:
    """The rules, and the way a complaint finds its rule."""

    def __init__(self, rules: Sequence[Rule]) -> None:
        self._rules = tuple(rules)

    @property
    def rules(self) -> tuple[Rule, ...]:
        """Every rule the playbook holds."""
        return self._rules

    def match(self, complaint: Complaint) -> tuple[Rule, ...]:
        """The rules that apply to a complaint, most specific first.

        A rule applies when its symptom class is the one complained about,
        and the complaint did not name a phase or a speed regime that the
        rule contradicts. A complaint that says "any" has not named one, so
        every rule of that symptom applies -- but the rule that names the
        phase comes first.

        The order of what comes back is: an exact phase match first, then an
        exact speed regime, then a rule whose keywords the driver actually
        used, then the rule's place in the global tuning order.
        """
        wanted_class = complaint.symptom_class.strip().lower()
        wanted_phase = complaint.phase.strip().lower()
        wanted_speed = complaint.speed_regime.strip().lower()
        context = " ".join(complaint.context).lower()

        matched = [
            rule
            for rule in self._rules
            if rule.symptom_class == wanted_class
            and self._applies(rule.phase, wanted_phase)
            and self._applies(rule.speed_regime, wanted_speed)
            and self._persists(rule, complaint.persists)
        ]
        matched.sort(key=lambda rule: self._match_key(rule, wanted_phase, wanted_speed, context))
        return tuple(matched)

    def prescribe(self, complaint: Complaint) -> Prescription | None:
        """The best rule for a complaint, or None when nothing matches."""
        matched = self.match(complaint)
        if not matched:
            return None

        rule = matched[0]
        return Prescription(
            rule_id=rule.id,
            mechanism=rule.mechanism,
            candidates=self.apply_order(rule.candidates),
            falsifier=rule.falsifier,
            prerequisites=rule.prerequisites,
            order=rule.order,
        )

    def order_key(self, parameter: str) -> int:
        """The stage of the global tuning order a parameter belongs to."""
        return order_key(parameter)

    def apply_order(self, candidates: Sequence[Candidate]) -> tuple[Candidate, ...]:
        """Sort candidates into the global tuning order."""
        return apply_order(candidates)

    @staticmethod
    def _applies(rule_value: str, wanted: str) -> bool:
        """Whether a rule's phase or speed regime can answer the complaint.

        An unspecified complaint ("any") has not excluded anything, and a rule
        that leaves the phase open ("any") fits whatever was asked.
        """
        return wanted == "any" or rule_value == "any" or rule_value == wanted

    @staticmethod
    def _persists(rule: Rule, wanted: bool | None) -> bool:
        """Whether a rule agrees about whether the symptom survives.

        A complaint that says the symptom comes and goes is answered by the
        rules that say the same, and by no others: a rule that prescribes a
        setup change for a symptom that follows the driving is sending the
        driver to change a setup that was never the problem.
        """
        if wanted is None or rule.persists is None:
            return True
        return bool(rule.persists) == bool(wanted)

    @staticmethod
    def _match_key(rule: Rule, wanted_phase: str, wanted_speed: str, context: str) -> tuple:
        phase_specific = 1 if rule.phase == wanted_phase else 0
        speed_specific = 1 if rule.speed_regime == wanted_speed else 0
        keyword_hit = 1 if any(word in context for word in rule.keywords) else 0
        return (-phase_specific, -speed_specific, -keyword_hit, rule.order, rule.id)


@dataclass(frozen=True)
class Plan:
    """The change to make now, and what became of the other candidates.

    A plan with no change is a plan in which every candidate was passed
    over, and the reasons they were passed over are the answer: a driver
    told that nothing can be changed needs to know why, and the reasons are
    the whole of what the tool has to say.

    ``worth_s`` is what the time layer says the change is worth in lap
    time, when the time layer has something to say about it.
    """

    prescription: Prescription | None = None
    change: object | None = None
    candidate: Candidate | None = None
    skipped: tuple[tuple[Candidate, str], ...] = ()
    worth_s: float | None = None

    @property
    def made(self) -> bool:
        """Whether a change was found."""
        return self.change is not None


def refuses_tried(
    atlas: object, car_id: str, track_id: str
) -> Callable[[str, float, float], str | None]:
    """The reason not to offer a change the car has already had, or None.

    Three things are refused. A value the car has already had on this track:
    the answer to it is already known, and the atlas holds it. A change that
    moved nothing in the same direction: the rule's own advice is what
    comes next, and the atlas says what happened. And a change that made
    the car slower in the same direction, however well its mechanism held:
    the lap time is the objective, and a change that cost time is not worth
    repeating.

    The last one is measured against the yardstick the atlas carries: how
    much the lap time of a round moves on its own on this car here. A
    difference smaller than that is the driving, and the driving is not a
    reason to refuse anything. The difference has to clear twice the
    yardstick, because the difference of two rounds carries the scatter of
    both of them.

    The yardstick is the one the rounds measured here reported, and it is
    preferred over the spread of the best laps of every round ever measured
    on this car: the best laps of a round driven by a person and the best
    laps of a round driven by the game's own autopilot are not the same
    thing, and a yardstick made of both measures the two drivers rather
    than the car.
    """
    limit = atlas.pace_limit(car_id, track_id)
    if limit is None:
        scatter = atlas.lap_time_scatter(car_id, track_id)
        limit = None if scatter is None else LOSS_LIMIT * scatter

    def refuse(parameter: str, before: float, after: float) -> str | None:
        found = atlas.find(car_id, track_id, parameter, after)
        if found is not None:
            return (
                f"{parameter} has already been at {after:g} here: {found.verdict} "
                f"on {found.measured_at[:10]}"
            )
        # Every record in this direction is read, and not only the first. The
        # same change is recorded more than once -- a manual check and a round
        # of the loop both write it -- and the records made before the pace was
        # kept have nothing in that field. Reading only the first found a
        # record with no pace and refused a direction the same atlas also held
        # a measured gain for.
        trialled = []
        for response in atlas.history(car_id, track_id, parameter):
            same_direction = (after > before) == (response.after > response.before)
            if not same_direction:
                continue
            trialled.append(response)
        if not trialled:
            return None

        paces = [_pace_of(response) for response in trialled]
        if limit is not None:
            for pace in paces:
                if pace is not None and pace <= -limit:
                    # Some round in this direction made the car quicker by more
                    # than the driving could have made it. That is a reason to
                    # go further, not to stop.
                    return None
            for pace in paces:
                if pace is not None and pace >= limit:
                    return (
                        f"{parameter} was moved on {trialled[0].measured_at[:10]} and the "
                        f"car was {pace:.3f} s a lap slower; it will not be moved again in "
                        f"that direction"
                    )

        if any(response.verdict == "falsified" for response in trialled):
            response = next(
                item for item in trialled if item.verdict == "falsified"
            )
            return (
                f"{parameter} was moved from {response.before:g} to "
                f"{response.after:g} on {response.measured_at[:10]} and "
                f"{response.verdict}; it will not be moved again in that direction"
            )

        if all(pace is None for pace in paces) and any(
            response.verdict == "unclear" for response in trialled
        ):
            response = next(
                item for item in trialled if item.verdict == "unclear"
            )
            return (
                f"{parameter} was moved from {response.before:g} to "
                f"{response.after:g} on {response.measured_at[:10]} and "
                f"{response.verdict}; it will not be moved again in that direction"
            )

        for response in trialled:
            slower = _slower_by(response)
            if slower is not None and (limit is None or slower > limit):
                return (
                    f"{parameter} was moved from {response.before:g} to "
                    f"{response.after:g} on {response.measured_at[:10]} and the car was "
                    f"{slower:.3f} s slower; it will not be moved again in that direction"
                )
        return None

    return refuse


def _slower_by(response: object) -> float | None:
    """How much slower the car was after a change, when both times are known."""
    before = getattr(response, "lap_time_before_s", None)
    after = getattr(response, "lap_time_after_s", None)
    if before is None or after is None:
        return None
    difference = float(after) - float(before)
    return difference if difference > 0 else None


def _pace_of(response: object) -> float | None:
    """What the pace of the two rounds said, in seconds, signed.

    Negative is quicker after the change. This is the measure that can see a
    change the behaviour cannot: the behaviour scatters by about 0.03 lap to
    lap while a click of toe moves it by about 0.014, so a change that worked
    comes out "unclear" on the behaviour as a matter of course.

    Measured on this machine on 29 October: the search refused
    `TOE_OUT_LF` 4 -> 3 because the behaviour was unclear, and the pace of the
    same two rounds said the car was 0.049 s a lap quicker. The search then
    said "nothing more to change" after one round.
    """
    difference = getattr(response, "pace_difference_s", None)
    return None if difference is None else float(difference)


def plan(
    spec: object,
    setup: object,
    diagnosis: object,
    tried: Callable[[str, float, float], str | None] | None = None,
    price: object | None = None,
    measured: dict[str, float] | None = None,
) -> Plan:
    """The first change to make for the symptoms found, in the tuning order.

    The order is a gate and not a preference: every candidate of every rule
    that matched is put in the global tuning order, and the first one that
    can actually be made on this car is the one to make. What became of the
    others is kept, so that the answer can say why they were passed over.

    A plan with no change is one in which every candidate was passed over,
    and it carries the reasons.

    `tried` is asked whether a value has been tried here before, and
    answers with the reason to pass it over. A value the car has already
    had is not offered again: the answer to it is already known.

    `price` is the time layer. It is asked what the change is worth in lap
    time, and a change it says costs more than the lap time moves on its
    own here is passed over as well, because the lap time is the objective.

    `measured` is what a sweep found fastest for an adjustment here, in the
    car's physical units. Where a candidate is about one of those
    adjustments, the change goes to the measured value: the sweep held
    everything else still, so it is a measurement of this car, and a
    measurement beats a rule of thumb.
    """
    from .classify import Diagnosis
    from .prescribe import resolve

    if not isinstance(diagnosis, Diagnosis):
        raise TypeError("the diagnosis must be the engine's own diagnosis")

    book = Playbook(default_rules())
    proposals: list[tuple[int, float, int, Prescription, Candidate]] = []
    for symptom in diagnosis.symptoms:
        prescription = book.prescribe(
            Complaint(
                symptom_class=symptom.symptom_class,
                phase=symptom.phase,
                speed_regime=symptom.speed_regime,
                persists=symptom.persists,
            )
        )
        if prescription is None:
            continue
        for candidate in prescription.candidates:
            proposals.append(
                (
                    book.order_key(candidate.parameter),
                    -symptom.confidence,
                    prescription.order,
                    prescription,
                    candidate,
                )
            )

    proposals.sort(key=lambda item: (item[0], item[1], item[2]))

    skipped: list[tuple[Candidate, str]] = []

    def passes(candidate: Candidate, prescription: Prescription):
        """The change this candidate would make, or the reason it cannot be made."""
        resolution = resolve(spec, setup, candidate, measured)
        if not resolution.made:
            return None, resolution.reason
        if tried is not None:
            reason = tried(
                resolution.change.parameter,
                resolution.change.before_stored,
                resolution.change.after_stored,
            )
            if reason is not None:
                return None, reason
        if price is None:
            return resolution.change, ""
        reason = price.refusal(
            resolution.change.parameter,
            resolution.change.before_stored,
            resolution.change.after_stored,
        )
        if reason is not None:
            return None, reason
        return resolution.change, ""

    # Walk the tuning order a stage at a time. The stage is the gate: the
    # first stage that has any change that can be made is the one the change
    # comes out of, and no later stage is considered while it has one.
    index = 0
    while index < len(proposals):
        stage = proposals[index][0]
        end = index
        while end < len(proposals) and proposals[end][0] == stage:
            end += 1

        # Within the stage, the time layer chooses. Two changes that are both
        # mechanically valid are not equally good, and the one the model says
        # is worth more is the one to spend a stint on. Without a model the
        # rule's own confidence decides, which is what it always did.
        made: list[tuple[float, int, object, Prescription, Candidate, float | None]] = []
        for position in range(index, end):
            _stage, _confidence, order, prescription, candidate = proposals[position]
            change, reason = passes(candidate, prescription)
            if change is None:
                skipped.append((candidate, reason))
                continue
            worth = None if price is None else price.worth(
                change.parameter, change.before_stored, change.after_stored
            )
            # A change the model cannot price is ranked as if it were worth
            # nothing and reported as worth nothing known: the two are not
            # the same statement, and the answer has to keep them apart.
            made.append(
                (
                    0.0 if worth is None else worth,
                    position - index,
                    change,
                    prescription,
                    candidate,
                    worth,
                )
            )

        if made:
            # The best price wins; a change the model has nothing to say
            # about keeps its place behind the ones it can price, and the
            # rule's confidence breaks the tie among those it cannot.
            made.sort(key=lambda item: (item[0], item[1]))
            _key, _position, change, prescription, candidate, worth = made[0]
            return Plan(
                prescription=prescription,
                change=change,
                candidate=candidate,
                skipped=tuple(skipped),
                worth_s=worth,
            )

        index = end
    return Plan(skipped=tuple(skipped))
