# ADR-0011 — The change of the setup goes into the car through the game's own setup API

- Status: accepted
- Date: 2026-10-27
- Decided by: reading the game's own Lua API, on the reference machine

## Context

The loop is: diagnose, prescribe one change, drive, verify the prediction,
remember the response. For the loop to run without a person, the change has
to reach the car between two laps, and the tool must know that it did.

The file the game keeps is not enough on its own. The game holds the setup in
memory and writes the setup it ran to `setups/<car>/generic/last.ini` when
the session ends, so a change written into that file while the game is
running can be written over again, and nothing says whether the car picked
it up.

The game's own Lua API has the setup in it. The patch's SDK names these
functions:

- `ac.getSetupSpinners()` — the adjustments the setup screen offers, each
  with its name, its range, its step and the value it has;
- `ac.getSetupSpinnerValue(name, fallback)` — the value one adjustment has;
- `ac.setSetupSpinnerValue(name, value)` — the value one adjustment is given,
  which answers false when there is no such adjustment or when it cannot be
  edited now;
- `ac.isSetupAvailableToEdit()` — whether the setup can be edited at all;
- `ac.saveCurrentSetup(file)`, `ac.loadSetup(file)`, `ac.setActiveSetupName()`,
  `ac.stringifyCurrentSetup()`.

The names of the spinners are the section names of the setup INI files, so
the vocabulary the rule book and the prescriptions are written in is the
vocabulary of the API: `ARB_FRONT` is the adjustment the rule book calls
`ARB_FRONT`.

Two things follow from the game's own description of the API. The spinner
takes whole numbers, so an adjustment whose stored value has a fraction in
it cannot be given through the spinner. And `setSetupSpinnerValue` answers
false when the setup cannot be edited now, which is the case in a session
that is not in the pits.

## Decision

The change is asked for in the running session, and the game makes it.

The program asks for the change in the same channel the controls travel: a
file beside the logs, carried by the telemetry bridge into the patch's
shared storage, where the in-game app reads it after every simulation
update. The app applies it through `ac.setSetupSpinnerValue`, reads the
value back with `ac.getSetupSpinnerValue`, and puts what it found into the
shared storage, which the bridge writes into a file the program reads.

The request carries a number, so the app can tell one request from the next,
and the answer carries the same number, so the program knows the answer is
the one it asked for.

The value asked for is the stored value: the click index for a click-index
adjustment and the physical value for a physical one, as the car's own
declaration says. The program validates it against that declaration before
asking, and the app reads back what the car has, so a value that did not
take is known rather than assumed.

The file the game keeps is still written, because it is the record of what
the car was running and the game reads the setup from it when a session
starts.

## Consequences

- The change reaches the car without a person, and the tool can say whether
  it took. A round whose setup did not change is a round that measures
  nothing, and the tool says so instead of counting it.
- The app's duty to change the setup is separate from its duty to drive, so
  a failure in one leaves the other working. The app's calls that reach into
  the physics of the car are gone, and the ones that are left are the game's
  own.
- A value with a fraction in it cannot be given through the spinner. The
  app says the value did not take, and the file is then the route that
  carries the change, with the session restarted.
- A session that is not in the pits may refuse the change altogether. The
  app says the setup cannot be edited now, and the tool says which route it
  will take instead.
- The bridge carries the request and the answer, so the build in the game
  has to be the one the tool was written against. The tool refuses to start
  a stint when it is not, and says how the owner installs the build.
