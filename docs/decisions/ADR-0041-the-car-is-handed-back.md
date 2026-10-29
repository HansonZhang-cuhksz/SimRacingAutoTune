# ADR-0041 — The car is handed back when the program stops driving

- Status: accepted
- Date: 2026-10-29
- Decided by: a fault reported from a live run
- Relates to: ADR-0010, ADR-0039

## Context

The owner reported that the test drive was at its 96th lap, and asked whether
that was normal. It was not: the program had finished at 16:15, and the car
was still lapping at 18:14, past a hundred and six laps.

The app hands the car to the game's own autopilot at the start of a session.
Only the game can take it back, and nothing in the program ever asked. So the
autopilot stayed on, and a practice session runs until the game is closed.

Three things were wrong behind that.

**The program never said it had finished.** The app has no way of knowing that
a round is over, or that the last round was the last one; it only knows that
the game is running and the car is not its own.

**The app gave no sign of ending.** `physics.setCarAutopilot(true)` was the
only half of the switch that was ever used.

**And a lap comparison counted a car that had stopped.** Found while measuring
the 106-lap session, and worth recording here because it is the same fault in
a different place: the pace comparison counted every lap the game counted,
and the autopilot took the car into the pits every seventh lap, where it
stood still for seven and a half seconds and then pulled away again. Two kinds
of lap have to be left out, and they are not the same kind:

    the lap out of the pits   81.414 s, 0.88 s below racing speed
                              -- the pit lane here is fast, so the number is
                                 the only thing that says what it is
    a lap the car stopped on  82.147 s, 7.5 s below racing speed, minimum 0.5
    the lap after that        73.950 s, no stop in it at all, but it starts
                              from a standstill

## Decision

**The program says whether it is driving.** `var/telemetry/drive.txt` holds
`active=1` or `active=0`. The loop writes `1` before it asks the game for
anything and `0` in its `finally`, so a run that fails or is interrupted
hands the car back as well. The bridge passes the value to the app through
the patch's shared storage, on the channel the setup changes already use.

**The app parks the car when it is not driving.** Given `active=0` it calls
`physics.setCarAutopilot(false)` once, logs that it did, and stops looking for
the pits Start button. Given `active=1` again it hands the car over and looks
for the button afresh, so the next stint is driven from the beginning.

**A lap comparison counts only laps the car was lapping.** A lap is left out
if the game numbered it one, or if it spent more than two seconds below sixty
kilometres an hour, or if the lap before it did.

## Consequences

- A stint that ends leaves a car that stops, not a car that laps until the
  game is closed. Measured before the fix: 106 laps and still going. The
  next stint is the measurement of it.
- A run that crashes or is interrupted still hands the car back, because the
  write is in the `finally` of the loop.
- The pace comparison is honest about the 106-lap session: 7 laps of the first
  round at 71.729 s against 82 laps of the second at 71.702 s, which is a gain
  of 0.027 s against a yardstick of 0.021 s. Before the pit laps were left
  out, the same data reported a loss of 1.34 s, which was the car standing in
  its pit box.
- What it costs: the app needs the bridge to be current, because the value
  travels through the patch's storage. A stale bridge means a car that is
  never handed back, which is the fault this exists to prevent -- so the
  pre-flight check that refuses a stale bridge is now protecting this too.
- **Verified on this machine**, twice: on a four-lap stint, and then on a
  two-round stint that parked the car and picked it up again. The game's own
  log holds the whole cycle:

      ACAutoTune: the program is not driving, so the car is handed back
      ACAutoTune: the program is driving again
      ACAutoTune: the program is not driving, so the car is handed back

  and after each hand-back the car's published speed was 0.0 km/h, measured
  twice six seconds apart. Before the fix the same situation ran to a hundred
  and six laps.
- The two-round stint also measured what the park-and-pick-up costs: the
  second round's session is started by the program as usual, and the app
  presses the pits Start button again because its state was reset. Nothing
  about the round changed; 4 laps then 4 laps, and the change was compared
  the same way.
- **Every command that drives does it, and a test says so.** `tune` was the
  only command that had the hand-back; `sweep` and `drive` drive the car too
  and would have left it lapping in exactly the way that was reported. Both
  now write the flag before they ask for anything and clear it in their
  `finally`, and `tests/test_every_driving_command_parks.py` reads the three
  commands' own source and refuses a command that sets the flag without
  clearing it inside a `finally`. The guard is a source check because the
  fault it prevents is a missing line, and a missing line is what a test of
  behaviour reads as "the car was parked" when the game was simply closed.
