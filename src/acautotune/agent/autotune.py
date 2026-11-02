from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..ac.setups import SetupValues, write_setup
from .client import NvidiaClient
from .loop import AUTOMATIC_RUN, SYSTEM, Step, drive_turn, write_transcript
from .tools import Toolkit

# The automatic tuning run.
#
# This is the "generate the optimal setting" half of the program calling the
# agentic flow: the program drives the stints, and after every stint it hands
# the lap times and the behaviour to the model and asks it to make the car
# better. The model prescribes one change at a time -- the tunnel's gate
# refuses a second -- and the program measures it.
#
# What the program does itself, the model is not trusted with: it does not
# decide when to drive. One model turn lands at most one change, and the
# stint that measures it is the program's next act, not the model's. A model
# that has stopped proposing legal changes ends the run with the reason,
# rather than being asked until something breaks.
#
# The run hands over the best setup it measured, not the last one it tried.
# A change that turned out slower than the best so far is put back into the
# car before the next prescription, so the next change is made against a
# setup that was measured, and the file the run writes is the fastest setup
# the stints produced. A run that handed over whatever it tried last would
# be handing over a worse car than the one it had already found.

#: How many turns one stint's prescription gets before the run stops: the
#: measurement has to be worth the drive it costs.
#:
#: Measured on this machine on 2026-11-01: the agent read the car's
#: parameters, read the setup, searched the web twice, fetched two pages and
#: prescribed on its third turn -- and on a slower day it spent five turns
#: researching before it made up its mind. The budget is wide enough for the
#: slow day, and the prompt tells it to stop researching and act.
TURNS_PER_STINT = 8


class AutotuneError(RuntimeError):
    """Raised when the automatic run cannot carry on."""


@dataclass(frozen=True)
class StintRecord:
    """One measured stint: what was changed, what the car did, and the setup.

    `values` is the whole setup in the car while the stint was driven, in the
    stored representation, so the fastest of these can be written out and put
    back without reconstructing it from the changes.
    """

    number: int
    change: dict[str, Any] | None
    measurement: dict[str, Any]
    values: dict[str, float]

    @property
    def best_lap_s(self) -> float | None:
        return self.measurement.get("best_lap_s")

    @property
    def mean_s(self) -> float | None:
        """The mean of the steady laps, or None when there are none.

        This is what the two stints are compared on, and it is the same
        measure the optimizer uses: one lap is a number a car, a driver and a
        track that is rubbering in produced together, and the mean of the
        steady laps is steadier than the best of them.
        """
        return self.measurement.get("mean_steady_s")

    @property
    def symptom_count(self) -> int:
        return len(self.measurement.get("symptoms") or ())

    @property
    def dynamics(self) -> dict[str, Any]:
        raw = self.measurement.get("dynamics")
        return dict(raw) if isinstance(raw, dict) else {}

    @property
    def behavior_check(self) -> dict[str, Any] | None:
        raw = self.measurement.get("behavior_check")
        return dict(raw) if isinstance(raw, dict) else None

    @property
    def balance_distance(self) -> float | None:
        """How far the car's balance sits from neutral."""
        ratio = self.dynamics.get("understeer_ratio")
        if ratio is None:
            return None
        return abs(float(ratio) - 1.0)

    def behavior_against(self, other: StintRecord) -> str:
        """Whether the car's behaviour says this stint is better, worse, or unclear."""
        check = self.behavior_check
        if isinstance(check, dict):
            verdict = check.get("verdict")
            if verdict == "falsified":
                return "worse"
            if verdict in {"confirmed", "partly confirmed"}:
                return "better"
            pace = check.get("pace")
            if isinstance(pace, dict):
                if pace.get("is_a_gain"):
                    return "better"
                if pace.get("is_a_loss"):
                    return "worse"
        return "unclear"

    def beats(self, other: StintRecord) -> bool:
        """Whether this stint is the better one to hand over.

        The car's behaviour is checked first: a change whose predicted
        dynamic signature was confirmed is kept even when the lap time has
        not caught up yet, and a change whose signature was falsified is
        refused even when a lap was quicker. When the behaviour is
        inconclusive, the mean of the steady laps, the diagnosed symptoms,
        and the distance from neutral balance decide in order. A stint with
        no lap at all is not better than one with a lap.
        """
        mine, theirs = self.mean_s, other.mean_s
        if mine is None and self.best_lap_s is None:
            return False
        if theirs is None and other.best_lap_s is None:
            return True
        verdict = self.behavior_against(other)
        if verdict == "better":
            return True
        if verdict == "worse":
            return False
        my_steady = len(self.measurement.get("steady_laps_s") or ())
        their_steady = len(other.measurement.get("steady_laps_s") or ())
        if (
            self.best_lap_s is not None
            and other.best_lap_s is not None
            and self.best_lap_s >= other.best_lap_s
            and my_steady < their_steady
        ):
            return False
        if mine is not None and theirs is not None and abs(mine - theirs) > 1e-6:
            return mine < theirs
        if self.symptom_count != other.symptom_count:
            return self.symptom_count < other.symptom_count
        my_distance, their_distance = self.balance_distance, other.balance_distance
        if (
            my_distance is not None
            and their_distance is not None
            and abs(my_distance - their_distance) > 1e-6
        ):
            return my_distance < their_distance
        if self.best_lap_s is not None and other.best_lap_s is not None:
            return self.best_lap_s < other.best_lap_s
        return False


@dataclass(frozen=True)
class AutotuneResult:
    """What the run did, and where it left the car."""

    report: str
    stints: int
    setup_path: Path
    changes: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    records: tuple[StintRecord, ...] = field(default_factory=tuple)
    #: The stint whose setup the run hands over.
    incumbent: int = 0
    #: Where the run wrote what it measured, if it wrote it.
    evidence_path: Path | None = None


def autotune(
    toolkit: Toolkit,
    client: NvidiaClient,
    *,
    stints: int = 6,
    goal: str = "",
    transcript_path: Path | None = None,
    evidence_path: Path | None = None,
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
) -> AutotuneResult:
    """Drive up to `stints` stints, handing each measurement to the model.

    `client` is where the model stands or is stood in for; `toolkit` is the
    real tunnel, and the stints are the real measurement path behind it.
    """
    if stints < 1:
        raise AutotuneError("an automatic run needs at least one stint")
    # The program drives here; the model prescribes. A stint the model drove
    # itself would be a stint nothing prescribed for, and its measurement
    # would land where the run's next stint meant to go.
    toolkit.drives_itself = False
    taken = toolkit.take_the_session()
    if "error" in taken:
        raise AutotuneError(taken["error"])

    try:
        # The setup the run leaves behind is built from the one the car stands
        # in, so a run that cannot read it cannot finish its own job: it would
        # spend the stints and then have no file to write. Said here, before a
        # stint is driven, rather than after.
        baseline_values = _values_of(toolkit.get_current_setup())
        if baseline_values is None:
            raise AutotuneError(
                "the car's own setup cannot be read, so the run has no baseline to "
                "build the result from. Load a setup for this car, or start the "
                "session so the game publishes the one it is running"
            )
        current = dict(baseline_values)
        baseline = _stint_or_stop(toolkit, None, 1, on_event)
        records: list[StintRecord] = [
            StintRecord(number=1, change=None, measurement=baseline, values=dict(current))
        ]
        incumbent = records[0]
        changes: list[dict[str, Any]] = []

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM + AUTOMATIC_RUN},
            {
                "role": "user",
                "content": (
                    (goal.strip() + "\n\n")
                    if goal.strip()
                    else "Improve this car's lap time and driveability.\n\n"
                )
                + "The program drives the stints and gives you each measurement; "
                "you prescribe. Work one change at a time in the order a race "
                "engineer works, state what you expect each change to do, and "
                "judge each stint's result before the next change. "
                "This is the baseline measurement:\n"
                + json.dumps(baseline)
            },
        ]

        remaining = stints - 1
        while remaining > 0:
            change = _prescribe(messages, toolkit, client, remaining, changes, on_event)
            if change is None:
                break  # the model said it is done, with stints unspent
            remaining -= 1
            current[change["key"]] = float(change["after"])
            number = stints - remaining
            measurement = _stint_or_stop(toolkit, change, number, on_event)
            record = StintRecord(
                number=number, change=change, measurement=measurement, values=dict(current)
            )
            records.append(record)
            verdict = _judge(record, incumbent, toolkit, current, on_event)
            if verdict["kept"]:
                incumbent = record
            _write_evidence(
                evidence_path,
                toolkit=toolkit,
                records=records,
                incumbent=incumbent,
                changes=changes,
                report="",
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Stint {number} of {stints} is measured. "
                        f"Here is what the car did:\n"
                        + json.dumps(measurement)
                        + "\nThe program's own judgement of it:\n"
                        + json.dumps(verdict)
                        + f"\nThe best setup measured so far is stint {incumbent.number} "
                        f"({_best_text(incumbent)}). Decide the next single change."
                    ),
                }
            )

        _put_the_best_setup_back(toolkit, current, incumbent, on_event)

        messages.append(
            {
                "role": "user",
                "content": (
                    "The stint budget is spent and the car has been put back to the "
                    f"best setup the stints measured (stint {incumbent.number}, "
                    f"{_best_text(incumbent)}). Write the final report now: the setup "
                    "you leave the car in, every change you made, what each did, and "
                    "what you would try next."
                ),
            }
        )
        report, model = _report(messages, toolkit, client, on_event)
        write_transcript(transcript_path, messages, model=model, steps=len(records))

        path = (
            toolkit.paths.setups_root
            / toolkit.car_id
            / (toolkit.track_id or "generic")
            / "autotune-result.ini"
        )
        write_setup(path, SetupValues(values=dict(incumbent.values)))
        _write_evidence(
            evidence_path,
            toolkit=toolkit,
            records=records,
            incumbent=incumbent,
            changes=changes,
            report=report,
        )
        return AutotuneResult(
            report=report,
            stints=len(records),
            setup_path=path,
            changes=tuple(changes),
            records=tuple(records),
            incumbent=incumbent.number,
            evidence_path=evidence_path,
        )
    finally:
        toolkit._stop_the_heartbeat()


def _judge(
    record: StintRecord,
    incumbent: StintRecord,
    toolkit: Toolkit,
    current: dict[str, float],
    on_event: Callable[[str, dict[str, Any]], None] | None,
) -> dict[str, Any]:
    """Whether the stint that just ran is the setup to hand over.

    A stint that is not better is put back before the next prescription: the
    next change is then made against a setup that was measured, rather than
    on top of one that was already shown to be worse. The verdict is given to
    the model unchanged, so it judges the change by the same numbers.
    """
    behavior = record.behavior_against(incumbent)
    check = record.behavior_check
    reason_suffix = ""
    if isinstance(check, dict) and check.get("reason"):
        reason_suffix = f" ({check['reason']})"
    if record.beats(incumbent):
        toolkit.keep_last_stint()
        verdict = {
            "kept": True,
            "behavior": behavior,
            "why": f"stint {record.number} is the best measured so far{reason_suffix}",
            "mean_steady_s": record.mean_s,
            "previous_mean_steady_s": incumbent.mean_s,
            "best_lap_s": record.best_lap_s,
            "previous_best_lap_s": incumbent.best_lap_s,
        }
    else:
        put_back = _put_back_one(record, incumbent, toolkit, current)
        verdict = {
            "kept": False,
            "behavior": behavior,
            "why": f"{put_back}{reason_suffix}",
            "mean_steady_s": record.mean_s,
            "previous_mean_steady_s": incumbent.mean_s,
            "best_lap_s": record.best_lap_s,
            "previous_best_lap_s": incumbent.best_lap_s,
        }
    if check is not None:
        verdict["behavior_check"] = check
    if on_event is not None:
        on_event("verdict", {"stint": record.number, **verdict})
    return verdict


def _put_back_one(
    record: StintRecord,
    incumbent: StintRecord,
    toolkit: Toolkit,
    current: dict[str, float],
) -> str:
    """Put the change of a stint that was not better back to the best value."""
    change = record.change or {}
    key = change.get("key")
    if not key:
        return f"stint {record.number} is not better than stint {incumbent.number}"
    wanted = incumbent.values.get(key)
    if wanted is None:
        return (
            f"stint {record.number} is not better than stint {incumbent.number}, and "
            f"{key} has no value in the better setup to put back"
        )
    restored = toolkit.restore(key, wanted)
    if "error" in restored:
        return (
            f"stint {record.number} is not better than stint {incumbent.number}; "
            f"{key} could not be put back: {restored['error']}"
        )
    current[key] = float(wanted)
    return (
        f"stint {record.number} is not better than stint {incumbent.number}; "
        f"{key} is put back to {wanted}"
    )


def _put_the_best_setup_back(
    toolkit: Toolkit,
    current: dict[str, float],
    incumbent: StintRecord,
    on_event: Callable[[str, dict[str, Any]], None] | None,
) -> None:
    """Leave the car in the setup the run is handing over.

    The stints after the last kept one each put their own change back, so
    this is usually a no-op; it is here because a change that could not be
    put back at the time still must not be left in the car the driver is
    about to drive.
    """
    for key, value in incumbent.values.items():
        if current.get(key) == value:
            continue
        restored = toolkit.restore(key, value)
        if "error" not in restored:
            current[key] = value
        if on_event is not None:
            on_event(
                "restore",
                {"key": key, "value": value, "result": restored},
            )


def _best_text(record: StintRecord) -> str:
    """How the stint is named when the run says which one is the best."""
    mean = record.mean_s
    best = record.best_lap_s
    if mean is None and best is None:
        return "no lap counted"
    if mean is None:
        return f"best lap {best:.3f} s"
    if best is None:
        return f"mean {mean:.3f} s"
    return f"mean {mean:.3f} s, best lap {best:.3f} s"


def _report(messages, toolkit, client, on_event) -> tuple[str, str]:
    """The model's closing report, with the stints already spent."""
    for _ in range(TURNS_PER_STINT):
        reply = client.complete(messages, tools=toolkit.schemas())
        messages.append(reply.message)
        if not reply.tool_calls:
            return reply.text, reply.model
        for call in reply.tool_calls:
            # The budget is spent: a change now would sit in the car
            # unmeasured, and an unmeasured change is not kept.
            if call.name == "set_parameter":
                result = {
                    "error": "the stint budget is spent, so no change can be "
                    "measured; say what the run found instead"
                }
            else:
                result = toolkit.call(call.name, call.arguments)
            if on_event is not None:
                on_event(
                    "tool",
                    {"call": call.name, "arguments": call.arguments, "result": result},
                )
            messages.append(
                {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
            )
    raise AutotuneError(
        "the agent did not write a final report; the setup the car stands in is "
        "what the last kept change left, and the stints are on disk where the "
        "run wrote them"
    )


def _prescribe(messages, toolkit, client, remaining, changes, on_event):
    """One stint's prescription: turns until exactly one change has landed.

    What comes back is the change that was applied, or None when the model
    ends the run on its own word with stints unspent.
    """
    for turn in range(TURNS_PER_STINT):
        captured: list[Step] = []

        def watch(step: Step, captured=captured) -> None:
            captured.append(step)
            if on_event is not None:
                on_event(
                    "tool",
                    {
                        "call": step.call.name,
                        "arguments": step.call.arguments,
                        "result": step.result,
                    },
                )

        reply = drive_turn(messages, toolkit, client, watch)
        landed = next((s.result for s in captured if "changed" in s.result), None)
        if landed is not None:
            change = {
                "key": landed["key"],
                "before": landed.get("before"),
                "after": landed["stored_value"],
            }
            changes.append(change)
            if on_event is not None:
                on_event("change", change)
            return change
        if not reply.tool_calls and remaining <= 1:
            # The model says it is done, and there is no stint left to prove
            # it on: the run ends here.
            return None
        # The turn is spent and no change came of it. Say so, and say what is
        # left: a model that reads the web for eight turns has spent eight
        # turns of a stint that is waiting to be driven.
        messages.append(
            {
                "role": "user",
                "content": (
                    f"That turn did not change the car, and you have "
                    f"{TURNS_PER_STINT - turn - 1} turns left before the run stops "
                    "without a change. Make the change now with set_parameter -- "
                    "one adjustment, one value, legal in the range the car declares. "
                    "If you are not sure, make the smallest change you believe in "
                    "and let the stint measure it."
                ),
            }
        )
    raise AutotuneError(
        "the agent proposed no legal change in "
        f"{TURNS_PER_STINT} turns; the run is stopped rather than driven on "
        "a car nothing was changed on"
    )


def _stint_or_stop(
    toolkit: Toolkit,
    change: dict[str, Any] | None,
    number: int,
    on_event: Callable[[str, dict[str, Any]], None] | None,
) -> dict[str, Any]:
    """Drive and measure one stint, or stop the run with the reason."""
    result = toolkit.run_stint()
    if "error" in result:
        raise AutotuneError(f"stint {number} could not be measured: {result['error']}")
    if on_event is not None:
        on_event("stint", {"stint": number, "change": change, "measurement": result})
    return result


def _values_of(setup: dict[str, Any]) -> dict[str, float] | None:
    return setup.get("values") if "values" in setup else None


def _write_evidence(
    path: Path | None,
    *,
    toolkit: Toolkit,
    records: list[StintRecord],
    incumbent: StintRecord,
    changes: list[dict[str, Any]],
    report: str,
) -> None:
    """What the run measured, where a later run or a person can read it.

    Written after every stint, not only at the end: a run of six stints is an
    hour of driving, and a run that is stopped half way through has still
    measured something.
    """
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "car": toolkit.car_id,
                "track": toolkit.track_id,
                "incumbent": incumbent.number,
                "stints": [
                    {
                        "number": record.number,
                        "change": record.change,
                        "best_lap_s": record.best_lap_s,
                        "mean_steady_s": record.mean_s,
                        "counted_laps": record.measurement.get("counted_laps"),
                        "lap_times_s": record.measurement.get("lap_times_s"),
                        "symptoms": record.measurement.get("symptoms"),
                        "diagnosis": record.measurement.get("diagnosis"),
                        "dynamics": record.measurement.get("dynamics"),
                        "rule_book": record.measurement.get("rule_book"),
                        "behavior_check": record.measurement.get("behavior_check"),
                        "values": record.values,
                    }
                    for record in records
                ],
                "changes": changes,
                "report": report,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
