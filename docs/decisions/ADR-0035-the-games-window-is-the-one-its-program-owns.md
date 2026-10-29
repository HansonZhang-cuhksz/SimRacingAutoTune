# ADR-0035 — The game's window is the one its own program owns

- Status: accepted
- Date: 2026-10-29
- Decided by: a fault reported from a real run
- Corrects: ADR-0032

## Context

The owner ran the whole search:

```
acautotune tune --car bmw_z4_gt3 --track magione --rounds 4 --apply --launch
```

and it did not start the game. What it said was `the game is already up; the
program presses Drive in it`, then Content Manager came to the front, then
`the game's window could not be brought to the front`, and then the program sat
there until it was closed.

The cause is one line of ADR-0032. The window was found by a word in its title,
and the words tried were `assettocorsa` and `content manager`:

```python
WINDOW_NAMES = ("assettocorsa", "content manager")
```

Content Manager's title is *Content Manager*, and the check lowercased and
stripped the spaces, so the launcher matched. Everything after that followed:
the program believed the game was up, so `--launch` started nothing; it then
aimed the key at the launcher's window; the foreground call was made against a
window that is not the game, so the check that the window is in front failed;
and the failure was printed while the program went on to wait five minutes for
a session nobody had asked the game for.

That last part is the second fault. The wait was written to say what it saw and
carry on, which reads well in a docstring and is wrong in practice: after a
press that did not happen there is nothing to wait for, and a program that
waits anyway is a program that looks stuck. It was reported as stuck, which is
what it was.

## Decision

**A window is identified by the program that owns it.** The window the key
belongs to is the visible, titled window owned by `acs.exe`, and that is the
only window the program will bring forward or send a key to. The title is not
consulted at all, and the launcher is not a candidate.

The name of the program lives in one place, `GAME_EXECUTABLE` in
`reference/screen.py`, and `reference/game.py` takes it from there, so the
program that is started and the window that is looked for cannot drift apart.

**The first wait keeps its short timeout** -- six seconds, so a session that is
already running is not disturbed.

**A press is repeated, a bounded number of times.** The game takes tens of
seconds to open its menu after it is started, so a single Enter sent while the
game is loading is a press the menu never sees. The key is sent, the session is
given forty-five seconds, and the key is sent again if nothing came, up to three
times. It is not sent again while the patch is publishing a car, because a
session is then already on its way.

**A run that cannot start a session stops and says why.** Two cases: the game
is not running, in which case the reason names `--launch`; and the key was sent
three times with no session, in which case the reason says the game is up and is
not showing the menu that key starts a session from. Both raise the error the
callers already report and exit with, so the search stops at round one with a
sentence rather than at minute five with nothing.

## Consequences

- `--launch` starts Assetto Corsa. It is told apart from Content Manager by the
  process behind the window, so having the launcher open no longer means the
  game is up.
- The window that is brought forward is the game's own, so the check that it
  came to the front is a check about the right window, and a key is only sent
  to a window that is in front.
- A run that cannot start a session ends in about a minute and a half with a
  reason, instead of five minutes of apparent silence.
- What is still not known: whether the game's menu is up at the moment the key
  is sent. Nothing outside the game says so, so the press is repeated instead.
  A log from a run that repeats it will show whether the first press ever lands.
- What this does not change: the launcher is a part of this tool's world --
  setups are installed with it and the bridge zip is dragged onto it -- but the
  program never sends it a key.
