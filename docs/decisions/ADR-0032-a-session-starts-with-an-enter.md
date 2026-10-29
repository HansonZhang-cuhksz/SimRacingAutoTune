# ADR-0032 — The session is started with an Enter, not with a click on the button

- Status: accepted
- Date: 2026-10-29
- Decided by: the owner, from a measurement made in the game
- Supersedes: ADR-0028

## Context

`ADR-0028` had the program find the Drive button on the screen by its own
picture and click it, with the picture taken once by the owner. The owner ran
`acautotune drive-button --capture`, put the mouse over the button, and pressed
Enter.

Two things came out of that single press. The capture never completed: the
program waits for a line of input, the owner pressed Enter, and it went on
waiting. And the game started the drive.

The second is the one that matters. The game's main menu starts a session when
it is handed an Enter, which is what its Drive button is the default of. The
button never had to be found, because the thing the button does is reachable
without it.

The first is a fault in its own right, and it is worth recording what it was.
`capture_template` read the press with `input()`, and the shell the command runs
in echoes the line it is given, so the press produced nothing to see and, more
to the point, nothing said afterwards. The owner was left looking at a prompt
that had not answered, while the game had already done what the press asked.
A tool whose next step is not visible is a tool that looks stuck when it is
waiting, and looks idle when it is done.

## Decision

The program starts a session by handing the game's window one Enter key press.

The window is found by the name the game gives itself, so the key can never
land on another program. A window that was minimised is restored, the window is
given the foreground, and one Enter is sent as a key down followed by a key up,
in a single block.

There is no picture to capture and nothing for the owner to do first. The
`drive-button` command presses the Enter and says so; the pre-flight check no
longer asks for a picture, and it is no longer a reason a stint cannot start.

The key is sent only when the session has not started on its own: the wait is
given six seconds first, and a session that is already running is left alone.

The screen layer keeps the window lookup and the foreground call, and loses the
picture matching, the patch radius, the match and uniqueness limits and the
mouse click. Code that nothing calls is a claim that something calls it.

## Consequences

- The one thing a person had to do before a stint is gone. A run needs nobody at
  the keyboard and nothing captured first, which is what the goal's first half
  asks for.
- The input the program gives the operating system is a key rather than a
  click, and it goes to the game's own window. The program still does not move
  the mouse and does not click anything.
- The size of the structure handed to `SendInput` is a silent failure if it is
  wrong: the operating system checks it against its own, refuses the call, and
  the game simply does nothing. It is 40 bytes on this machine, a test asserts
  that, and a call the system did not take in full raises rather than looking
  like a press that was made.
- A press that the system drops is reported and the program keeps waiting,
  because the session may still start on its own.
- What can no longer be done: the program can no longer press a button on a menu
  that has no key bound to it. Nothing in the tool needs that today, and a menu
  that answers a key is the case that was measured.
- The screen is still what the program looks at when it needs to know whether
  the game is up, by its window, and that did not change.
