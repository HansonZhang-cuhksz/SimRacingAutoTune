# ADR-0016 — Each round of the loop runs in a session of its own

- Status: accepted
- Date: 2026-10-28
- Decided by: reading the game's own behaviour, and the tool's own logs

## Context

The loop drives, measures, prescribes one change, and drives again. Each
round has to be measured on the car as it was in that round, and the car's
state is the setup it is running.

The bridge writes one log per session, and the game's lap counter counts
the laps of the session it is in. A session that was already running when
the program began therefore holds two kinds of lap in one log: the ones
that were already there and the ones the program drove. The laps the game
counted before the round began are not a measurement of the round.

The same thing happens between two rounds. The counter is the session's
counter, so a round that read the counter as it stood would count the laps
of the round before, and the change would be measured against the car as it
was before the change.

The game restarts a session on request: the patch publishes the session
control, and asking for a restart starts the session again. Each session
gets a log of its own, and the counter starts again from nothing.

## Decision

Every round runs in a session of its own.

The program asks for the restart at the start of the round, and the log of
the round before is named. The log of the round is the one that is not that
one, and the laps are counted in it. The round says so when the session
does not start again, rather than counting laps that belong to the round
before.

The change of the setup is made in the session that has just been measured,
so that the session that follows it runs with the change in it, whether the
game reads the change from the file it keeps or keeps it in memory.

## Consequences

- The laps of a round are the laps that round drove, and the measurement is
  made on them alone.
- A round needs the session to start again, and the patch's restart is what
  starts it. A session that does not start again is a fact the tool
  reports, not a round that quietly measures the wrong laps.
- The laps of a session the driver had already driven are not thrown away:
  they are in the log of that session, which is the log of the round before
  the first one.
- The car is put back at the line at the start of every round, so the
  rounds begin from the same place.
