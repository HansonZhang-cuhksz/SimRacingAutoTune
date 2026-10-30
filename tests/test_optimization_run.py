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
