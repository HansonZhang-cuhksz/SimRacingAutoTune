# ADR-0026 — A session is started from the game's own menu, and one press starts a whole run

- Status: accepted
- Date: 2026-10-28
- Decided by: reading the game and the server binaries, and the program's own
  code
- Partly superseded by: ADR-0028, which has the program press the button
  itself

## Context

The owner asked the program to start driving by itself: the game stops at its
main menu, there is a Drive button, and a program with eyes could press it. The
goal says the program must find a setup "with a few automatic drives" that does
"not rely [on a] human driver".

So the question is whether the program can bring a session up on its own, rather
than waiting for a person to press Drive once.

Three routes were looked at. The game process itself. The dedicated server that
ships with the game. And Content Manager, which is what starts sessions on this
machine.

## What the evidence says

**The game exposes no way to start a session from outside.** `acs.exe` was
searched for the strings it would need to offer one. It has `python33.dll` and
`apps/python/system`, so it loads Python apps; it has nothing that starts a
session. The patch's shared memory carries the car's state and the simulation
controls -- `pause`, `restart_session`, `time_scale` -- and no session start.

**The dedicated server cannot carry this project.** `server/acServer.exe` has
no `python33`, no `apps/python`, no `apps/lua`, no `manifest` and no reference to
the patch, where `acs.exe` has the first two. It is a build without the Python
interpreter and without the Lua apps, so it cannot run the bridge that writes
the telemetry and cannot run the app that hands the car to the autopilot. Its
content tree does hold the Z4 GT3 and Magione, and `server/cfg/server_cfg.ini`
is already configured for them, so the route looked open until the binaries were
read. It is closed.

**Content Manager starts sessions, but only by being driven.** It writes the
session file and launches the game into it, which is what happened on 27 and 28
October: `cfg/race.ini` was written at 20:30:15 and the session began at 20:30:24.
It registers an `acmanager://` handler, but the links it understands open a page
of its own interface -- `/Pages/Drive/QuickDrive_Hotlap.xaml` and its
neighbours -- and starting the race from there is a click inside a WPF window.

**Driving the game's own menu would have to be built from nothing.** There is
no mouse, keyboard or window code anywhere in the project, and the button's
place on the screen is a property of the window's size and the interface's
layout, both of which the program would have to measure before it could click
anything that was the right thing.

## Decision

The program does not start the session, and it says so plainly: it waits, and
the one thing it asks for is named -- press Drive in the game at the main menu,
for this car, at this track.

One press is enough for a whole run. Each round after the first restarts the
session through the patch's own `restart_session`, so the laps counted are the
laps that round drove, and the search runs from the first round to the last
without a person in front of it. The one press starts the car; it does not
drive it.

The car's own autopilot drives the laps (`ADR-0010`), so the driving itself
never needs a person either.

## Consequences

- The program needs one human action per run and no more. That is the cost of
  Assetto Corsa having no session-start interface, not a choice the tool made.
- The dedicated server is closed as a route and will not be looked at again.
  Its content tree and its configuration file stay as they are.
- Pressing the button by hand is a thing a person does, and the program says
  exactly which button and which session, so that no guessing is needed.
- If the owner wants the press gone as well, the route that remains is driving
  the game's own window, which is a piece of work with a real cost and a real
  fragility. It is not begun here because the game offers no way to ask it
  nicely, and a program that moves the mouse on a window it does not own is
  intrusive in a way that a program that reads a shared file is not.

`ADR-0028` takes that route up. The press is gone: the program reads the
screen, finds the button and clicks it.
