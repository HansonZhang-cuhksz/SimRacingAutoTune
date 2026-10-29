# ADR-0048 — The prescription starts from the setup the car is running

- Status: accepted
- Date: 2026-10-30
- Decided by: a live conversation that prescribed from a number the car did not have
- Relates to: ADR-0011, ADR-0023

## Context

The conversation was run live against a real session, and it prescribed
`TOE_OUT_LF 5 -> 4`.

The car was not running with a front toe of five. The atlas said it had run
`TOE_OUT_LF 3 -> 2` two hours earlier, and the value the game itself held was
two. The file the tool read said five, and the tool believed it.

The file is `setups/<car>/generic/last.ini`, and the game writes it when the
session ends. A change made in the running session is not in it until then.
Every prescription made while a session was running was therefore made against
a setup the car had stopped running.

That is worse than a stale number, because the change is computed from it: a
prescription that says "from five to four" asks the car to move one step from
a value it does not hold, and the tool writes it down as the change it made.

The same fault is in the loop, not only in the conversation: `_fitted_setup`
reads that file, and the loop's own plans are made from it.

## Decision

**The game publishes the setup it is running, and that is what a prescription
is made from.**

The app in the game asks the game for its setup spinners -- the values the
game itself holds, in the game's own representation for each adjustment -- and
publishes them. The bridge relays them into `var/telemetry/setup-current.txt`,
and the program reads them.

**The file the game keeps is the fallback.** With no game running, there is no
published setup, and the file is the only record there is.

**An adjustment the saved file does not carry is not added.** The game may
offer an adjustment the file does not have, and writing it into the file would
add a section the car never had.

**A running session is recorded by what was published.** The game writes its
setup file when the session ends, so a session that is still running is not in
it. The published setup is the record of that session, and it is used to say
whether a change reached the car at all -- which is what the check of a
prescription needs and could not answer before.

## Consequences

- A prescription made while the car is running starts from what the car is
  running. Verified on this machine: the app published `PRESSURE_LF=19`,
  `TOE_OUT_LF=5`, `TOE_OUT_RF=5` and the file the tool had been reading said
  the same five, so the two agree once the app is publishing.
- The check of a prescription can now say whether the change was in the car
  for the session that followed it, instead of saying nothing because the
  record was not written yet.
- The values the app publishes are the game's own, in the game's own
  representation: a click index for an adjustment the game counts in clicks, a
  physical value for one it does not. That is the same representation the
  setup file stores them in, so they replace the file's values one for one.
- What it costs: the app has to be current. An app of the previous build does
  not publish the setup, and the file is used as before, so the behaviour
  degrades to what it was rather than breaking.
- The bridge's version and the app's version both moved: the app is 2.7 and
  the bridge is 0.12.0, and both are installed in the game.
