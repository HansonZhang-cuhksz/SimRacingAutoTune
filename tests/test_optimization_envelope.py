import json
from pathlib import Path

import pytest
from tests.test_optimizer import _space

from acautotune.optimization.bounds import (
    lipschitz_region_bounds,
    load_validated_sensitivity_envelope,
    tightest_region_bounds,
)
from acautotune.optimization.envelope import (
    build_envelope,
    certifiable_epsilon,
    estimate_sensitivities,
    lower_bound_at,
    measurements_from_sweep,
    merge_measurements,
    read_evidence_measurements,
    validate_envelope,
)
from acautotune.optimization.search import (
    Measurement,
    SearchSpaceError,
    certify,
)


def _measured(space, pressure, spring, mean, radius=0.05):
    return Measurement(
        space.point({"PRESSURE_LF": pressure, "SPRING_RATE_LF": spring}),
        mean,
        radius,
        8,
        0.99,
    )


def _five_points(space):
    """A car whose lap time is linear in both parameters.

    True slopes: 0.3 s per pressure unit, 0.5 s per spring unit, 70.8 s at
    the baseline. The measured points put three values of each parameter on
    the board, so holding any one out still leaves a pair for every axis.
    """
    return (
        _measured(space, 1.0, 1.0, 70.8),
        _measured(space, 0.0, 1.0, 70.5),
        _measured(space, 2.0, 1.0, 71.1),
        _measured(space, 1.0, 0.0, 70.3),
        _measured(space, 1.0, 2.0, 71.3),
    )


def test_the_estimate_takes_the_largest_inflated_pair_slope():
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)
    softer = _measured(space, 1.0, 0.0, 71.0, radius=0.0)

    estimates = estimate_sensitivities(space, (baseline, harder, softer))

    assert estimates["PRESSURE_LF"] == pytest.approx(0.8)
    assert estimates["SPRING_RATE_LF"] == pytest.approx(1.1)


def test_the_margin_scales_the_estimate_up_and_never_down():
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)
    softer = _measured(space, 1.0, 0.0, 71.0, radius=0.0)

    estimates = estimate_sensitivities(space, (baseline, harder, softer), margin=2.0)

    assert estimates["PRESSURE_LF"] == pytest.approx(1.6)
    with pytest.raises(SearchSpaceError, match="at least 1"):
        estimate_sensitivities(
            space, (baseline, harder, softer), margin=0.5
        )


def test_a_parameter_without_a_measured_pair_gets_no_invented_sensitivity():
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)

    with pytest.raises(SearchSpaceError, match="SPRING_RATE_LF"):
        estimate_sensitivities(space, (baseline, harder))


def test_validation_passes_when_every_held_out_check_holds():
    space = _space()

    assert validate_envelope(space, _five_points(space)) == ()


def test_validation_refutes_an_envelope_a_held_out_lap_breaks():
    space = _space()
    points = _five_points(space) + (_measured(space, 2.0, 2.0, 68.0),)

    violations = validate_envelope(space, points)

    assert len(violations) == 1
    assert violations[0].point == space.point(
        {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0}
    )
    assert violations[0].lower_bound_s > violations[0].measured_lower_s


def test_validation_refuses_evidence_too_sparse_to_check_against():
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)

    with pytest.raises(SearchSpaceError, match="held out"):
        validate_envelope(space, (baseline, harder))


def test_build_refuses_to_package_a_refuted_envelope():
    space = _space()
    points = _five_points(space) + (_measured(space, 2.0, 2.0, 68.0),)

    with pytest.raises(SearchSpaceError, match="refuted"):
        build_envelope(
            space,
            points,
            track_id="test_track",
            driver="project_reference_ai",
        )


def test_a_built_envelope_loads_covers_the_grid_and_certifies(tmp_path: Path):
    space = _space()
    measurements = _five_points(space)
    document = build_envelope(
        space,
        measurements,
        track_id="test_track",
        driver="project_reference_ai",
    )
    path = tmp_path / "envelope.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    sensitivities = load_validated_sensitivity_envelope(
        path,
        car_id="test_car",
        track_id="test_track",
        driver="project_reference_ai",
    )
    regions = lipschitz_region_bounds(space, measurements, sensitivities)
    # Full attribution gives every differing axis the whole rise, so the
    # bound is deliberately weaker than the single-parameter estimate; the
    # tolerance has to clear that.
    certificate = certify(
        space,
        measurements,
        regions,
        epsilon_s=1.5,
        confidence=0.95,
    )

    assert sensitivities == document["sensitivities"]
    assert len(regions) == 1
    assert regions[0].candidate_count == space.candidate_count - 5
    assert all(region.validated for region in regions)
    assert certificate.status == "certified_epsilon_optimal"
    assert certificate.unexplored_count == space.candidate_count - 5


def test_the_loader_refuses_a_run_with_less_noise_than_the_validation(tmp_path: Path):
    space = _space()
    document = build_envelope(
        space,
        _five_points(space),
        track_id="test_track",
        driver="project_reference_ai",
        noise_radius_s=0.2,
    )
    path = tmp_path / "envelope.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(SearchSpaceError, match="noise allowance"):
        load_validated_sensitivity_envelope(
            path,
            car_id="test_car",
            track_id="test_track",
            driver="project_reference_ai",
            noise_radius_s=0.1,
        )
    assert load_validated_sensitivity_envelope(
        path,
        car_id="test_car",
        track_id="test_track",
        driver="project_reference_ai",
        noise_radius_s=0.3,
    )


def test_reading_evidence_checks_identity_and_shape(tmp_path: Path):
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)
    document = {
        "car_id": "test_car",
        "track_id": "test_track",
        "driver": "project_reference_ai",
        "measurements": [
            {
                "point": list(measurement.point.values),
                "mean_lap_s": measurement.mean_lap_s,
                "radius_s": measurement.radius_s,
                "laps": measurement.laps,
                "confidence": measurement.confidence,
            }
            for measurement in (baseline, harder)
        ],
    }
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    found = read_evidence_measurements(
        path,
        space=space,
        car_id="test_car",
        track_id="test_track",
        driver="project_reference_ai",
    )
    assert found == (baseline, harder)

    with pytest.raises(SearchSpaceError, match="track_id='other_track'"):
        read_evidence_measurements(
            path,
            space=space,
            car_id="test_car",
            track_id="other_track",
            driver="project_reference_ai",
        )


def test_reading_evidence_refuses_a_point_outside_the_search_grid(tmp_path: Path):
    space = _space()
    document = {
        "car_id": "test_car",
        "track_id": "test_track",
        "driver": "project_reference_ai",
        "measurements": [
            {
                "point": [1.0, 5.0],
                "mean_lap_s": 70.0,
                "radius_s": 0.1,
                "laps": 8,
                "confidence": 0.99,
            }
        ],
    }
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(SearchSpaceError, match="search values"):
        read_evidence_measurements(
            path,
            space=space,
            car_id="test_car",
            track_id="test_track",
            driver="project_reference_ai",
        )


def test_the_lower_bound_is_the_strongest_anchor_claim():
    space = _space()
    baseline = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    harder = _measured(space, 2.0, 1.0, 70.6, radius=0.1)
    softer = _measured(space, 1.0, 0.0, 71.0, radius=0.0)
    corner = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 0.0})

    bound = lower_bound_at(
        space,
        {"PRESSURE_LF": 0.8, "SPRING_RATE_LF": 1.1},
        (baseline, harder, softer),
        corner,
    )

    from_the_springs = 71.0 - 0.8 * 1.0
    from_the_pressure = 70.6 - 0.1 - 1.1 * 1.0
    assert bound == pytest.approx(max(from_the_springs, from_the_pressure))


def test_a_pair_differing_in_two_parameters_gives_each_axis_an_equal_share():
    space = _space()
    first = _measured(space, 1.0, 1.0, 70.0, radius=0.0)
    second = _measured(space, 2.0, 2.0, 71.0, radius=0.0)

    estimates = estimate_sensitivities(space, (first, second))

    # The rise is shared between the two differing axes: each carries half
    # the reach, which is the least attribution that still pays for the
    # pair (share * d summed over both axes equals the rise).
    assert estimates["PRESSURE_LF"] == pytest.approx(0.5)
    assert estimates["SPRING_RATE_LF"] == pytest.approx(0.5)


def _sweep(base, driver, points):
    from acautotune.diagnosis.atlas import SweepRecord

    return SweepRecord(
        car_id="test_car",
        track_id="test_track",
        parameter="PRESSURE_LF",
        measured_at="2026-11-01T00:00:00",
        points=points,
        base=base,
        driver=driver,
    )


def test_a_sweep_rebuilds_into_full_measured_setups():
    from acautotune.diagnosis.atlas import Swept

    space = _space()
    record = _sweep(
        {"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0},
        "project_reference_ai",
        (
            Swept(
                value=23.0,
                best_lap_s=71.0,
                laps=4,
                stored={"PRESSURE_LF": 2.0},
                steady_laps=(71.0, 71.1, 71.2, 71.1),
            ),
        ),
    )

    found, notes = measurements_from_sweep(
        space, record, driver="project_reference_ai"
    )

    assert notes == ()
    assert len(found) == 1
    assert found[0].point == space.point(
        {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 1.0}
    )
    assert found[0].mean_lap_s == pytest.approx(71.1)


def test_a_sweep_with_no_driver_no_base_or_too_few_laps_is_left_out():
    from acautotune.diagnosis.atlas import Swept

    space = _space()
    driverless = _sweep(
        {"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0},
        "",
        (),
    )
    found, notes = measurements_from_sweep(
        space, driverless, driver="project_reference_ai"
    )
    assert found == ()
    assert len(notes) == 1

    other_driver = _sweep(
        {"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0},
        "someone_else",
        (),
    )
    found, notes = measurements_from_sweep(space, other_driver, driver="project_reference_ai")
    assert found == ()
    assert len(notes) == 1

    baseless = _sweep({}, "project_reference_ai", ())
    found, notes = measurements_from_sweep(
        space, baseless, driver="project_reference_ai"
    )
    assert found == ()
    assert len(notes) == 1

    sparse = _sweep(
        {"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0},
        "project_reference_ai",
        (
            Swept(
                value=23.0,
                laps=2,
                stored={"PRESSURE_LF": 2.0},
                steady_laps=(71.0, 71.2),
            ),
        ),
    )
    found, notes = measurements_from_sweep(space, sparse, driver="project_reference_ai")
    assert found == ()
    assert len(notes) == 1


def test_merging_measurement_sets_keeps_the_first_of_a_duplicated_setup():
    space = _space()
    first = Measurement(space.baseline, 70.0, 0.1, 8, 0.99)
    again = Measurement(space.baseline, 70.2, 0.1, 8, 0.99)
    other = _measured(space, 2.0, 1.0, 70.6, radius=0.1)

    merged, notes = merge_measurements((first, other), (again,))

    assert merged == (first, other)
    assert len(notes) == 1


def test_the_certifiable_epsilon_is_the_incumbents_worst_against_the_bound():
    space = _space()
    measurements = _five_points(space)
    document = build_envelope(
        space,
        measurements,
        track_id="test_track",
        driver="project_reference_ai",
    )

    epsilon = certifiable_epsilon(
        space, measurements, document["sensitivities"]
    )

    # The gap is the incumbent's slowest plausible lap against the best claim
    # anything unmeasured still allows — the weakest region's promise, since
    # a faster setup can only exist where the bound is most permissive.
    incumbent = min(measurements, key=lambda measurement: measurement.mean_lap_s)
    regions = tightest_region_bounds(space, measurements, document["sensitivities"])
    fastest_still_possible = min(region.lower_bound_s for region in regions)
    assert epsilon == pytest.approx(incumbent.upper_s - fastest_still_possible)


def test_certifiable_epsilon_needs_measurements():
    space = _space()

    assert certifiable_epsilon(space, (), {"PRESSURE_LF": 0.1, "SPRING_RATE_LF": 0.1}) is None
