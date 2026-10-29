# ADR-0045 — A stint watches the car and not only the counter

- Status: accepted
- Date: 2026-10-29
- Decided by: three stints lost on one night, and a diagnosis that was wrong
- Relates to: ADR-0044, ADR-0040

## Context

Three sweeps of one adjustment were run at eight laps each. All three counted
one lap and then nothing, and all three gave up three minutes later with the
same sentence:

    the game counted 1 lap(s) and then nothing for 180 seconds; the car is not
    driving. The game pauses itself when another window takes the focus, and a
    paused game counts no laps

The game had not paused. The log the bridge was writing was growing the whole
time. What it held was a car that had stopped:

    t      speed_kmh   gas   brake  steer   lap_count
    100.1      18.6    0.00   0.00   0.00     1
    135.1      13.2    0.00   0.00   0.00     1
    162.2       0.2    0.00   0.00   0.00     1
    470.5       0.0    0.00   0.00   0.00     1

The car had also stopped off the track. A picture of the screen taken while it
stood there showed a lap timer at 7:38 and the car behind a barrier on the
grass, and the game's own log said `LAP VALID: 1 CUTS:2, COUNT: 1`.

So the wait was reading one channel -- the lap counter -- and could not tell
apart the three things that stop a counter: the game not simulating, the car not
moving, and the car moving where the line is not. Its only answer for all three
was to raise the window and then give up, and its sentence named the one cause
that was not there. The stint cost twenty minutes and produced nothing.

## Decision

**The stint reads the car as well as the counter.** The speed is already in every
row the bridge writes, so `LiveLaps` gives back the last speed read, whether the
car has moved at all in the session, and how many rows it has read.

**The three failures are told apart, and each is answered.**

    the log has stopped growing   the game is not simulating: put its window
                                  back in front, once, and carry on
    the car has stopped after     the car nothing is driving: start the session
    having moved                  again, at most twice, and say so
    the car is moving and the     a lap the game does not count: wait, and say
    counter is not                that the car was moving when it gives up

The order matters: the game not simulating comes first, because a paused game
freezes the speed too and would otherwise look like a car that has stopped.

**A restarted stint says it was restarted.** `DriveReport.restarts` counts them,
and the laps a stint reports are the laps of the session it ended in, because a
measurement compares laps made against one car in one session.

**The reason is built from what was seen.** A car that never moved names the app
and the pits Start button; a log that stopped growing names the pause; a car that
stopped names the standstill and the speed it had; a car that is moving names
that it is driving a lap the game does not count.

## Consequences

- The standstill of 29 October is now answered by the program itself: the car is
  put back by the game's own session restart instead of being waited out.
- A pause is still answered by raising the window, and a pause no longer costs
  the stint: the give-up no longer sends the reader to the focus for a car that
  had simply stopped.
- A stint that goes wrong is now answered about a minute after the car stops,
  where before it waited out three minutes and then failed. What that costs is
  the out-lap a restart needs, about a hundred seconds with the game's driver.
- The car is put back at most twice per stint, because a car that stops again
  after the session started again is a car this program cannot drive on this
  track, and a driver needs to be told that rather than have it tried again.
- What it costs: a stint that has to be started again measures a different
  session from the one it began in, so the laps of the first are not counted.
  The stint's own count starts again, and `restarts` says that it did.
- Not yet seen on a real car: the restart path is tested against a written log
  and a counted restart call, and the measurement that would confirm it is the
  next stint run. Until then this record says what was built and what was
  proved, and the difference is the next run's job.
