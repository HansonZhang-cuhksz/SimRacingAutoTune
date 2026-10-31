"""The response atlas: what this car did when it was told to change.

The tool prescribes one setup change at a time, and then has to find out
whether the change did what it said it would. That question needs a memory:
per car and track, a record of every attempt, what was predicted, what was
measured, and whether the prediction held.

The atlas is that memory, and it is deliberately dumb. It stores what was
tried and what happened; it does not reason about it. Deciding what a
response means belongs to the diagnosis layer, and keeping the two apart is
what stops the tool from learning folklore instead of physics.

The store is append-only, and one file holds one car and track. Nothing is
edited or removed, because a falsified response is still evidence: it is
the record of a hypothesis that did not survive contact with the track, and
the next prescription has to be able to see it.

The file is written atomically -- a temporary file in the same directory,
then a replace -- so that a crash cannot leave half an atlas behind. An
atlas that lost its tail is worse than no atlas, because it looks like a
complete history of a car that was never fully measured.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

#: The words a verdict may take: the prediction held, the prediction held
#: for the measures that moved but not for all of them, the prediction did
#: not hold, or there was not enough measured to say.
VERDICTS = ("confirmed", "partly confirmed", "falsified", "unclear")

#: How many decimal places the numbers are rounded to when written, so that
#: writing the same measurement twice does not churn the file.
PRECISION = 6


class AtlasError(RuntimeError):
    """Raised when an atlas file cannot be read or does not say what it must."""


@dataclass(frozen=True)
class Measure:
    """One watched quantity, before and after a change.

    A measure is what the tool looked at to decide whether the prediction
    held: the understeer ratio, the front braking share, the roll rate.
    The name is the feature's own name, so the measure can be traced back
    to the telemetry it came from.
    """

    name: str
    before: float
    after: float


@dataclass(frozen=True)
class Response:
    """One recorded change, and what the car did about it.

    `before` and `after` are the *stored* values of the adjustment, in
    whatever representation the car declares for it, because that is what
    the setup file held and what a later prescription has to compare
    against.

    `rule_id` is the rule whose prediction was tested. The same change can
    be prescribed by different rules for different symptoms, and the rules
    predict different things from it, so a response without the rule does
    not say what was being checked.

    The lap time and the pace are what the change was worth, and the pace
    is what says whether the change can be believed at all: a car that
    went faster because the driver drove better is not a confirmed
    hypothesis. Either may be `None`, because the tool does not always have
    a lap time -- a verification run over two reference corners has none.

    `verdict` is the answer to the one question the atlas exists to answer:
    did the predicted signature appear? "confirmed" means it did,
    "falsified" means it did not, and "unclear" means the measurement was
    not there to say.

    `predicted_s` is what the time layer said the change was worth, and
    `prediction_verdict` is what came of that prediction against the lap
    time's own scatter: "held", "failed" or "unscored". They are kept
    because a prediction that is never scored is advice that cannot be
    wrong, and the model has to be held to what it said across the rounds
    that tested it.
    """

    car_id: str
    track_id: str
    rule_id: str
    parameter: str
    before: float
    after: float
    measured_at: str
    measures: tuple[Measure, ...] = ()
    lap_time_before_s: float | None = None
    lap_time_after_s: float | None = None
    pace_before: float | None = None
    pace_after: float | None = None
    lap_time_median_before_s: float | None = None
    lap_time_median_after_s: float | None = None
    laps_before: int | None = None
    laps_after: int | None = None
    verdict: str = "unclear"
    log: str = ""
    setup: dict[str, float] = field(default_factory=dict)
    predicted_s: float | None = None
    prediction_verdict: str = ""
    #: How much the driving alone moved the lap time in this round, in
    #: seconds: the yardstick the difference of two rounds has to clear.
    #:
    #: It is measured from the two rounds' own laps, so it says about the
    #: driving of this car on this track and not about some other round
    #: measured on another day. The yardstick the atlas offers for a
    #: direction is made of these, so that the refusal to offer a direction
    #: again and the decision to take a change back out of the car are
    #: answered by the same numbers.
    pace_limit_s: float | None = None
    #: What the pace of the two rounds said, in seconds: negative when the car
    #: was quicker after the change.
    #:
    #: This is the measure that can see a change the car's behaviour cannot.
    #: Measured on this car: the behaviour scatters by about 0.03 lap to lap
    #: while a click of toe moves it by about 0.014, so a change that worked
    #: comes out "unclear" on the behaviour as a matter of course. A refusal
    #: that reads only the behaviour therefore stops the search on its first
    #: good change -- which is what happened on 29 October: the search said
    #: "nothing more to change" while the pace said the change it had just
    #: made was worth 0.049 s a lap.
    pace_difference_s: float | None = None


@dataclass(frozen=True)
class Swept:
    """One value of a swept adjustment, and what the car did at it.

    A sweep is not a response to a prescription: it is a measurement of a
    law, several points of one adjustment with everything else held still.
    It is kept apart from the responses for that reason, and it is kept at
    all because the law it measures is per car, per compound and per track
    temperature, and throwing it away would mean measuring it again.

    `grip_samples` goes with the grip figure because a grip taken from a few
    dozen samples is not the same statement as one taken from twenty
    thousand, and a number whose reliability was not recorded cannot be
    compared with anything later.

    `pressures` holds the dynamic pressure of all four tyres at every sample
    the point read. It is what the pressure sweep exists to measure, and it
    is kept per corner because the law the sweep looks for is per corner --
    the front tyres and the rear tyres are not asked to do the same work.
    """

    value: float
    best_lap_s: float | None = None
    median_lap_s: float | None = None
    pace_variation: float | None = None
    grip: float | None = None
    grip_samples: int = 0
    laps: int = 0
    #: The lap times at this value that are the car lapping.
    #:
    #: They are kept because they are the yardstick: whether the fastest value
    #: was faster than the next one by more than the driving is worth is a
    #: question about these laps, and a record without them cannot answer it.
    steady_laps: tuple[float, ...] = ()
    pressures: tuple[tuple[float, float, float, float], ...] = ()
    pressures_samples: int = 0
    #: The stored setup values this point ran with, for the swept key and its
    #: axle partner, exactly as the game received them. A record without them
    #: cannot be rebuilt into the setup that was in the car, so it cannot
    #: feed the envelope generator.
    stored: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class SweepRecord:
    """One sweep: one adjustment, its values, and what they were worth."""

    car_id: str
    track_id: str
    parameter: str
    measured_at: str
    points: tuple[Swept, ...] = ()
    notes: tuple[str, ...] = ()
    compound: str = ""
    air_temperature_c: float | None = None
    track_temperature_c: float | None = None
    #: The full setup the sweep started from, in stored values, so every
    #: point can be rebuilt into the setup that was in the car. Sweeps
    #: recorded before the field existed carry nothing, and they are not
    #: evidence for a certificate that prices full setup points.
    base: dict[str, float] = field(default_factory=dict)
    #: Who drove. The envelope is built for one named driver, and a sweep
    #: that does not say who drove it is not evidence for any of them.
    driver: str = ""

    @property
    def timed(self) -> tuple[Swept, ...]:
        """The values that produced a lap the game counted."""
        return tuple(point for point in self.points if point.best_lap_s is not None)

    @property
    def best(self) -> Swept | None:
        """The value that was fastest, when any value was timed."""
        timed = self.timed
        if not timed:
            return None
        return min(timed, key=lambda point: point.best_lap_s or float("inf"))

    def as_a_sweep(self):
        """This record as the sweep the optimizer judges.

        The judgement lives with the sweep, so a recorded sweep and a fresh one
        cannot disagree about it.
        """
        from ..optimization.sweep import Point, Sweep

        return Sweep(
            parameter=self.parameter,
            points=tuple(
                Point(
                    value=point.value,
                    best_lap_s=point.best_lap_s,
                    laps=point.laps,
                    steady_laps=point.steady_laps,
                )
                for point in self.points
            ),
        )

    def is_a_result(self) -> bool:
        """Whether the best value is faster by more than the driving is worth."""
        return self.as_a_sweep().is_a_result()


@dataclass(frozen=True)
class PredictionRecord:
    """How the time layer's predictions have held on one car at one track.

    `errors` are how far each scored prediction was from what the car did, in
    seconds, signed the way the prediction was: a model that said a change was
    worth a gain of a tenth and measured a gain of two tenths has an error of
    a tenth.

    The record exists because a price is quoted from the model. A price from a
    model that has been wrong every time it was asked is not the same
    statement as one from a model that has held, and the difference has to be
    visible where the price is quoted.
    """

    held: int = 0
    failed: int = 0
    unscored: int = 0
    errors: tuple[float, ...] = ()

    @property
    def scored(self) -> int:
        """How many predictions were judged at all."""
        return self.held + self.failed

    @property
    def description(self) -> str:
        """One line saying how the model has done here, or that it has not."""
        if self.scored == 0:
            if self.unscored:
                return (
                    "the time layer's predictions have not been scored yet on this "
                    "car here"
                )
            return "the time layer has made no prediction on this car here"
        return (
            f"the time layer's predictions on this car here: {self.held} held and "
            f"{self.failed} failed of {self.scored} scored"
        )


@dataclass(frozen=True)
class Baseline:
    """The car as it was before the search changed anything.

    The first round of a loop drives the car and changes nothing, and that
    measurement is the one every later round is compared with. It is not a
    response to a prescription, so it is a record of its own: without it the
    tool cannot say whether the search improved on where it started, and a run
    of one round would measure the car and keep nothing.

    `lap_time_s` is the best lap the game counted and `lap_time_median_s` the
    middle one, because a single fast lap and a consistently fast car are
    different things.
    """

    car_id: str
    track_id: str
    measured_at: str
    lap_time_s: float | None = None
    lap_time_median_s: float | None = None
    pace_variation: float | None = None
    laps: int = 0
    grip: float | None = None
    setup: dict[str, float] = field(default_factory=dict)
    log: str = ""


class Atlas:
    """The recorded responses for one car and track.

    The store is one JSON file. `responses` is everything that has been
    recorded, oldest first, because the order is the argument: the newest
    response is the most recent thing that was tried on this car here.

    `sweeps` holds the experiments, which are a different kind of record: a
    response is what happened when a change was prescribed, and a sweep is
    what several values of one adjustment were worth with everything else
    held still.

    `baselines` holds the car as it was before the search touched it, which is
    what every round is compared with.
    """

    path: Path
    responses: tuple[Response, ...]
    sweeps: tuple[SweepRecord, ...]
    baselines: tuple[Baseline, ...]

    def __init__(self, path: Path) -> None:
        """Open the atlas in `path`, reading what has already been recorded.

        Opening reads, so that recording into an atlas that already holds
        a history appends to it rather than replacing it. A file that is
        not there is an empty atlas: the first session on a car has nothing
        to remember yet.
        """
        self.path = Path(path)
        self.responses, self.sweeps, self.baselines = _read(self.path)

    @classmethod
    def load(cls, path: Path) -> Atlas:
        """Read the atlas in `path`.

        A missing file is an empty atlas and not an error, so the caller
        does not have to check whether the car has been driven before.
        """
        return cls(path)

    def record(self, response: Response) -> None:
        """Append one response to the atlas and write the file back.

        The parent folder is created if it is not there yet, so the first
        response on a car is recorded without any setup. The write is
        atomic, so an interrupted recording leaves the previous atlas
        intact.
        """
        self.responses = (*self.responses, response)
        self.save()

    def record_sweep(self, sweep: SweepRecord) -> None:
        """Append one sweep to the atlas and write the file back.

        A sweep is kept even when it found nothing, because a sweep whose
        difference was inside its own scatter is evidence: it says that
        those values are not worth separating with this car on this track.
        """
        self.sweeps = (*self.sweeps, sweep)
        self.save()

    def record_baseline(self, baseline: Baseline) -> None:
        """Append the car as it was before the search touched it.

        A baseline is the measurement every later round is compared with. A
        search that does not keep it can say which of its own rounds was
        fastest and not whether it beat the car it started from.
        """
        self.baselines = (*self.baselines, baseline)
        self.save()

    def sweeps_of(self, car_id: str, track_id: str, parameter: str) -> tuple[SweepRecord, ...]:
        """Every sweep of this adjustment here, newest first."""
        found = [
            sweep
            for sweep in self.sweeps
            if sweep.car_id.casefold() == car_id.casefold()
            and sweep.track_id.casefold() == track_id.casefold()
            and sweep.parameter.casefold() == parameter.casefold()
        ]
        return tuple(reversed(found))

    def save(self) -> None:
        """Write the atlas out to its file.

        The document is written to a temporary name in the same folder and
        then moved into place, so a crash cannot leave a half-written
        atlas where a complete one was.
        """
        document = {
            "responses": [_to_json(response) for response in self.responses],
            "sweeps": [_sweep_to_json(sweep) for sweep in self.sweeps],
            "baselines": [_baseline_to_json(item) for item in self.baselines],
        }
        text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        _write_atomic(self.path, text)

    def find(self, car_id: str, track_id: str, parameter: str, after: float) -> Response | None:
        """The most recent response for this car, track and parameter that landed on `after`.

        This is the question the tool asks before it repeats itself: has
        this exact change been tried here before, and what did it do?
        `None` means it has not.

        The identifiers are matched without regard to case, because the
        car and track ids are folder names and the parameter names are
        upper case, and a caller that spells either the other way round
        is still asking about the same thing. The value is compared at the
        precision it is stored at, so a value read back out of the file
        matches the one that was written.
        """
        wanted = _round(after)
        for response in reversed(self.responses):
            if (
                response.car_id.casefold() == car_id.casefold()
                and response.track_id.casefold() == track_id.casefold()
                and response.parameter.casefold() == parameter.casefold()
                and _round(response.after) == wanted
            ):
                return response
        return None

    def history(
        self, car_id: str, track_id: str, parameter: str
    ) -> tuple[Response, ...]:
        """Every recorded change to this parameter here, newest first.

        The prescription asks this before it offers a change. A parameter
        whose last change moved nothing is not worth moving again in the
        same direction, and the record says what happened when it was.
        """
        found = [
            response
            for response in self.responses
            if response.car_id.casefold() == car_id.casefold()
            and response.track_id.casefold() == track_id.casefold()
            and response.parameter.casefold() == parameter.casefold()
        ]
        return tuple(reversed(found))

    def best(self, car_id: str, track_id: str) -> Response | None:
        """The fastest run this car has had here, when there is one.

        The lap time is the objective of the whole search: a change that
        made the car slower is a step back, however well its mechanism
        held. The response that carries the fastest lap time is the one the
        driver should be left with.

        A response with no lap time is not a candidate, because a round
        that was not timed says nothing about how fast the car was.
        """
        timed = [
            response
            for response in self.responses
            if response.car_id.casefold() == car_id.casefold()
            and response.track_id.casefold() == track_id.casefold()
            and response.lap_time_after_s is not None
        ]
        if not timed:
            return None
        return min(timed, key=lambda response: response.lap_time_after_s)

    def swept_values(self, car_id: str, track_id: str) -> dict[str, float]:
        """The value each swept adjustment was fastest at, where that is a result.

        A sweep is the strongest thing the tool knows about an adjustment,
        because it held the car, the track and the reference driver still. So
        where a sweep found a value clear of its own scatter, that value is
        what the tool proposes for that adjustment: the measurement beats the
        rule of thumb.

        A sweep whose difference was inside its own scatter contributes
        nothing here. It says those values are not worth separating, which is
        not the same as saying one of them is best.

        The value is recorded for the other corner of the axle as well, because
        the sweep drove both corners at that value: taking one corner from the
        sweep and the other from the rule would leave the car asymmetric, which
        is what the pair exists to avoid.
        """
        from ..ac.cars import corner_sibling

        found: dict[str, float] = {}
        for sweep in self.sweeps:
            if (
                sweep.car_id.casefold() != car_id.casefold()
                or sweep.track_id.casefold() != track_id.casefold()
            ):
                continue
            best = sweep.best
            if best is None or not sweep.is_a_result():
                continue
            key = sweep.parameter.upper()
            found[key] = float(best.value)
            sibling = corner_sibling(key)
            if sibling:
                found[sibling] = float(best.value)
        return found

    def prediction_record(self, car_id: str, track_id: str) -> PredictionRecord:
        """How the time layer's own predictions have held on this car here.

        The model says what a change is worth before the round is spent on it,
        and every one of those predictions that was scored is a point about
        the model. A price quoted from a model that has been wrong every time
        is not worth the same as one from a model that has held, and the
        difference has to be visible where the price is quoted.
        """
        scored = [
            response
            for response in self.responses
            if response.car_id.casefold() == car_id.casefold()
            and response.track_id.casefold() == track_id.casefold()
            and response.prediction_verdict
        ]
        return PredictionRecord(
            held=sum(1 for item in scored if item.prediction_verdict == "held"),
            failed=sum(1 for item in scored if item.prediction_verdict == "failed"),
            unscored=sum(1 for item in scored if item.prediction_verdict == "unscored"),
            errors=tuple(
                float(item.predicted_s) - (
                    float(item.lap_time_after_s) - float(item.lap_time_before_s)
                )
                for item in scored
                if item.prediction_verdict in ("held", "failed")
                and item.predicted_s is not None
                and item.lap_time_before_s is not None
                and item.lap_time_after_s is not None
            ),
        )

    def pace_limit(self, car_id: str, track_id: str) -> float | None:
        """How much the driving alone moves the lap time here, in seconds.

        It is the yardstick the rounds measured on this car at this track
        reported: how much the driving moved the number in each of them, and
        the median of those. The rounds that reported one are the rounds the
        tool drove itself, so the yardstick is about the way this car drives
        and not about a day somebody else drove it.

        Below one such round there is nothing to measure it from, and the
        answer is None: a yardstick that is guessed is worse than none.
        """
        limits = [
            float(response.pace_limit_s)
            for response in self.responses
            if response.car_id.casefold() == car_id.casefold()
            and response.track_id.casefold() == track_id.casefold()
            and response.pace_limit_s is not None
        ]
        if not limits:
            return None
        return _median(limits)

    def lap_time_scatter(self, car_id: str, track_id: str) -> float | None:
        """How much the best lap of a round moves on its own, here.

        The best laps of the rounds that were measured on this car at this
        track say how much the driving alone moves the number, because a
        round that changed nothing about the car is the only way to see it.
        The measure is the median absolute deviation, so a round that was
        genuinely different does not widen it.

        A baseline is one of those rounds: it is the car measured and left
        alone, which is the clearest example of the driving moving the number.

        Below three rounds there is nothing to measure it from, and the
        answer is None: a yardstick that is guessed is worse than none.
        """
        times = [
            float(response.lap_time_after_s)
            for response in self.responses
            if response.car_id.casefold() == car_id.casefold()
            and response.track_id.casefold() == track_id.casefold()
            and response.lap_time_after_s is not None
        ]
        times.extend(
            float(item.lap_time_s)
            for item in self.baselines
            if item.car_id.casefold() == car_id.casefold()
            and item.track_id.casefold() == track_id.casefold()
            and item.lap_time_s is not None
        )
        if len(times) < 3:
            return None
        middle = _median(times)
        deviations = [abs(value - middle) for value in times]
        return 1.4826 * _median(deviations)

    def fastest(self, car_id: str, track_id: str) -> tuple[float, str, str] | None:
        """The fastest run this car has had here, whoever measured it.

        A baseline is a run. A search that beat the car it started from has to
        be able to say so, and a run that was measured without a change is
        still the fastest lap the car has done.

        The answer is the lap time, a line saying what it was after, and the
        date, so the caller can print it without knowing which kind of record
        it came from.
        """
        candidates: list[tuple[float, str, str]] = []
        for response in self.responses:
            if (
                response.car_id.casefold() != car_id.casefold()
                or response.track_id.casefold() != track_id.casefold()
                or response.lap_time_after_s is None
            ):
                continue
            candidates.append(
                (
                    float(response.lap_time_after_s),
                    f"after {response.parameter} {response.before:g} -> "
                    f"{response.after:g}",
                    response.measured_at[:10],
                )
            )
        for item in self.baselines:
            if (
                item.car_id.casefold() != car_id.casefold()
                or item.track_id.casefold() != track_id.casefold()
                or item.lap_time_s is None
            ):
                continue
            candidates.append(
                (float(item.lap_time_s), "with the car as it started", item.measured_at[:10])
            )
        if not candidates:
            return None
        return min(candidates, key=lambda found: found[0])


# --- reading and writing ------------------------------------------------


def _read(path: Path) -> tuple[tuple[Response, ...], tuple[SweepRecord, ...], tuple[Baseline, ...]]:
    """Read the responses, the sweeps and the baselines in an atlas file.

    A file that is not there, or that is empty, is an atlas with nothing
    in it. A file that is there but cannot be read is an error: treating a
    broken atlas as an empty one would let the next write throw the
    history away.

    A sweep list added to a file written before sweeps existed is not a
    fault, so a missing list reads as no sweeps.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return (), (), ()
    except OSError as error:
        raise AtlasError(f"cannot read the atlas at {path}: {error}") from error

    if not raw.strip():
        return (), (), ()

    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        raise AtlasError(f"the atlas at {path} is not valid JSON: {error}") from error

    if not isinstance(document, dict):
        raise AtlasError(f"the atlas at {path} must be a JSON object")

    entries = document.get("responses", [])
    if not isinstance(entries, list):
        raise AtlasError(f"the atlas at {path} must have a 'responses' list")

    sweep_entries = document.get("sweeps", [])
    if not isinstance(sweep_entries, list):
        raise AtlasError(f"the atlas at {path} must have a 'sweeps' list when it has one")

    baseline_entries = document.get("baselines", [])
    if not isinstance(baseline_entries, list):
        raise AtlasError(
            f"the atlas at {path} must have a 'baselines' list when it has one"
        )

    return (
        tuple(_from_json(entry, path, index) for index, entry in enumerate(entries)),
        tuple(
            _sweep_from_json(entry, path, index)
            for index, entry in enumerate(sweep_entries)
        ),
        tuple(
            _baseline_from_json(entry, path, index)
            for index, entry in enumerate(baseline_entries)
        ),
    )


def _from_json(entry: object, path: Path, index: int) -> Response:
    """One recorded response, as it was written into the file."""
    where = f"response {index}"
    if not isinstance(entry, dict):
        raise AtlasError(f"the atlas at {path}: {where} is not an object")

    return Response(
        car_id=_text(entry, "car_id", path, where),
        track_id=_text(entry, "track_id", path, where),
        rule_id=_text(entry, "rule_id", path, where),
        parameter=_text(entry, "parameter", path, where),
        before=_number(entry, "before", path, where),
        after=_number(entry, "after", path, where),
        measured_at=_text(entry, "measured_at", path, where),
        measures=_measures(entry.get("measures"), path, where),
        lap_time_before_s=_optional_number(entry, "lap_time_before_s", path, where),
        lap_time_after_s=_optional_number(entry, "lap_time_after_s", path, where),
        pace_before=_optional_number(entry, "pace_before", path, where),
        pace_after=_optional_number(entry, "pace_after", path, where),
        lap_time_median_before_s=_optional_number(
            entry, "lap_time_median_before_s", path, where
        ),
        lap_time_median_after_s=_optional_number(
            entry, "lap_time_median_after_s", path, where
        ),
        laps_before=_optional_number(entry, "laps_before", path, where),
        laps_after=_optional_number(entry, "laps_after", path, where),
        verdict=_optional_text(entry, "verdict", path, where, "unclear"),
        log=_optional_text(entry, "log", path, where, ""),
        setup=_setup(entry.get("setup"), path, where),
        predicted_s=_optional_number(entry, "predicted_s", path, where),
        prediction_verdict=_optional_text(entry, "prediction_verdict", path, where, ""),
        pace_limit_s=_optional_number(entry, "pace_limit_s", path, where),
        pace_difference_s=_optional_number(entry, "pace_difference_s", path, where),
    )


def _setup(value: object, path: Path, where: str) -> dict[str, float]:
    """The setup the measured session ran, when it was recorded."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AtlasError(f"the atlas at {path}: {where} 'setup' must be an object")
    setup: dict[str, float] = {}
    for key, number in value.items():
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise AtlasError(
                f"the atlas at {path}: {where} needs a number for the setup value {key!r}"
            )
        setup[str(key).upper()] = float(number)
    return setup


def _measures(value: object, path: Path, where: str) -> tuple[Measure, ...]:
    """The watched quantities of one recorded response."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise AtlasError(f"the atlas at {path}: {where} 'measures' must be a list")

    measures: list[Measure] = []
    for index, entry in enumerate(value):
        spot = f"{where} measure {index}"
        if not isinstance(entry, dict):
            raise AtlasError(f"the atlas at {path}: {spot} is not an object")
        measures.append(
            Measure(
                name=_text(entry, "name", path, spot),
                before=_number(entry, "before", path, spot),
                after=_number(entry, "after", path, spot),
            )
        )
    return tuple(measures)


def _to_json(response: Response) -> dict[str, object]:
    """One recorded response, as the plain object the file holds."""
    return {
        "car_id": response.car_id,
        "track_id": response.track_id,
        "rule_id": response.rule_id,
        "parameter": response.parameter,
        "before": _round(response.before),
        "after": _round(response.after),
        "measured_at": response.measured_at,
        "measures": [
            {"name": measure.name, "before": _round(measure.before), "after": _round(measure.after)}
            for measure in response.measures
        ],
        "lap_time_before_s": _round(response.lap_time_before_s),
        "lap_time_after_s": _round(response.lap_time_after_s),
        "pace_before": _round(response.pace_before),
        "pace_after": _round(response.pace_after),
        "lap_time_median_before_s": _round(response.lap_time_median_before_s),
        "lap_time_median_after_s": _round(response.lap_time_median_after_s),
        "laps_before": _round(response.laps_before),
        "laps_after": _round(response.laps_after),
        "verdict": response.verdict,
        "log": response.log,
        "setup": {key: _round(value) for key, value in response.setup.items()},
        "predicted_s": _round(response.predicted_s),
        "prediction_verdict": response.prediction_verdict,
        "pace_limit_s": _round(response.pace_limit_s),
        "pace_difference_s": _round(response.pace_difference_s),
    }


def _sweep_from_json(entry: object, path: Path, index: int) -> SweepRecord:
    """One recorded sweep, as it was written into the file."""
    where = f"sweep {index}"
    if not isinstance(entry, dict):
        raise AtlasError(f"the atlas at {path}: {where} is not an object")

    points = entry.get("points", [])
    if not isinstance(points, list):
        raise AtlasError(f"the atlas at {path}: {where} 'points' must be a list")

    notes = entry.get("notes", [])
    if not isinstance(notes, list) or any(not isinstance(note, str) for note in notes):
        raise AtlasError(f"the atlas at {path}: {where} 'notes' must be a list of text")

    return SweepRecord(
        car_id=_text(entry, "car_id", path, where),
        track_id=_text(entry, "track_id", path, where),
        parameter=_text(entry, "parameter", path, where),
        measured_at=_text(entry, "measured_at", path, where),
        points=tuple(_swept_from_json(point, path, where, spot) for spot, point in enumerate(points)),
        notes=tuple(note.strip() for note in notes if note.strip()),
        compound=_optional_text(entry, "compound", path, where, ""),
        air_temperature_c=_optional_number(entry, "air_temperature_c", path, where),
        track_temperature_c=_optional_number(entry, "track_temperature_c", path, where),
        base=_setup(entry.get("base"), path, where),
        driver=_optional_text(entry, "driver", path, where, ""),
    )


def _swept_from_json(entry: object, path: Path, where: str, index: int) -> Swept:
    """One value of a recorded sweep."""
    spot = f"{where} point {index}"
    if not isinstance(entry, dict):
        raise AtlasError(f"the atlas at {path}: {spot} is not an object")
    laps = _optional_number(entry, "laps", path, spot)
    samples = _optional_number(entry, "grip_samples", path, spot)
    pressure_samples = _optional_number(entry, "pressures_samples", path, spot)
    pressures = entry.get("pressures", [])
    if not isinstance(pressures, list):
        raise AtlasError(f"the atlas at {path}: {spot} needs 'pressures' to be a list")
    pressure_rows: list[tuple[float, float, float, float]] = []
    for row_index, row in enumerate(pressures):
        if not isinstance(row, list) or len(row) != 4:
            raise AtlasError(
                f"the atlas at {path}: {spot} pressure {row_index} is not four numbers"
            )
        try:
            pressure_rows.append(tuple(float(value) for value in row))  # type: ignore[arg-type]
        except (TypeError, ValueError) as error:
            raise AtlasError(
                f"the atlas at {path}: {spot} pressure {row_index} is not four numbers"
            ) from error
    return Swept(
        value=_number(entry, "value", path, spot),
        best_lap_s=_optional_number(entry, "best_lap_s", path, spot),
        median_lap_s=_optional_number(entry, "median_lap_s", path, spot),
        pace_variation=_optional_number(entry, "pace_variation", path, spot),
        grip=_optional_number(entry, "grip", path, spot),
        grip_samples=0 if samples is None else int(samples),
        laps=0 if laps is None else int(laps),
        steady_laps=_numbers(entry, "steady_laps", path, spot),
        pressures=tuple(pressure_rows),
        pressures_samples=0 if pressure_samples is None else int(pressure_samples),
        stored=_setup(entry.get("stored"), path, spot),
    )


def _sweep_to_json(sweep: SweepRecord) -> dict[str, object]:
    """One recorded sweep, as the plain object the file holds."""
    return {
        "car_id": sweep.car_id,
        "track_id": sweep.track_id,
        "parameter": sweep.parameter,
        "measured_at": sweep.measured_at,
        "points": [
            {
                "value": _round(point.value),
                "best_lap_s": _round(point.best_lap_s),
                "median_lap_s": _round(point.median_lap_s),
                "pace_variation": _round(point.pace_variation),
                "grip": _round(point.grip),
                "grip_samples": point.grip_samples,
                "laps": point.laps,
                "steady_laps": [_round(lap) for lap in point.steady_laps],
                "pressures": [[_round(v) for v in row] for row in point.pressures],
                "pressures_samples": point.pressures_samples,
                "stored": {key: _round(value) for key, value in point.stored.items()},
            }
            for point in sweep.points
        ],
        "notes": list(sweep.notes),
        "compound": sweep.compound,
        "air_temperature_c": _round(sweep.air_temperature_c),
        "track_temperature_c": _round(sweep.track_temperature_c),
        "base": {key: _round(value) for key, value in sweep.base.items()},
        "driver": sweep.driver,
    }


def _baseline_from_json(entry: object, path: Path, index: int) -> Baseline:
    """One recorded baseline, as it was written into the file."""
    where = f"baseline {index}"
    if not isinstance(entry, dict):
        raise AtlasError(f"the atlas at {path}: {where} is not an object")
    laps = _optional_number(entry, "laps", path, where)
    return Baseline(
        car_id=_text(entry, "car_id", path, where),
        track_id=_text(entry, "track_id", path, where),
        measured_at=_text(entry, "measured_at", path, where),
        lap_time_s=_optional_number(entry, "lap_time_s", path, where),
        lap_time_median_s=_optional_number(entry, "lap_time_median_s", path, where),
        pace_variation=_optional_number(entry, "pace_variation", path, where),
        laps=0 if laps is None else int(laps),
        grip=_optional_number(entry, "grip", path, where),
        setup=_setup(entry.get("setup"), path, where),
        log=_optional_text(entry, "log", path, where, ""),
    )


def _baseline_to_json(item: Baseline) -> dict[str, object]:
    """One recorded baseline, as the plain object the file holds."""
    return {
        "car_id": item.car_id,
        "track_id": item.track_id,
        "measured_at": item.measured_at,
        "lap_time_s": _round(item.lap_time_s),
        "lap_time_median_s": _round(item.lap_time_median_s),
        "pace_variation": _round(item.pace_variation),
        "laps": item.laps,
        "grip": _round(item.grip),
        "setup": {key: _round(value) for key, value in item.setup.items()},
        "log": item.log,
    }


def _text(entry: dict, key: str, path: Path, where: str) -> str:
    """A text field that has to be there."""
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AtlasError(f"the atlas at {path}: {where} needs a text '{key}'")
    return value.strip()


def _optional_text(entry: dict, key: str, path: Path, where: str, default: str) -> str:
    """A text field that may be missing or empty, and has a word to fall back on."""
    value = entry.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    return _text(entry, key, path, where)


def _number(entry: dict, key: str, path: Path, where: str) -> float:
    """A number that has to be there."""
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise AtlasError(f"the atlas at {path}: {where} needs a number '{key}'")
    return float(value)


def _optional_number(entry: dict, key: str, path: Path, where: str) -> float | None:
    """A number that may be missing, because the tool did not have one."""
    if entry.get(key) is None:
        return None
    return _number(entry, key, path, where)


def _numbers(entry: dict, key: str, path: Path, where: str) -> tuple[float, ...]:
    """A list of numbers that may be missing, because an old record has none."""
    raw = entry.get(key)
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise AtlasError(f"the atlas at {path}: {where} has no list '{key}'")
    try:
        return tuple(float(value) for value in raw)
    except (TypeError, ValueError) as error:
        raise AtlasError(
            f"the atlas at {path}: {where} '{key}' is not a list of numbers"
        ) from error


def _round(value: float | None) -> float | None:
    """A number at the precision the file stores it at."""
    if value is None:
        return None
    return round(float(value), PRECISION)


def _median(values: list[float]) -> float:
    """The middle value, which a ruined lap does not move."""
    if not values:
        raise ValueError("the median of nothing")
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _write_atomic(path: Path, text: str) -> None:
    """Write text to a path without ever leaving a half-written file behind.

    The text goes to a temporary file in the same folder -- so the replace
    happens on one filesystem, and is therefore atomic -- and then takes
    the target's place.
    """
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
