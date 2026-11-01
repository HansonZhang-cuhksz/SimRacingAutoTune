# ADR-0063 — The tool starts the session it was asked for, and gives the file back

## Context

Every live attempt so far ended at the same place: the tool could start the
game but not choose the session. Assetto Corsa opens whatever
`cfg/race.ini` describes, and on this machine that file held
`[REMOTE] ACTIVE=1` with `SERVER_IP=101.34.216.148` and server name
`Cadillac-JS`. Pressing Drive therefore joined multiplayer, which failed
with `Failed to connect: handshake failed`, and the run stopped with the
car never turning a wheel.

`R8` said the tool reads the Documents folder and does not modify it, so
starting a session was left to the owner: one press, documented as the
remaining human step. The owner asked the obvious question — Content
Manager is a third-party program too, and it starts any session with any
car and track. It does that by writing `cfg/race.ini` and launching
`acs.exe`. Nothing about it is privileged.

## Decision

**`R8` gains one exception, and only one.** The tool may write the game's
session file, `cfg/race.ini` under the user's Assetto Corsa folder, and
only:

- to start a session the user asked the tool to start (`--launch` on a
  command that names a car and a track);
- after reading the original bytes;
- changing only the keys that identify the session — car, track, layout,
  mode, duration, the lap invalidation allowance, and the remote flag;
- giving the original bytes back byte-for-byte when the process ends,
  including after a failure or an exception.

`reference/session_config.py` implements it. `render` takes the file the
game wrote and replaces the session's identity, keeping the game's own keys
— `AI_LEVEL`, `RACE_LAPS`, the car's setup slot and the rest — because a
minimal edit to a file the game already accepts is safer than a file
written from nothing. `SessionOverride` reads bytes, writes the new
session, and restores the saved bytes in `__exit__`; the `optimize`
command holds it until the process ends, because the game reads the file
when the session opens rather than at launch, and `atexit` carries the undo
so a run that raises still gives the owner's file back.

`[REMOTE] ACTIVE` is set to `0` on every session this writes. That single
key is the difference between a local session and a server join, and it is
the failure that cost the first live attempt.

A file that cannot be read, or that has no `[RACE]` section, is refused
rather than overwritten: the tool does not know what it would be replacing.

## Consequences

- `optimize --launch` and the page's one-click can now open the car and
  track they were asked for, on a machine whose last session was something
  else entirely.
- The owner's next launch after a run is the session they had before it,
  byte for byte. This is tested, including the path where the run raises.
- The rule for writes is now two things rather than one, and both are
  narrow: a new setup file when asked, and the session file taken over and
  returned. Anything else in the install or the Documents folder is still
  read-only.
- The keys this module knows how to write are the ones the game's own file
  on this machine demonstrates. A game version that renames them would
  produce a session that opens something else, which is why the run reports
  which car and track it put in the file rather than assuming it worked.
