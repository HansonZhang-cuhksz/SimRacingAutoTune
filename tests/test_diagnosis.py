"""Tests for the knowledge base: the rules and the playbook.

The rules are data, so the tests here are mostly about the data being
complete and consistent, and about the playbook doing two things properly:
finding the rule that answers a complaint, and keeping the changes inside a
rule in the order the parameters are physically coupled.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from acautotune.diagnosis import (
    Candidate,
    Complaint,
    Playbook,
    Prescription,
    Rule,
    RuleError,
    default_rules,
    load_rules,
    order_key,
)
from acautotune.diagnosis.rules import PHASES, RULES_DIR, SPEED_REGIMES, SYMPTOM_CLASSES

PARAMETER_NAME = re.compile(r"[A-Z][A-Z0-9_]*")

REQUIRED_RULE_FIELDS = (
    "id",
    "symptom",
    "mechanism",
    "candidates",
    "falsifier",
    "prerequisites",
    "order",
)

#: The symptoms the playbook is supposed to be able to answer for.
COVERED_SYMPTOMS = {
    "understeer",
    "oversteer",
    "lockups",
    "braking",
    "thermal",
    "ride",
    "balance",
}


@pytest.fixture(scope="module")
def rules() -> tuple[Rule, ...]:
    return default_rules()


@pytest.fixture(scope="module")
def playbook(rules: tuple[Rule, ...]) -> Playbook:
    return Playbook(rules)


def _candidate(parameter: str) -> Candidate:
    return Candidate(
        parameter=parameter,
        change="softer",
        amount=1,
        expected="the symptom falls",
        counter_effect="the ride gets harsher",
    )


def _rule(rule_id: str, phase: str, order: int = 6) -> Rule:
    return Rule(
        id=rule_id,
        symptom_class="understeer",
        phase=phase,
        speed_regime="any",
        persists=True,
        mechanism="the front axle saturates",
        candidates=(_candidate("ARB_FRONT"),),
        falsifier="if it does not fall, the cause is elsewhere",
        prerequisites=(),
        order=order,
    )


# --- the shipped rules -----------------------------------------------------


def test_every_shipped_rule_file_loads_and_says_everything_it_must(rules) -> None:
    assert len(rules) >= 20

    ids = [rule.id for rule in rules]
    assert len(set(ids)) == len(ids)

    for rule in rules:
        assert rule.id
        assert rule.mechanism.strip()
        assert rule.falsifier.strip()
        assert rule.symptom_class in SYMPTOM_CLASSES
        assert rule.phase in PHASES
        assert rule.speed_regime in SPEED_REGIMES
        assert rule.persists in (True, False)
        assert 1 <= rule.order <= 6
        assert isinstance(rule.prerequisites, tuple)


def test_every_shipped_rule_file_has_the_required_yaml_fields() -> None:
    """The loader must not be more forgiving than the schema."""
    files = sorted(RULES_DIR.glob("*.yaml"))
    assert files

    for path in files:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), path.name
        for field in REQUIRED_RULE_FIELDS:
            assert field in data, f"{path.name} is missing {field}"
        for field in ("class", "phase", "speed_regime", "persists"):
            assert field in data["symptom"], f"{path.name} is missing symptom.{field}"


def test_every_candidate_names_a_plausible_setup_parameter(rules) -> None:
    for rule in rules:
        for candidate in rule.candidates:
            assert PARAMETER_NAME.fullmatch(candidate.parameter), candidate.parameter
            assert candidate.change in (
                "softer",
                "stiffer",
                "more",
                "less",
                "higher",
                "lower",
                "any",
            )
            assert candidate.expected.strip()
            assert candidate.counter_effect.strip()


def test_the_playbook_covers_the_symptoms_it_is_meant_to_answer_for(rules) -> None:
    covered = {rule.symptom_class for rule in rules}
    assert covered >= COVERED_SYMPTOMS

    phases = {rule.phase for rule in rules}
    assert phases >= {"entry", "mid_corner", "exit", "any"}

    regimes = {rule.speed_regime for rule in rules}
    assert regimes >= {"low", "high", "any"}


def test_the_intermittent_symptoms_are_marked_as_driving_faults(rules) -> None:
    """A symptom that comes and goes is the driver's, not the car's."""
    intermittent = [rule for rule in rules if rule.persists is False]
    assert len(intermittent) >= 3

    for rule in intermittent:
        assert rule.candidates == ()
        assert "four laps" in rule.falsifier.lower()
        assert rule.mechanism.strip()


# --- the global tuning order ----------------------------------------------


def test_order_key_orders_pressures_springs_alignment_dampers_and_wings() -> None:
    assert order_key("PRESSURE_LF") == 1
    assert order_key("SPRING_RATE_LF") == 2
    assert order_key("ROD_LENGTH_FL") == 2
    assert order_key("CAMBER_LF") == 3
    assert order_key("TOE_OUT_LF") == 3
    assert order_key("DAMP_LF") == 4
    assert order_key("WING_REAR") == 5
    assert order_key("ARB_FRONT") == 6
    assert order_key("DIFF_PRELOAD") == 6
    assert order_key("BRAKE_BIAS") == 6

    assert order_key("PRESSURE_LF") < order_key("SPRING_RATE_LF")
    assert order_key("SPRING_RATE_LF") < order_key("CAMBER_LF")
    assert order_key("CAMBER_LF") < order_key("DAMP_LF")
    assert order_key("DAMP_LF") < order_key("WING_REAR")


def test_apply_order_puts_a_wing_change_after_a_pressure_change() -> None:
    pressure = _candidate("PRESSURE_LF")
    wing = _candidate("WING_REAR")

    ordered = Playbook(()).apply_order([wing, pressure])

    assert ordered == (pressure, wing)


def test_apply_order_overrides_the_order_a_rule_listed_its_changes_in(rules) -> None:
    """A rule that lists the wing first still has the pressure made first."""
    rule = next(rule for rule in rules if rule.id == "understeer-overall")

    listed = [candidate.parameter for candidate in rule.candidates]
    assert listed.index("WING_REAR") < listed.index("PRESSURE_RL")

    ordered = [candidate.parameter for candidate in Playbook(()).apply_order(rule.candidates)]
    assert ordered.index("PRESSURE_RL") < ordered.index("WING_REAR")


# --- matching a complaint --------------------------------------------------


def test_match_prefers_a_rule_with_an_exact_phase_match_over_a_rule_that_says_any() -> None:
    exact = _rule("understeer-exact", "mid_corner")
    loose = _rule("understeer-loose", "any")
    book = Playbook([loose, exact])

    matched = book.match(Complaint(symptom_class="understeer", phase="mid_corner"))

    assert matched[0] is exact
    assert exact in matched and loose in matched


def test_the_shipped_playbook_prefers_the_rule_that_names_the_phase(playbook) -> None:
    matched = playbook.match(Complaint(symptom_class="understeer", phase="mid_corner"))

    assert matched
    assert matched[0].phase == "mid_corner"
    assert matched[-1].phase == "any"


def test_a_complaint_that_matches_nothing_prescribes_nothing(playbook) -> None:
    complaint = Complaint(symptom_class="transmission")

    assert playbook.match(complaint) == ()
    assert playbook.prescribe(complaint) is None


def test_a_driver_error_rule_is_matched_and_prescribes_no_setup_change(playbook) -> None:
    complaint = Complaint(symptom_class="balance", phase="any", context=("twitchy",))

    prescription = playbook.prescribe(complaint)

    assert isinstance(prescription, Prescription)
    assert prescription.candidates == ()
    assert prescription.first_change is None
    assert "four laps" in prescription.falsifier.lower()


def test_a_prescription_offers_the_first_change_in_the_global_order(playbook) -> None:
    complaint = Complaint(symptom_class="understeer", phase="any")

    prescription = playbook.prescribe(complaint)

    assert prescription is not None
    assert prescription.candidates
    assert prescription.first_change is prescription.candidates[0]
    keys = [order_key(candidate.parameter) for candidate in prescription.candidates]
    assert keys == sorted(keys)


# --- broken rule files -----------------------------------------------------


def test_a_malformed_rule_file_raises_an_error_naming_the_file(tmp_path: Path) -> None:
    broken = tmp_path / "broken-rule.yaml"
    broken.write_text(
        "id: broken\nsymptom:\n  class: understeer\n  phase: any\n",
        encoding="utf-8",
    )

    with pytest.raises(RuleError) as error:
        load_rules(tmp_path)

    assert "broken-rule.yaml" in str(error.value)
    assert "mechanism" in str(error.value)


def test_a_rule_file_that_is_not_valid_yaml_raises_an_error_naming_the_file(tmp_path: Path) -> None:
    broken = tmp_path / "not-yaml.yaml"
    broken.write_text("id: [unclosed\n", encoding="utf-8")

    with pytest.raises(RuleError) as error:
        load_rules(tmp_path)

    assert "not-yaml.yaml" in str(error.value)


def test_a_rule_file_missing_a_symptom_field_names_that_field(tmp_path: Path) -> None:
    broken = tmp_path / "no-speed-regime.yaml"
    broken.write_text(
        "id: broken\n"
        "symptom:\n"
        "  class: understeer\n"
        "  phase: any\n"
        "  persists: true\n"
        "mechanism: because\n"
        "candidates: []\n"
        "falsifier: if not\n"
        "prerequisites: []\n"
        "order: 6\n",
        encoding="utf-8",
    )

    with pytest.raises(RuleError) as error:
        load_rules(tmp_path)

    assert "no-speed-regime.yaml" in str(error.value)
    assert "speed_regime" in str(error.value)
