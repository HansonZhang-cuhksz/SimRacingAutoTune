from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .client import NvidiaClient, ToolCall
from .tools import Toolkit

# The loop the agent runs in.
#
# One turn is one call to the chain: the model answers with tool calls or
# with its report. Tool calls run through the toolkit and their answers go
# back into the conversation; a report ends the run. The whole conversation
# is written to a transcript file as it goes, so what the agent did and what
# it was answered can be read afterwards -- the same reason the optimizer
# keeps its evidence per stint.
#
# The model is never given anything but the tools: no file access, no shell,
# no way to reach the car except through the tunnel. That is how the rule
# that it must not modify the program is kept -- it is not a rule the model
# is asked to follow, it is the shape of what it is given.

#: What the model is told it is and what it must keep. The rules are the
#: program's own (one change at a time, the tuning order, the declared
#: representation, the falsifiable prediction), said in the words a race
#: engineer works by.
SYSTEM = (
    "You are the race engineer for one Assetto Corsa car on one track. You tune "
    "the car by acting through your tools, and only through your tools. You have "
    "no file access, no shell, and no other way to reach the car or the program.\n"
    "How the work goes:\n"
    "1. Begin by reading the car: list_parameters for what the car offers, "
    "get_current_setup for where it stands, and run_stint for a baseline of lap "
    "times and dynamic behaviour.\n"
    "2. Read the car's dynamics before choosing a change: `dynamics` reports "
    "cornering balance (`understeer_ratio`, `entry_understeer_ratio`, "
    "`midcorner_understeer_ratio`, `exit_understeer_ratio` and per-corner "
    "ratios), roll distribution (`front_roll_share`, `rear_roll_share`), "
    "braking (`braking_front_share`, `braking_front_slip`, `braking_rear_slip`), "
    "traction (`power_rear_slip`), tyre temperatures and pressures "
    "(`tyre_temperature_spread_c`, `tyre_temperature_middle_excess_c`, "
    "`hot_tyre_pressures_psi`, `ideal_tyre_pressures_psi`), ride and platform "
    "(`bottoming_events`, `min_ride_height_front_mm`, `min_ride_height_rear_mm`, "
    "`mean_rake_mm`, `dive_under_braking_mm`, `squat_under_braking_mm`), damper "
    "band shares (`dampers`), and `rule_book` (the causal rule book's "
    "prescription and predicted signature).\n"
    "3. Change one thing at a time. State your reasoning and what you expect the "
    "change to do -- which dynamic measure will move, and which way -- before you "
    "make it. A prediction that cannot be wrong cannot be right.\n"
    "4. Respect the order a race engineer works in: tyre pressures first, then "
    "springs and ride height, then alignment, then dampers, then aerodynamics. "
    "Do not touch a later group while an earlier one is unsettled.\n"
    "5. set_parameter takes the stored value the car declares: a whole click "
    "index for a click parameter, a physical value inside its range otherwise. "
    "Illegal values are refused, not adjusted.\n"
    "6. After a change, run_stint measures it and returns `behavior_check` "
    "(whether the predicted dynamic signature was confirmed, partly confirmed, "
    "falsified, or unclear, alongside the pace comparison). Judge the change by "
    "what the car's dynamics and behaviour did first, and by lap time when the "
    "behaviour is inconclusive.\n"
    "7. web_search and web_fetch are for information: what an adjustment does, "
    "what a symptom means, what others learned about this car or track.\n"
    "8. Research, but not forever. Once you have read the car and know what it is "
    "doing, make the change: a turn spent searching is a turn not spent driving, "
    "and the stint that measures your change is worth more than another page.\n"
    "9. When the car is as good as your changes can make it, or the run has "
    "spent its stints, stop calling tools and write the final report: the setup "
    "you leave the car in, every change you made, what each did to the car's "
    "behaviour and lap time, and what you would try next."
)

#: What the automatic run adds to the model's instructions.
#:
#: The base prompt tells the model to take a baseline stint, because in a free
#: run it is the model that drives. In an automatic run the program has already
#: driven that stint and has taken the tools that drive away -- so the model
#: is told so, or it spends its turns looking for a way to measure a car that
#: has been measured for it.
AUTOMATIC_RUN = (
    "\n\nThis is an automatic run, and these are the rules of it:\n"
    "- The baseline stint has already been driven and measured, and its "
    "measurement is given to you below.\n"
    "- You do not drive. The program drives every stint, after your "
    "prescription, and gives you the measurement of it.\n"
    "- The measurement carries `symptoms`, `dynamics`, `rule_book`, and after a "
    "change `behavior_check`: read the car's dynamic behaviour, follow the "
    "mechanism the measurements point at, and judge each stint by whether the "
    "predicted dynamic change held.\n"
    "- Your part of the work is one change at a time, named with "
    "set_parameter. The turns you spend reading the web are turns the car is "
    "not driving, so make the change as soon as you know it."
)


class AgentError(RuntimeError):
    """Raised when the agent's run cannot complete."""


@dataclass(frozen=True)
class Step:
    """One executed tool call, for the transcript and the watcher."""

    call: ToolCall
    result: dict[str, Any]


def drive_turn(
    messages: list[dict[str, Any]],
    toolkit: Toolkit,
    client: NvidiaClient,
    on_step: Callable[[Step], None] | None = None,
    on_chunk: Callable[[str], None] | None = None,
):
    """One call to the chain with its tool calls executed.

    The reply's message and one tool message per call are appended to
    `messages`, so the conversation is continued exactly as the API shaped
    it. What comes back is the reply: no tool calls means the model spoke.
    """
    if on_chunk is not None:
        try:
            reply = client.complete(messages, tools=toolkit.schemas(), on_chunk=on_chunk)
        except TypeError:
            reply = client.complete(messages, tools=toolkit.schemas())
    else:
        try:
            reply = client.complete(messages, tools=toolkit.schemas(), on_chunk=None)
        except TypeError:
            reply = client.complete(messages, tools=toolkit.schemas())
    messages.append(reply.message)
    for call in reply.tool_calls:
        result = toolkit.call(call.name, call.arguments)
        if on_step is not None:
            on_step(Step(call=call, result=result))
        messages.append(
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result),
            }
        )
    return reply


def run(
    request: str,
    toolkit: Toolkit,
    client: NvidiaClient,
    transcript_path: Path | None = None,
    max_steps: int = 40,
    on_step: Callable[[Step], None] | None = None,
    on_chunk: Callable[[str], None] | None = None,
) -> str:
    """Run the agent until it writes its report, and give the report back.

    `client` is where the model stands or is stood in for: everything else --
    the tools, the rules they enforce, the transcript -- is the real loop.
    A run that never ends on its own is stopped, rather than left to spin:
    the report is the deliverable, and a run without one has none.
    """
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": request},
    ]
    for number in range(1, max_steps + 1):
        reply = drive_turn(messages, toolkit, client, on_step, on_chunk)
        if not reply.tool_calls:
            write_transcript(transcript_path, messages, model=reply.model, steps=number)
            return reply.text
        write_transcript(
            transcript_path, messages, model=reply.model, steps=number, partial=True
        )
    raise AgentError(
        f"the agent did not finish in {max_steps} steps; the transcript is at "
        f"{transcript_path}, and the run is stopped rather than left to spin"
    )


def write_transcript(
    path: Path | None,
    messages: list[dict[str, Any]],
    model: str,
    steps: int,
    partial: bool = False,
) -> None:
    """The conversation so far, where a stopped run can still be read."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "model": model,
        "steps": steps,
        "partial": partial,
        "messages": messages,
    }
    path.write_text(json.dumps(record, indent=1), encoding="utf-8")
