# ADR-0042 — The first round restarts a session that already has laps in it

- Status: accepted
- Date: 2026-10-29
- Decided by: a fault measured in a live run
- Corrects: ADR-0039

## Context

`ADR-0039` had the first round of a search skip the restart, because the
session that round measures is the one the program has just started, and the
game refuses a restart while the car is still in its pit box waiting to be let
out.

That is true of a session the program started. It is not true of a session that
was already running. A run against the game that was already up -- the car
parked in a session the stint before it had left -- failed like this:

```
round 1 of 3
waiting for the session; the program presses Drive in the game if it is at its main menu
the game counted 4 lap(s) and then nothing for 180 seconds; the car is not driving
the car is handed back to the game, so it stops lapping
```

The session already held four laps, counted by the game, from the four-lap
stint before it. The first round did not restart, so it inherited that session,
took its four laps as the four it had driven, and then waited for five more
that were never going to be driven.

The fault is the rule, not the restart: "round one does not restart" is right
only for a session with nothing in it.

## Decision

**The first round restarts unless the session it finds has no laps in it.**

The question is answered from the logs, which is the only place the answer
exists: the newest log the bridge wrote is read, and its lap counter says
whether the session already has laps. A session with laps is a session that was
already running, and a round that does not replace it measures somebody else's
laps and waits for laps nobody asked for. A session with no laps is the one the
program has just started, and it is left alone because the game refuses a
restart while the car is still in its pit box.

**The reading is from the log the reader already uses.** No new signal is
introduced: `telemetry/live.py` counts the laps of the session that is running,
and it is the same reader the round uses to know when its own laps are done.

## Consequences

- A search started against a game that is already up works. Before this it
  failed at round one, every time, with a reason that named the car as the
  problem when the problem was the rule.
- The hand-back was exercised on that failure and worked: the run printed
  `the car is handed back to the game`, the flag went to `active=0`, and the
  car stopped. A failure now costs a round, not a car that laps until the game
  is closed.
- The loop's own test had been reading the machine's real telemetry folder to
  answer this question, which made it depend on what stints happened to be on
  disk. It now reads a scratch folder, and two tests cover the two paths: a
  session with laps is restarted, a session with none is not.
- What this does not change: every round after the first still restarts, and
  the restart is still taken back after one read.

## A second fault found in the same hour

While this was being verified, the drive file in the project said `active=1`
with only the test suite running. The loop's tests call the loop, the loop
writes that file, and the app in the game reads it -- so a suite run with the
game open handed the driver's car to the autopilot. That is a test writing the
driver's real file, which is the one thing a test must not do, and it was
doing it invisibly: nothing in the suite's output said the car had been taken.

`tests/conftest.py` now points the drive file at a scratch file for every test
that runs the loop, and `tests/test_a_test_does_not_drive_the_car.py` says that
the scratch file is not the project's and that the redirection is a working
file rather than a patch that only looks right.

