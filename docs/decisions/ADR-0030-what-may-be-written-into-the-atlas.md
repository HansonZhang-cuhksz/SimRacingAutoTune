# ADR-0030 — What may be written into the car's atlas

- Status: accepted
- Date: 2026-10-29
- Decided by: three records of another car found in this machine's atlas

## Context

The atlas is the record of one car at one track, and everything the tool says
afterwards is read out of it: the lap-time scatter the refusals and the undo
use, the fastest run the driver is left with, the priors a prescription quotes,
and the prediction scores.

A telemetry log says nothing about whose car it was. So a log can be read
against any car's own files — its mass, its tyres, its setup, its damper bands —
and every number taken from it is then wrong without anything saying so.

It is not hypothetical. On this machine, three runs read the session of 28
October — a Cadillac CT5-V Blackwing at Miami — against the Z4 GT3's own files
and wrote what they measured into `var/atlas/bmw_z4_gt3__magione.json`. What
they recorded was the distance between two tracks:

    TOE_OUT_LF 5 -> 4    best lap 71.532 s -> 127.895 s

Three times over. Refusing to *measure* a log of another car did not stop it,
and neither did saying when a log could not be checked: both of those happen
before the record is written, and neither prevents it.

## Decision

The bridge writes the car's name and the track's name into the log's own
sidecar, and the tool reads them.

**A log that says nothing is measured and not recorded.** A measurement of a log
whose car cannot be established is reported to the person who asked and is not
written into the atlas: a record whose car cannot be established is a guess
underneath every number the tool reads out of it.

**A log that names another car is refused, not measured.** The name is compared
against every name the car answers to — the folder's and the screen name in the
car's own files — because the game may report either. The comparison is whole,
so the road car and the racing car, whose names begin the same way, are not
confused.

**Every command that takes a log and a car asks:** `grip`, `diagnose`,
`predict`, `chat`, `verify`, and the loop's check of one session against
another.

**The loop still records its own rounds.** A round the loop drove is this car by
how it was made: it restarted the session and drove the laps in it. The line is
drawn there deliberately, because the manual commands are where a person hands
over a log of any car.

## Consequences

- The three records were removed from the atlas, and the file before the repair
  is kept beside it. The four records of 26 and 27 October, made from sessions
  of this car, were untouched.
- A log written by a bridge older than 0.6.0 cannot be recorded, so the build in
  the game has to be current before a stint is worth driving. The pre-flight
  check says so and names the zip.
- A test reads the source of every command that takes a log and a car, so a
  command added later without the check is caught rather than forgotten.
- The atlas can be incomplete in a way it never was before: a measurement that
  was made and not kept. That is the right trade. An incomplete record says
  what it does not know; a contaminated one does not.
