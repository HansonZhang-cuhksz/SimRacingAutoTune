# ADR-0039 — The car is let out of the pits by the app, and the session's laps get a file of their own

- Status: accepted
- Date: 2026-10-29
- Decided by: two faults measured in a live run
- Relates to: ADR-0010, ADR-0016, ADR-0037

## Context

The first live run of the whole loop was driven out by hand, and two faults were
found in it that no amount of reading the code would have found.

**The car stood in the pits and never drove.** The session was running -- the
game's own panel said `PRACTICE`, the clock ran on for twelve minutes, the
patch published the car's state -- and the car sat in its pit box with the
engine turning and the brakes on, at 1 km/h, and no lap was ever counted.

The patch's own panel was on the screen at the top left, with three buttons:
*Restart Session*, *Skip Session*, *Exit*. And the game's own API says what
the second one is for:

```
---Tries to start the race (pretty much, just to press Start button in pits menu).
function ac.tryToStart(instant) end
```

A session that has loaded leaves the car in the pits and waits for the Start
button of the pits menu. Nothing outside the game can see that button, and a
program outside the game cannot press it. The app that runs inside the game
can, and that is the game's own way of doing it.

**The laps of a restarted session went into the file of the session before.**
The second round of the run said so:

```
the session did not start again: the game kept the session it was in, so the
laps of this round are not there to be counted
```

The restart had worked. The game's own lap counter went from seven back to
zero and the car went round the lap again. But the bridge had opened its log
when the car first appeared and never opened another, so the laps of the new
session were appended to the file of the old one -- and the tool, which tells
one round's laps from another's by which file they are in, could not tell them
apart.

## Decision

**The app presses the game's own Start button.** When the car has stood still
in the pits for three seconds, the app calls `ac.tryToStart(true)`: the
game's own way of pressing the button, with the fade-in skipped. It is done
once per session, and it is done again for the next session when the car is
out of the pits and moving.

**A session that starts again gets a log of its own.** The bridge watches the
game's own lap counter, and when it goes back down -- which is what a session
that has been replaced looks like -- the file that is open is closed and a
new one is opened. The row that says so is the first row of the new file. The
name of a log is made unique, so a session that starts again in the same second
as the one before it cannot overwrite it.

**The first round does not restart the session.** The session the first round
measures is the one the program has just started, so there is nothing to
restart. Asking for a restart there is refused by the game, because the
session has not begun -- the car is still in its pit box -- and a refused
restart leaves the round measuring the session it was supposed to replace.

## Consequences

- The car drives. Measured: eight laps at Magione with a best of 71.679 s,
  against the atlas's 72.015 s from a session driven by a person.
- A round's laps are in a file of their own, and the tool can tell one round
  from the next.
- The Start button is pressed by the game's own API and not by a click on a
  place worked out from a picture, which is what the rule about clicking
  unrecognised places is there to prevent.
- What is still unknown: whether the car needs the Start button in every
  session or only in the first one after the game has been started. The app
  presses it whenever the car stands still in the pits, which covers both.
- What this does not change: the tool still asks for a restart between rounds,
  and the restart is still the patch's own, written into its shared memory and
  taken back. That part was measured working.
