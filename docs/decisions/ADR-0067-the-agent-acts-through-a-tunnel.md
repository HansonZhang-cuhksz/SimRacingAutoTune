# ADR-0067 — The agent acts through a tunnel, and the tunnel is the only thing it is given

## Context

The owner asked for an agentic scheme on top of the program: a model that
tunes the car from what the driver wants and what the car does, acting on its
own across stints. He set the terms. The model comes from his NVIDIA key
(`NVIDIA_API_KEY`, the build.nvidia.com endpoint), with a downgrade chain of
four models — step5, then deepseek-v4.1-flash, then glm5.3-flash, then
minimax-m3.1-flash — and a run stops with a raised error when all four time
out. The agent may read every tunable parameter the car declares, search and
fetch the web, change each parameter, start the game, and read back the car's
behaviour and lap times. It may touch the car's parameters only through the
tunnel the program provides, and it may not modify program files, the source
above all.

The second term is the load-bearing one. A model asked politely not to touch
the source will sometimes touch the source; the only enforcement that does
not depend on the model's mood is the shape of what it is given. The program
already had the other half: the request-numbered channel the in-game app
reads, the per-parameter declarations with their stored representations, the
rule that an illegal value is refused rather than clamped, and the
measurement path `diagnose` uses. None of that needed to be rebuilt; it
needed to be the only door.

The four names the owner gave are the endpoint's own names for those models
with their publisher prefixes (`stepfun-ai/step-5-preview`,
`deepseek-ai/deepseek-v4.1-flash`, `z-ai/glm-5.3-flash`,
`minimaxai/minimax-m3.1-flash`), verified against the endpoint's model list
on 2026-11-01. They are pinned in a test so a silent rename cannot slide the
chain to a model nobody chose.

## Decision

The agent is a new layer, `src/acautotune/agent/`, in three parts.

**The client walks the chain on timeouts only.** One turn posts to
`https://integrate.api.nvidia.com/v1/chat/completions` with the first model;
a timeout moves to the next; when all four have timed out the call raises
`EveryModelTimedOut` and the run stops, which is the owner's "pause and raise
error". Any other failure — a refusal, a server error, unreadable JSON —
stops at the model that said it, because those are facts about the request or
the key, and the next model would be given the same broken thing. The chain
can be retargeted without a code change through `ACAUTOTUNE_NVIDIA_MODELS`.

**The tunnel is seven tools and nothing else.** `list_parameters` reads the
car's own declaration — names, tabs, and the stored representation per
parameter, exactly as rule R1 requires. `get_current_setup` reads what the
car is running, from the game's own published state first. `set_parameter`
validates the value against the declaration and refuses anything outside it,
whole clicks for a click parameter and the declared range otherwise (rule
R2), and the change travels the same request-numbered channel every other
change in the program uses. `launch_session` waits for the session and says
the program is driving. `run_stint` restarts when a change is waiting, drives
the laps, and measures them the way `diagnose` does — the game's counted lap
times, the steady laps the measurement gate kept, and the symptoms the
behaviour shows. `web_search` and `web_fetch` answer the model's questions
about the world; the fetch takes http and https pages only. The model is
never handed a file path, a shell, or a write of any kind: the way it cannot
modify the program is that there is nothing in its reach that can.

**One change at a time is a gate, not a hint.** `set_parameter` refuses a
second change until `run_stint` has measured the first (rule R3), and the
system prompt states the ordering discipline (rule R4) and the contract that
a prediction precedes each change (rule R6). The rules the tools enforce
would hold no matter what the prompt said; the prompt is there so the model
spends the driver's stints the way a race engineer would.

The loop (`agent.loop.run`) turns until the model answers without tool
calls, and that answer is the report. A run that has not ended on its own
after forty turns is stopped with its reason, and the whole conversation is
written to `var/agent/<car>__<track>.json` as it goes, so what the agent did
can be read afterwards the way the optimizer's evidence can.

The entry point is `acautotune agent --car <car> --track <track> [--launch]
[--goal "..."]`. With `--launch` the run takes the session file over and
starts the game first, the same two steps the optimizer's `--launch` takes.

## Consequences

- The agent inherits every rule the tunnel inherits: values in the declared
  representation, refusals instead of clamps, one change per measurement, the
  tuning order in the prompt and the channel's request numbers underneath.
- The model can be wrong about the car but it cannot be wrong about where a
  value landed: the app in the game applies what the channel carried, and the
  stint that follows measures it.
- A refusal — an illegal value, a second change too soon, a game that said
  no — comes back to the model as the tool's answer, so it can read the
  reason and carry on; only a timed-out chain and a run past its bound stop
  the run.
- What this does not do: the agent proposes and judges its own changes; it
  does not extend the rule book, which stays the program's to change. The
  symptom set is as finite as it was. Nor does the agent's run certify
  anything: it is an engineer with stints, not a proof over the setup space.
