# ADR-0012 — The Lua app is parsed in the test suite

- Status: accepted
- Date: 2026-10-27
- Decided by: the machine's own tool chain

## Context

The patch's Lua app is the only part of the project that runs inside the
game. A mistake in it is a car that stands still, and the stint is lost.

The app was tested by running it in the game, and the game is the only place
where it can be run. One version of it stopped the game, and the version
that stopped it was never committed, so the call that did it was never
identified.

The project has no Lua interpreter and the game is not available for a
check: the tool must not start the game on its own to see whether a file
parses.

## Decision

The app is parsed in the test suite, with `luaparser`, a pure-Python parser
of Lua 5.3.

The dependency is a development dependency and not part of the program. Its
licence is MIT, which is the licence the project itself uses, and it is
declared in the `dev` extra of `pyproject.toml`. The test skips when the
parser is not installed, so a machine without it still runs the rest of the
suite.

The parser says that the app is valid Lua. It does not say that the app does
what it is meant to do: the calls it makes are the game's own, and those are
checked by driving.

## Consequences

- A mistake in the app's syntax is caught before a stint, and not after one.
- The app is still only proven by driving. The parser keeps the file honest;
  it does not keep the behaviour honest.
- The project's dependencies gain one entry, with its licence recorded here
  as the rules ask.
