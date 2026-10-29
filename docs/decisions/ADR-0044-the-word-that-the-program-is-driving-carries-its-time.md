# ADR-0044 — The word that the program is driving carries the time it was written

- Status: accepted
- Date: 2026-10-29
- Decided by: three stints lost on one night, all with the same symptom
- Relates to: ADR-0041

## Context

Three sweeps of one adjustment were run at eight laps each, and all three failed
the same way: the game counted one lap and then nothing for three minutes, and
the wait gave up saying the car was not driving.

The telemetry said something else. Read from the log the bridge was writing:

    t      speed_kmh   gas   brake  steer   lap_count
    60.1     128.0      ...   ...    ...     0
    74.9      97.0     0.41   ...   -67.2    0      <- the last input of the lap
    80.1      52.9     0.00   0.00   0.00    0
   100.1      18.6     0.00   0.00   0.00    1
   135.1      13.2     0.00   0.00   0.00    1
   162.2       0.2     0.00   0.00   0.00    1
   470.5       0.0     0.00   0.00   0.00    1

The driver's hands came off at 74.9 seconds: throttle, brake and steering all
went to zero together and the car coasted. That is what
`physics.setCarAutopilot(false)` does, and the app calls it in exactly one
place, the branch that runs when the program is not driving.

The app had been told to park. It was not: `var/telemetry/drive.txt` said
`active=1` for the whole stint, and the tool only wrote `0` in its `finally`
after giving up. So the value the app acted on came from somewhere else.

It came from the run before. The patch's shared storage keeps whatever was last
stored under a key, and the answer to "is the program driving" was a value with
nothing to say when it was written. A `0` left by a finished run and a `0`
written a moment ago were the same thing to the app. The game's own log shows
the app being loaded again in the middle of that stint -- a log with a header
and no rows appeared at 21:18:01, and the wheel was released at 21:18:04 -- and
an app that is loaded again reads the patch's storage before the bridge has had
a chance to write anything into it.

So the fault is not that a value was wrong. The fault is that the value could
not be checked, and the design had no way to tell a live answer from an old one.

## Decision

**The word carries the time it was written.** `drive.txt` holds two lines:

    active=1
    written_at=1793280000.000

The answer is written first, so a reader that catches the file half written
still has the whole answer in front of it.

**The program writes it again while it waits.** `channel.keep_driving()` writes
it at most once a second, and the three places that wait -- for a session, for
laps, and for the app's answer to a change of the setup -- call it on every
poll. A program that is working says so; a program that has been killed says
nothing.

**A word older than sixty seconds is a program that has gone.** The app parks
the car for it, and it says which of the two reasons it acted on:

    ACAutoTune: the car is handed back because the program has not written for
    312 seconds, so it has stopped

**A word with no time on it is taken as it is.** Every run before this one wrote
that, and an old program is not a reason to stop a car.

## Consequences

- The stale-read fault is gone: an app loaded again in the middle of a stint
  reads a value written within the last second, and keeps the car moving.
- A program that is killed now hands the car back by itself. Before, the car
  lapped until the next run wrote the flag or the game was closed, which is the
  fault ADR-0041 was written for, in its other half.
- The word is worth sixty seconds, so the program may pause for up to that long
  -- reading a session's log, deciding a change -- without the app taking the
  car away. A stint's laps are not measured while it does, because the car is
  between rounds.
- What it costs: the app, the bridge and the program have to agree on the
  second line, so an installation with an old bridge relaying an old file still
  behaves as it did. The bridge check that refuses a stale installation covers
  this, and `acautotune telemetry` says which build is installed.
- The two constants are tied together by a test: the heartbeat has to be at
  least four times shorter than the freshness, or a program that is still
  writing would be taken for one that has stopped.
