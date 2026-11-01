import json
from pathlib import Path

from tests.test_optimizer import _space

from acautotune.optimization.optimizer import Prediction
from acautotune.optimization.run import optimize
from acautotune.optimization.search import Measurement


def test_optimize_writes_winner_and_evidence(tmp_path: Path, monkeypatch):
    space = _space()
    def objective(point):
        return 70.0 + (point.values[0] - 2.0) ** 2
    monkeypatch.setattr(
        "acautotune.optimization.session.measurement_from_session",
        lambda point, _session, confidence: Measurement(point, objective(point), 0.01, 8, confidence),
    )
    artifact = optimize(
        space,
        apply_setup=lambda _point: None,
        drive_session=lambda _point: object(),
        predictor=lambda point: Prediction(objective(point), 0.01),
        setup_path=tmp_path / "best.ini",
        evidence_path=tmp_path / "evidence.json",
        max_evaluations=4,
    )
    assert artifact.setup_path.is_file()
    assert artifact.evidence_path.is_file()
    assert artifact.run.incumbent.point.values[0] == 2.0
    evidence = json.loads(artifact.evidence_path.read_text(encoding="utf-8"))
    assert len(evidence["proposals"]) == len(artifact.run.proposals)
    assert evidence["restorations"] == [list(point.values) for point in artifact.run.restorations]
    # The setup handed to the driver and the stints that produced no
    # measurement are part of the record, not only the numbers. A run with no
    # judge hands over the quickest measured setup.
    assert "chosen" in evidence
    assert "skipped" in evidence
    assert evidence["chosen"]["point"] == evidence["incumbent"]["point"]


def test_a_run_that_stops_still_leaves_what_it_measured(tmp_path: Path, monkeypatch):
    """Measured on this machine: a run measured five stints and stopped on a
    sixth it could not measure, and because the evidence was written once at
    the end, forty minutes of driving left nothing behind."""
    space = _space()
    evidence_path = tmp_path / "evidence.json"
    written: list[dict] = []

    def measurement(point, _session, confidence):
        if evidence_path.exists():
            written.append(json.loads(evidence_path.read_text(encoding="utf-8")))
        if len(written) >= 2:
            raise RuntimeError("the session could not be started")
        return Measurement(point, 70.0, 0.01, 8, confidence)

    monkeypatch.setattr(
        "acautotune.optimization.session.measurement_from_session", measurement
    )
    import pytest

    with pytest.raises(RuntimeError, match="could not be started"):
        optimize(
            space,
            apply_setup=lambda _point: None,
            drive_session=lambda _point: object(),
            predictor=lambda point: Prediction(70.0, 0.01),
            setup_path=tmp_path / "best.ini",
            evidence_path=evidence_path,
            max_evaluations=4,
        )

    assert evidence_path.exists(), "the measured stints left nothing behind"
    document = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert document["partial"] is True
    assert len(document["measurements"]) >= 1
    # Everything already on disk while the run was going was marked partial.
    assert all(item["partial"] for item in written)
