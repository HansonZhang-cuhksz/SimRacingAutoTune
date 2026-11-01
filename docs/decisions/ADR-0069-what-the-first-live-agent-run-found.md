# ADR-0069 — What the first live agent run found

## Context

`ADR-0068` describes the automatic run: the program drives the stints, the
model prescribes, the measurement judges. It had never been run against the
game. The owner then said that from now on the program could be tested on its
own, and that a real-game test was no longer blocked.

The first live run on 2026-11-01 found five things that no amount of reading
the code would have found, and each of them changed the program.

## What was found, and what changed because of it

**The game's own restart request is not taken.** The run asked the game to
start the session again between stints, and the game kept the session it was
in: "the session did not start again". The request is written into shared
memory, given time to be read, and taken back — the sequence is right — and
the patch does not act on it while the session is running.

So the run stopped asking. A stint now measures the laps that began after
the stint began, and after a change the laps that began after the change; the
session carries on. The lap in progress when a change lands is a lap of both
setups and is left out. The mark is the row the log had at that moment, and
it belongs to the log it was taken in.

The watcher grew with it: `LiveLaps` counts the laps of the session, and a
stint that continues a session another run left open would count that
session's laps as its own. It now also counts the laps *since it started
reading*, which is what a stint has to know.

**The session file must not go back while the game is still reading it.**
The first attempt failed like this: the run started the game, gave the
session file back before the game had read it, and the game then opened the
owner's multiplayer session and failed its handshake
(`RaceManager::initOnline` in the game's own log). The owner's file says
`[REMOTE] ACTIVE=1`, because that is the session they last played.

The file is now held for as long as the game may read it, and a game this
program started is closed before the file goes back — unless a session
opened, in which case the game has already read the file and will write its
own when the session ends. A game the owner started is never closed.

**One of the chain's models is slow and variable.** Measured on this machine
against the owner's NVIDIA endpoint, with the key in the user's own
environment block rather than in the shell. The question was the one the run
asks: the system prompt, the tool schemas and a stint's measurements.

| model | three-word question | a real agent turn |
|---|---|---|
| `stepfun-ai/step-5-preview` | 21 s, once; over 300 s another time | 504 after 302 s |
| `deepseek-ai/deepseek-v4.1-flash` | 16 s, then 86 s | 295 s, one tool call |
| `z-ai/glm-5.3-flash` | 2 s, then over 90 s | 302 s, no tool call at all |
| `minimaxai/minimax-m3.1-flash` | 58 s, then 63 s | 76 s, then 84 s, one tool call |

Four things follow. The budget for a turn was 300 s, which a real turn
reached exactly: it is now 600 s. A model that did not answer is slow and not
broken — it hung for five minutes on one call and answered in twenty-two
seconds on the next — so it is asked last rather than never. A reply with
neither words nor a tool call is not an answer: one model spent its whole
token budget thinking and returned nothing, and the chain moves on to the
next. And a 504 is a timeout wearing a status code: the endpoint's own
gateway gave up on one model after 302 seconds, and the chain moves on for
it the way it does for a timeout.

The owner's order — step5, deepseek, glm, minimax — is the worst order for
this workload by the measurement: the first model answers 504 after five
minutes, the third answers nothing after five minutes, and the model that
answers a real turn fastest is the last. The order is the owner's and stays
the default; `ACAUTOTUNE_NVIDIA_MODELS` changes it without touching the
code, and `minimaxai/minimax-m3.1-flash` first is the setting that makes a
run four times quicker.

**The key is in the machine's own settings.** `NVIDIA_API_KEY` was set in
Windows' user environment, which a process started before it was set does not
inherit. The program reads the user's own environment block as well, so it
finds the key on the machine that has it.

**The agent needs more than three turns to prescribe.** It read the car's
parameters, read the setup, searched the web twice, and prescribed on its
third turn. Three was the edge of that, so the budget is six.

## What the run proved

The mechanism works end to end, in the game, with nobody driving:

```
stint 1 counted 8 laps, best 72.036 s
tool list_parameters({}) -> ok
tool get_current_setup({}) -> ok
tool web_search({...}) -> ok
tool web_search({...}) -> ok
tool set_parameter({"key": "PRESSURE_LF", "value": 26}) -> ok
  change PRESSURE_LF: 16.0 -> 26.0
stint 2 counted 8 laps, best 72.789 s
  put back: stint 2 is not better than stint 1; PRESSURE_LF is put back to 16.0
```

The agent read the car, researched it, prescribed one change, and the change
was applied to the car through the channel. The stint measured it, the
measurement was slower than the baseline, and the program put the change back
and told the model why. That last line is the whole point of the incumbent
rule: a run that handed over the last change it tried would have handed over
a slower car than the one it had already found.

The run then stopped on its own: the agent spent its next three turns
researching (two searches and two page fetches) and had not prescribed when
the turn budget ran out. Three turns was the edge of that, and the budget is
now six. The session file went back to the owner exactly as it was, and the
car was left in the setup the baseline measured.

## Consequences

- The automatic run no longer depends on the game's restart. It depends on
  the session carrying on, which it does.
- The evidence of a run is written after every stint, not at the end: six
  stints is an hour of driving, and a run that is stopped half way through
  has still measured something.
- The chain's order is the owner's, and it is a poor order for this workload
  measured today: `minimax-m3.1-flash` answered a real turn in 76 s with
  three tool calls, `deepseek-v4.1-flash` took 295 s for one. The order can
  be changed with `ACAUTOTUNE_NVIDIA_MODELS` without touching the code.
- What this does not do: the fast dampers are still outside the domain
  (`PLAN.md` Q5), and the rule book is still the program's, not the model's.

## Amendment, later the same night — the game runs cheap, and the owner's display is put back

The owner asked for it: in every real run, testing or deployment, the game is
run windowed, at the lowest quality and the smallest resolution, with the
framerate limit as low as it can go, so that the run asks less of the
machine. After the run the owner's fullscreen mode, quality, resolution and
framerate limit are back.

The settings live in the user's own `cfg/video.ini` in the Documents folder,
not in the game's install, so reducing them is a change to the owner's copy
and not a change to the game. `reference/display.py` keeps the original bytes
in a copy under `var/` written once and never replaced, writes the reduced
settings, and puts the file back byte for byte.

One of the four is left alone, and the reason is the owner's own condition
("if not related to car physics"). The framerate limit *is* related: the
bridge writes one row of telemetry per rendered frame, so a low limit makes
the measurement coarse, and in Assetto Corsa the simulation runs at the frame
rate. A run that measures the car therefore keeps the owner's framerate, and
says so; a run that only wants the game to use less may lower it.

The game writes its own settings when it closes, so a run that ends while the
game is up may find the reduced settings on disk again. The copy under
`var/` is the authority and the next run puts it back before it reduces
anything — the same rule the session file follows.

Checked on the owner's own file: reduced to 640x360, windowed, no anti-aliasing
and no post-processing, and back byte for byte.
