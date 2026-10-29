# ADR-0037 — A restart is a request, and a request is taken back

- Status: accepted
- Date: 2026-10-29
- Decided by: a fault reported from a real run

## Context

The owner ran the search with `--launch`. The game started, and then its window
reloaded over and over with no progress at all -- reported, exactly, as looking
like somebody continuously clicking "restart session".

That is what it was. The tuning loop restarts the session at the start of every
round, so that the laps counted are the laps that round drove. It did it through
`SessionControl.restart()`, which writes one byte into the patch's session
control:

```python
def restart(self) -> None:
    """Ask for the session to start again."""
    self.apply(restart=True)
```

The patch reads that control as part of its own update, which happens every
frame. A request that is written and left there is therefore a request acted on
every frame, and the session starts again and again for as long as the program
runs.

The project already knew this. `reference/session.py` says it in the docstring
of the function that asks the patch to hand over a car: *"The request is taken
back once the car answers, because the patch reads the session control as part
of the session's own update: left in place, the session starts again and again."*
That function does take it back, on both of its paths. The restart the loop uses
did not, and nothing caught it because the loop's restart had never been run
against a real game before.

## Decision

**A request is written, given time to be read, and written back.**

`SessionControl.restart()` writes the restart, waits `RESTART_DWELL_S`, and
writes it back. The write-back is in a `finally`, because a request left behind
by an interrupted run outlives the program: the patch goes on acting on it with
nobody watching.

**The dwell is measured in frames, not in convenience.** The patch reads once a
frame, so the request has to survive at least one read and must not survive into
a later second. One hundred and fifty milliseconds is nine frames of a game
running at sixty a second and three of one running at twenty, which covers a
game that is loading slowly, and it is short enough that a second restart is
never asked for.

**A run takes the controls back before it asks for anything.**
`SessionControl.release()` writes the flags as they are when nothing is asked
for, and the rig calls it when it takes the game. A game still restarting from
an earlier run -- from a program that was killed while a request was written --
is cleared before the new run waits for a session that could never settle.

**The rule is written where the next person will read it**: the restart is the
only one of these flags that is a request rather than a state. The pause and the
time scale are states and are meant to stay. The collision switch is a state
too. A reader adding a fourth flag has to ask which kind it is.

## Consequences

- A round restarts the session once and drives it. The window stops reloading.
- A run that is interrupted cannot leave the game restarting: the write-back is
  in a `finally`, and the next run clears anything left anyway.
- What this does not fix: nothing outside the game can tell whether the patch
  acted on the request. The dwell is a bound on the reading, not a confirmation
  of it. If a round's session failed to restart, the round measures the laps of
  a session it did not restart, and the loop's own rule -- a round whose log is
  the same as the round before is not a result -- is what catches that.
- What is still unknown: whether the first restart the owner saw was one
  restart repeated by the patch, or one restart per round. The log of that run
  will say, and the fix makes the question moot for a session that completes.
