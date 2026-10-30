# ADR-0052 — The GUI is a local web app with a background worker

- Status: accepted
- Date: 2026-10-30
- Decided by: a request for a GUI with a chat sidebar and one-click optimization
- Relates to: ADR-0017, ADR-0049

## Context

The program was a command line. The request was a GUI: pick a car and a track
from a dropdown, create and manage setup profiles, find the optimal setup with
one click, and talk to the mechanic agent in a sidebar while a setup profile is
selected.

Two things in that list cannot be done by a command line and are hard for a
traditional desktop window. A stint takes minutes and the lap counter has to
update while it runs, and a conversation with a model takes as long as the
model takes. A window that freezes for the length of a stint, or for the
length of a model's answer, is not a tool.

The environment had no web framework. It had the standard library's HTTP
server, `httpx` and `Jinja2`. It had no desktop toolkit but tkinter, whose
event loop fights a stint of any length.

## Decision

**The GUI is a local web app.** A server in the project listens on a port on
this machine and serves one page. The browser is the window, and the page is
built with the tools the browser already has.

**The server is the standard library's.** No framework was added, because the
dependency policy is that a library is not added for its own sake, and the
routing the page needs is a handful of paths. The one thing the standard
library's server cannot do is serve two requests at once, and that is what the
worker is for.

**Long work runs on a worker thread.** A stint, and a model's answer, run on a
background thread and report back through a small state the page reads. The
request that starts a stint returns at once, and the page watches the state
while the car drives. This is the same reaching and deciding split the loop
uses: the game is reached on the worker, and the page decides nothing.

**The chat is the program's own conversation.** The sidebar sends what the
driver said to the same intake and the same answer the command line uses, so
the mechanic agent in the page and the mechanic agent on the command line
cannot disagree about what the car needs. The word `drive` does what it does
on the command line: the car drives and is measured again.

**One port, this machine.** The server binds a loopback address and a fixed
port, and nothing it serves is reachable from anywhere else.

## Consequences

- The page works while a stint runs, because the stint is not in the request
  that asked for it.
- No dependency was added; the server runs on the standard library.
- What it costs: the server is a thread per long task rather than a framework
  that manages concurrency, so the page and the worker share one process and
  the state between them is guarded by a lock.
- The page is the product surface now, and the command line is the same
  program reached a different way.
