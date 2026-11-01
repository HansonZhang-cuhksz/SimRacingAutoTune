from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..ac.setups import SetupValues, write_setup
from .client import NvidiaClient
from .loop import SYSTEM, Step, drive_turn, write_transcript
from .tools import Toolkit

# The automatic tuning run.
#
# This is the "generate the optimal setting" half of the program calling the
# agentic flow: the program drives the stints, and after every stint it hands
# the lap times and the behaviour to the model and asks it to make the car
# better. The model prescribes one change at a time -- the tunnel's gate
# refuses a second -- and the program measures it. When the stint budget is
# spent, the model writes the report, and the setup the car is left in is
# written where the optimizer writes its own result, so either road leads to
# the same door.
#
# What the program does itself, the model is not trusted with: it does not
# decide when to drive. One model turn lands at most one change, and the
# stint that measures it is the program's next act, not the model's. A model
# that has stopped proposing legal changes ends the run with the reason,
# rather than being asked until something breaks.

#: How many turns one stint's prescription gets before the run stops: the
#: measurement has to be worth the drive it costs.
TURNS_PER_STINT = 3


class AutotuneError(RuntimeError):
    """Raised when the automatic run cannot carry on."""


@dataclass(frozen=True)
class AutotuneResult:
    """What the run did, and where it left the car."""

    report: str
    stints: int
    setup_path: Path
    changes: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def autotune(
    toolkit: Toolkit,
    client: NvidiaClient,
    *,
    stints: int = 6,
    goal: str = "",
    transcript_path: Path | None = None,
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
    baseline = _stint_or_stop(toolkit, None, 1, on_event)
    changes: list[dict[str, Any]] = []

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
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
        reply = _prescribe(messages, toolkit, client, remaining, changes, on_event)
        if reply is None:
            break  # the model said it is done, with stints unspent
        remaining -= 1
        measurement = _stint_or_stop(toolkit, reply, stints - remaining, on_event)
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Stint {stints - remaining} of {stints} is measured. "
                    f"Here is what the car did:\n"
                    + json.dumps(measurement)
                    + "\nJudge the change against what you predicted. Keep it, "
                    "put it back, or decide the next single change."
                ),
            }
        )

    messages.append(
        {
            "role": "user",
            "content": (
                "The stint budget is spent. Write the final report now: the "
                "setup you leave the car in, every change you made, what each "
                "did, and what you would try next."
            ),
        }
    )
    report = ""
    model = ""
    for _ in range(TURNS_PER_STINT):
        reply = client.complete(messages, tools=toolkit.schemas())
        messages.append(reply.message)
        model = reply.model
        if not reply.tool_calls:
            report = reply.text
            break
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
                    {
                        "call": call.name,
                        "arguments": call.arguments,
                        "result": result,
                    },
                )
            messages.append(
                {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
            )
    if not report:
        raise AutotuneError(
            "the agent did not write a final report; the transcript is at "
            f"{transcript_path}, and the setup the car stands in is what the "
            "last kept change left"
        )
    write_transcript(transcript_path, messages, model=model, steps=len(changes) + 1)

    final = dict(baseline_values)
    for change in changes:
        final[change["key"]] = change["after"]
    path = (
        toolkit.paths.setups_root
        / toolkit.car_id
        / (toolkit.track_id or "generic")
        / "autotune-result.ini"
    )
    write_setup(path, SetupValues(values=final))
    return AutotuneResult(
        report=report,
        stints=stints - remaining,
        setup_path=path,
        changes=tuple(changes),
    )


def _prescribe(messages, toolkit, client, remaining, changes, on_event):
    """One stint's prescription: turns until exactly one change has landed.

    What comes back is the change that was applied, or None when the model
    ends the run on its own word with stints unspent.
    """
    for _ in range(TURNS_PER_STINT):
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
        if not reply.tool_calls:
            if remaining > 1:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"You have {remaining} stints left. Name the one change "
                            "to try next with set_parameter, or say you are done "
                            "only when the car is as good as you can make it."
                        ),
                    }
                )
                continue
            return None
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
