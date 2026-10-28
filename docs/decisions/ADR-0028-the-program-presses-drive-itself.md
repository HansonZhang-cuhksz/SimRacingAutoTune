# ADR-0028 — The program presses Drive itself

- Status: accepted
- Date: 2026-10-28
- Decided by: the owner's instruction, and the screen layer that was built for
  it
- Partly supersedes: ADR-0026

## Context

`ADR-0026` found that a session can only be started from the game's own menu,
and concluded that one press of Drive per run was the cost of that. The owner
then asked for the program to do it: *"If the program cannot start drive from
software pipes, simulate mouse behavior and click the button on the screen
directly."*

The button is in the game's own interface. Three ways of reaching it were
looked at before the screen was read.

**The game's own app interface.** The game's binary offers an app a
`setTitle`, an `addButton` and an `addOnClickedListener`, and the install ships
a Lua app and a Python app. But those are apps the program itself writes: the
main menu is not one of them, and the install's `apps` folder holds `Chat`,
`gMeter` and `actelemetry` and nothing that is the menu.

**The UI Automation API.** A WPF window answers the operating system with its
own element tree, and the launcher is a WPF program with a `BtnMainMenu`
button in its own resources. The API is on this machine -- the type library
generates and the classes are registered -- but the automation object did not
answer for any of the interfaces the type library knows, and the game's menu is
drawn by the game itself in three dimensions, which has no controls for the
API to find in the first place. So this route can serve a window that is a
window, and cannot serve a menu that is a picture.

**The screen.** The menu is a picture, and a picture can be looked for in a
picture. That is the route that was built.

## Decision

The program reads the screen, finds the Drive button in it, and clicks it.

The button is found by its own picture, not by a place on the screen that was
written down once. A patch of the screen around the button is captured, and
the program looks for that patch in the screen every time, at eleven sizes,
and clicks where it agrees most. The window the patch is looked for in is
found by the name the game gives itself, so the click can never land on another
program's window.

The patch is captured once, by a person, with the mouse over the button:
`acautotune drive-button --capture`. That is one press of Enter, once, and
every run after that is automatic.

The program presses the button only when the session has not started on its
own: the wait is given six seconds first, and a session that is already running
is left alone. A game that is not showing its menu is not a fault -- the
program says what it saw and keeps waiting.

## Consequences

- A run needs nobody at the keyboard. The goal's first half -- a few automatic
  drives with no human driver -- is no longer waiting for a press.
- The click is the only input the program gives the operating system, and it is
  given only where the program has recognised the game's own button. The
  program does not move the mouse looking for something and does not click a
  place it has not recognised.
- The matching was checked against this machine's real screen and not only
  against pictures made for the test, and that is how a defect was found: the
  picture's own squares were summed in single precision, the energy of a dark
  part of the screen came out negative, and the score there was a division by
  nothing -- a number of thousands, where a correlation is at most one. The
  sum is in double precision now, a place with no brightness of its own is
  marked as no match, and a test says the score is never more than one.
- The picture belongs to the machine and to the version of the interface, so
  it is kept in the project's own `var/` folder rather than in the code. A
  change of the interface means capturing it again, and the program says so
  when it cannot find the button.
- The capture is the one thing a person still does, and it is done once.
