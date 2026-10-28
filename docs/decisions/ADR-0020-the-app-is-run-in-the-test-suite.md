# ADR-0020 — The app is run in the test suite, on the game's own Lua engine

- Status: accepted
- Date: 2026-10-28
- Decided by: the app's own behaviour, which could not be seen any other way

## Context

The patch's Lua app is the only part of the project that runs inside the
game. A mistake in it is a car that stands still, and a stint that is lost.
One version of it stopped the game, and the version that stopped it was never
committed, so the call that did it was never identified.

Until now the app was checked by reading it and by parsing it. Parsing says
that the file is valid Lua. It does not say that the app does what it is
meant to do, and one behaviour had been missed exactly that way: the app
switched the game's autopilot on once and remembered that it had, so when
the session started again between two rounds of the loop the car came back
under the driver's control and nothing switched it over again. The second
round would have stood still.

The patch embeds LuaJIT 2.1, and the app's own decisions are ordinary Lua:
when to hand the car over, when to leave it alone, what to do with a change
of the setup, and what to do when one of those fails.

## Decision

The app is run in the test suite, on the same engine the game embeds.

`lupa` carries LuaJIT 2.1, and the test loads the real file, unchanged,
with a stand-in for the game's own API: the shared storage, the car, the
switch of the autopilot, and the setup API. The stand-in answers the way the
patch's own description says it answers, and the test says which side is
stood in for. What is under test is the app's own decisions.

`luaparser` still parses the file, which is a cheaper check for the same
file and catches the mistake the runtime would report as a load failure.

Both are development dependencies and not part of the program. Their
licences are MIT, the licence the project itself uses, and they are declared
in the `dev` extra of `pyproject.toml`.

## Consequences

- The app's behaviour is checked before a stint rather than during one, and
  the check says what the app decides rather than what it says it decides.
- The stand-in is a stand-in: it cannot say whether the game hands the
  autopilot over on a car that does not run the patch's physics. That
  question is still the driving test's to answer.
- The engine is the game's own, so a mistake the game would refuse is a
  mistake the test refuses too.
- The test skips when the runtime is not installed, so a machine without it
  still runs the rest of the suite.
