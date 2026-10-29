# ADR-0038 — The game is in front when its program is, not when one window is

- Status: accepted
- Date: 2026-10-29
- Decided by: a fault reported from a real run
- Corrects: ADR-0035, ADR-0036

## Context

The restart fix of `ADR-0037` worked: the endless reloading stopped. The next
run then started the game, and the game window showed a few frames and settled
— and the program did nothing at all. It never moved the pointer to the corner,
never pressed the arrow, never pressed Enter. No drive, no round, no message
that anything had gone wrong with the menu.

The step that failed is the one between finding the window and moving the
pointer: bringing the game to the front. Three faults met in it.

**It asked one window to be in front, by handle.** `the_game_window_handle()`
returned whichever window of `acs.exe` the window list yielded first, and the
foreground check then demanded that **that exact handle** be in front:

```python
if _user32.GetForegroundWindow() != hwnd:
    raise ScreenError("the game's window could not be brought to the front...")
```

The game shows more than one window while it starts. Windows put one of them in
front. If the handle the program had picked was not the one Windows chose, the
check failed with the game plainly in front — the program refused to move the
pointer or send a key, and the run stopped with a message about the foreground
that named nothing the owner could act on.

**It picked the first window, not the interface.** The window list order is not
the size order. A small window of the game's own can come first, and the
interface is drawn in the largest.

**It gave up after one refusal.** The system refuses to hand the foreground to
a program that is not itself in front, and keeps refusing until it has seen
some input. There is a known answer to that, and it was not used.

## Decision

**The program is what has to be in front.** After the request, the program is
front when the window in front belongs to `acs.exe` — whichever of its windows
that is. The check no longer names a handle.

**The largest window is the interface.** Every visible titled window of the game
is collected, and the largest is the one that is raised and the one the pointer
is put in the corner of. The corner is taken from the window that ended up in
front, so the pointer and the keys always belong to the same window.

**If raising is refused, the refusal is lifted and the attempt is repeated.**
Windows keeps refusing until it has seen input. A lone Alt press and release is
the smallest input that lifts it, it reaches no handler that opens anything on
its own, and the whole list of windows is tried once more after it.

**No menu key is ever sent to another program.** If the game is still not in
front after both attempts, the run stops and says so. The only key that may have
been sent by then is the lone Alt, which is what asks for the front.

## Consequences

- The step that stopped the run now succeeds whenever the game is in front, by
  any of its windows, which is the ordinary case.
- The pointer and the keys are aimed at the window that has the corner, so a
  splash window cannot take the corner meant for the menu.
- A run that still cannot take the front stops before touching anything, with a
  message that says to click the game's window once — which is an action the
  owner can take, unlike the message it replaces.
- What is still unverified: whether this run's failure was the handle check, the
  window choice, or the refusal. The three are fixed together because they are
  in one step and each is a real fault; the next run says whether the step now
  passes, and the message if it does not.
- What this does not fix: nothing outside the game can tell whether its menu is
  drawn. The sequence is unconditional, and a run that presses into a loading
  screen fails at the next step rather than being detected here.
