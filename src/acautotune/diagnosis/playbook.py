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

from collections.abc import Sequence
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
)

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
