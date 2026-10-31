# ADR-0056 — The certificate's driver is the reference AI; the stock opponents cannot be

## Context

The goal asks for a proof of "no faster setup for the default AI driver".
ADR-0053 recorded that the phrase is ambiguous and left the identity open:
every certificate names its driver, and a result is not a claim about
Assetto Corsa's stock AI until the stock-AI path is measured and named.
That open item has sat in PLAN.md since. It is time to settle it, because
the two readings of "default AI driver" lead to very different work, and
only one of them is possible under the project's own rules.

The two readings:

1. **"By default, an AI drives"** — the deliverable is an automated
   optimization with nobody at the wheel, as opposed to a tool that advises
   a human driver. The identity of the AI is whatever the game provides for
   driving the player's car.
2. **"The game's stock AI opponents"** — the proof must hold for the AI
   that races against the player in ordinary sessions.

## What the game offers

The only AI that drives the *player's car* is the game's own autopilot,
engaged by `physics.setCarAutopilot(true)` from the in-game app
(`lua/ACAutoTune/ACAutoTune.lua`). That is the project reference driver:
it follows the racing line, laps without a person, and its steady laps
pass the same four-lap, two-standard-error evidence gate as any other
measurement. It is what the goal's first reading asks for.

The stock AI opponents drive *their own cars*. Three things stand between
them and a setup certificate, and each is a wall of a different kind:

- **Their setup is not ours to change.** An opponent runs the setup the
  game picks from the car's own files. Changing what an opponent runs
  means writing the game install or the session configuration, and R8
  permits neither: the tool reads the install and the Documents folder and
  does not modify them, and its one permitted write is a new setup file in
  the user's own setups folder, only when explicitly asked.
- **Their telemetry does not exist here.** The bridge reads the player's
  car channels. Opponent-car steady laps — the raw material of every
  measurement the certificate consumes — would need a second telemetry
  path that nobody has built or validated.
- **Even then, the protocol would measure a different thing.** An
  opponent's pace is its own policy on its own setup; proving something
  about it says little about the setup under test. The certificate's
  whole design (`ADR-0053`) ties every claim to one named driver on one
  setup vector.

## Decision

The certificate's driver is the project reference AI, the game's own
autopilot on the player's car, recorded in every result as
`project_reference_ai`. This is the adopted reading of "default AI
driver": by default, an AI drives, and it is the game's own.

A stock-opponent certificate is declined, and the reason is recorded here
so the question is not reopened by accident: it requires writes R8
forbids, telemetry that does not exist, and a protocol that would measure
a different question. If a future requirement truly needs the opponents'
setup response, it arrives as a change to R8 and a new telemetry path, and
this ADR is revisited by name.

## Consequences

- PLAN.md's P7 row no longer carries "stock Assetto Corsa AI identity" as
  an open item; it carries this ADR instead.
- The envelope and evidence identity checks (`ADR-0054`, `ADR-0055`) are
  unchanged: they were built to name the driver, and the name is now
  settled.
- The one open item left in the certificate path is empirical, not
  architectural: measured laps dense enough for the envelope generator to
  accept — a live run, which needs the game and the owner's consent.
