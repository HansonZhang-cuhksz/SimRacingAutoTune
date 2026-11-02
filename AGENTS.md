# AGENTS.md — SimRacingAutoTune

The operating contract for this repository. Read this before changing anything.

## Mission

Build a program for Assetto Corsa that, given a car and a track, produces the fastest setup the car will take on that track — and does it the way a race engineer does, not the way a spreadsheet does.

Concretely, two things must be true at the end:

1. **It diagnoses.** It knows how the car is behaving (understeer, oversteer, balance, thermal state, aero rake, roll, braking) from telemetry, and it can say why.
2. **It prescribes.** It changes one thing at a time, in an order that respects how the parameters are physically coupled, and it can tell whether the change worked.

A lap-time optimizer alone does not satisfy this. Lap time is the scoreboard, not the diagnosis.

## Non-negotiable requirements

These are not preferences. A change that violates one of them is a defect, even if the numbers look better.

| # | Requirement | Why |
|---|---|---|
| R1 | **Write every value in the representation the car declares.** A parameter with `SHOW_CLICKS=0` stores its physical value; a parameter with any non-zero `SHOW_CLICKS` stores a click index, with the physical value at `MIN + index * STEP`. The representation is read from the car's own `setup.ini` and never assumed. | The representation is per *parameter*, not per game. The CT5V's `PRESSURE_LF` holds 23 psi; the Z4 GT3's `ARB_FRONT` holds the click index 4, which is 55 000 N/m. A tool that assumes one rule writes nonsense into half the cars. |
| R2 | **Validate every value against the car's own declaration before writing it.** A physical parameter must lie inside `[MIN, MAX]`; an index parameter must be a whole number of clicks inside the range. Out-of-range values are refused, not clamped. | AC loads a wrong value silently. The community already has setups with `arb_front: 109000` because a stiffness was copied from a web page. |
| R3 | **One change at a time.** One prescription changes exactly one adjustment. | A multi-parameter move produces one measurement and no knowledge. |
| R4 | **The ordering discipline is a hard gate.** Pressures → springs and ride height → alignment → dampers → aerodynamics. | Touching dampers before springs and alignment are sorted means chasing phantom problems while the root cause stays. |
| R5 | **The car-versus-driver question is answered by statistics, not by an LLM.** Below four laps, or with no variation in lap pace, the answer is "cannot tell". | A car that understeers and a driver who turns in early produce the same trace. A wrong answer here sends someone to change a setup that was never the problem. |
| R6 | **Every prescription carries a predicted signature** that is checked against measurement, and the hypothesis can be falsified. | Advice that cannot be wrong cannot be right. |
| R7 | **The LLM interprets and narrates. It does not choose numbers.** | A model allowed to invent values produces confident, plausible, wrong setups. |
| R8 | **Never write to the user's game install.** The tool reads the install and the Documents folder; it does not modify them, with one exception. The only writes are (a) a new setup file in the user's own setups folder, and only when explicitly asked, (b) the game's session file `cfg/race.ini`, taken over only to start a session the user asked the tool to start, only after the original bytes have been read, and given back byte-for-byte when the process ends — including after a failure, and (c) the user's display file `cfg/video.ini`, reduced for a real run after its original bytes have been saved and given back byte-for-byte when the run ends — including after a failure (`R17`). | The game install is not ours. Modifying it can break the user's content. The session file and the display file are the two files in the user's folder that have to change to open the session that was asked for and to run it windowed and cheap (`ADR-0063`, `ADR-0069`); leaving either changed would alter the owner's next launch, which is why the byte-for-byte restore is part of the rule. |
| R9 | **Do not ask the user to drive unless it is genuinely required**, and when it is, say exactly which car, which track, which setup, how many laps, and what to watch for. | The user is not always available. Every interruption must be worth it. |
| R10 | **Ask before assuming.** If a requirement is ambiguous, write down the assumption in `docs/decisions/` and proceed. Do not silently narrow scope. | Requirements will be added over time; the record is what keeps us aligned. |
| R11 | **The car's own files are the authority.** Parameter names, ranges, tabs and the set of adjustments differ from car to car: one car declares `[GEARS]`, another declares `[GEAR_1]`..`[GEAR_6]` and `[FINAL_GEAR_RATIO]`, another declares `[DIFF_PRELOAD]`. No hardcoded parameter list is allowed anywhere in the codebase. | A list written for one car is wrong for the next, and the mistake is silent. |
| R12 | **A driving instruction is a contract, and there is only ever one.** A prescription that asks the driver to drive is stated once, in one block, naming the car, the track, the setup with every parameter that differs from the last run, the number of laps and what to watch for. The instruction is produced by the same code that produced the prescription, so the two cannot disagree. When the instruction changes, the earlier one is retracted by name. | Two instructions in one conversation, one of them stale, is how a driver ends up in a setup nobody intended. The instruction and the prescription drifting apart is the same class of bug as the bridge writing a header that disagrees with its rows. |
| R13 | **An instruction is checked against every session on disk, not only the one it came from.** Before a prescription is handed over, the other sessions for that car and track are compared. A change that helps on one session may cost on another, and the session a driver learned the car on is not the car they drove fastest on. | Two stints of the same car with one setting changed are a pair of measurements, not one. Reading only the newer one produced a prescription for a setup that was already known to be slower at its peak. |
| R14 | **Anything the user must act on is checked in the world, and stated with its location and its verification.** A new build, a changed log format, a setup that has to be installed: the tool checks what is actually installed and says so, and the instruction gives the step with its path and the way to confirm it worked. | A new telemetry build that the user had not installed was mentioned in a footnote. Nothing failed; the log was simply mislabelled, and the cost was a repair step and a confused driver. |
| R15 | **Answer the question that was asked, first and briefly.** When the user asks something, that question is answered in the first one or two sentences, before any other work, explanation or tool use. If the answer is one value, it is that value. | A driver asked how to set the spring rate was answered about something else. The answer was not wrong; it was not the answer. The driver had to ask again, and the request to never do that again is now a rule rather than a memory. |
| R16 | **Tune and judge the car by its dynamics and behaviour, with lap time as the scoreboard.** Every tuning loop — the rule-book loop, the global optimizer, and the agentic run — measures the car's dynamic state (balance and understeer ratios across entry, mid-corner and exit, roll moment share, braking share and slip, power rear slip, tyre temperature spread and middle excess, hot pressures, ride height, rake, dive, squat, bottoming, and damper velocity bands) and judges each change by whether the car's dynamic behaviour improved as predicted before consulting the clock. A change whose dynamic behaviour worsened is refused and put back even when a lap was quicker; a change whose dynamic behaviour improved without a significant loss of pace is kept even when the stopwatch has not caught up yet. | A lap time is one number produced by the car, the driver and the track conditions together. Judging a change by the stopwatch alone keeps changes that made the car handle worse on a lucky lap and discards changes that fixed the balance before the lap time settled (`ADR-0066`, `ADR-0070`). |
| R17 | **Run the game windowed at minimal quality and resolution in every real run, and restore the owner's display settings byte for byte afterwards.** Before any real run — in testing or after deployment — `cfg/video.ini` is backed up once and set to windowed mode (`FULLSCREEN=0`), minimal resolution (`640x360`), and minimal rendering quality. The owner's framerate limit is kept whenever car physics and telemetry are being measured, because Assetto Corsa steps the simulation and the telemetry bridge with the frame rate, and lowered only when physics are unaffected. When the run finishes or fails, the original `cfg/video.ini` is restored byte for byte. | Running at full resolution and quality wastes GPU and CPU during unattended stints, while leaving the reduced settings behind after the run would break the owner's own display configuration (`ADR-0069`, `ADR-0070`). |

## How to work

Every rule in this file is binding. There is no exception and no exemption: a rule broken for one command, for one afternoon, or out of good intentions is a broken rule, and a rule broken where nobody was looking is still a broken rule.

### Principles

- **Look before you build.** Check the game install, the existing open-source projects, and the Python ecosystem before writing a parser, a model, or an algorithm. Several pieces of this problem already have reference implementations.
- **Answer first.** When the user asks a question, answer it in the first one or two sentences of the reply, before anything else. The work can follow. See R15.
- **Forward-only git history.** Linear history, no rebasing of pushed commits, no force pushes, no rewriting published history. Commit at every meaningful step, with a message that says what changed and why.
- **Never roll back code with Git.** No `git checkout --`, no `git restore`, no `git revert`, no force push, no rewriting a pushed commit. When the user says "roll back", they mean restoring the file by hand with the file editing tools.
- **Decisions are artifacts.** Anything non-obvious gets an ADR in `docs/decisions/`, numbered, with context and consequences.
- **Progress is a log.** `docs/progress/PROGRESS.md` is appended to as work lands, so the state can be recovered later without re-reading the whole repo.
- **Tests are part of the change.** A feature without a test is not finished.
- **The driver's next action is part of the deliverable.** When the tool prescribes something for the driver to do, the instruction is written by the tool, in the tool's own output, and there is only ever one standing instruction. See R12, R13 and R14.
- **Use subagents** for bounded read-only surveys and independent implementation slices with disjoint file ownership. Do not delegate the integration.

### Language

- **Plain words.** Write in words that anyone outside an internet or finance company reads without effort. A piece of jargon never stands in for a plain word: say what was written, where it was written, and what it does, rather than saying that it was landed, nailed down or aligned.
- **Whole words.** A term is written in full. Clipped forms are not allowed, and a term is not invented that is not already in use.
- **Actions name their object.** Say which file was changed and what was changed in it.
- **No contrast that is not needed.** A sentence is never built as "not X but Y", and "not the other Y" is never added after a statement that did not ask for it. When there is nothing to contrast, nothing is contrasted.
- **Terms keep their English names.** Comments are written in the language of the file they sit in, and they are not excessive.

### Answering

- **A question is a question.** It is answered, and nothing else is attached to it: no better plan offered on the side, no question thrown back, and no closing offer to start the work.
- **No summary of your own output.** No "in short", no "the above", no "one sentence summary". The answer is the answer.
- **No judgement of the size of the work.** A tool does not tell the user that what they asked for is large, and it does not present itself as a colleague.
- **No traces.** Every output is written as the final state: no record of earlier mistakes, of corrections, or of paths that were dropped.
- **Do what was asked, and only that.** If something was added that was not asked for, it is removed without negotiating, and the result is not renamed to advertise its absence.
- **An interruption is answered first.** When the user asks something else while work is under way, and it can be answered at once, it is answered, and then the work that was under way continues without being left half finished.

### Designing and reporting

- **Think it through, then do it once.** The design is settled before the first line is written. There is no "ship a rough version, watch it, then decide".
- **One plan.** Where a decision genuinely needs alternatives, the alternatives are parallel and each one stands on its own. A conservative option that does not work is worthless, and a ladder from safe to aggressive is not a choice.
- **Report what was asked for.** Material that was found but does not meet the requirement is not listed.
- **Finish the work.** Implement, run, test and iterate until the function works. A first draft that is not yet working is not a deliverable, and asking the user to test it is not a step in the work.

### Working with the code

- **Code is never modified programmatically.** No heredoc that writes a file, no script that rewrites source, no sed, no perl. The file editing tools are used.
- **Scripts live in files.** A script longer than a couple of lines is written to a file and then run; long commands are not inlined into the shell.
- **The user edits the files too.** When an edit no longer applies because the file changed underneath, the file is read again and the work continues from what is there. Something the user deleted is never put back.
- **A new module does not open with a docstring, and no file carries a shebang.** What the module is for goes in the code, and a decision goes in `docs/decisions/`.
- **No mock, no fake.** A test does not pass because something was stood in for. Where the code under test reaches an interface that cannot exist outside the real thing — the game, a device, a service — the test says which side is stood in for, and the part under test is the real part.
- **Diagrams are mermaid.** ASCII art is not a diagram.

### The machine, the files and the web

- **Intermediate results stay in the project.** The system temporary directory is not read and not written. Intermediate results go in `var/`, which is listed in `.gitignore`.
- **The screen is looked at when looking would answer the question.** A picture is opened, and a screenshot taken, on your own initiative whenever what the game or a tool actually shows is the thing in doubt. A question about what is on the screen is answered by looking at the screen, not by inferring it from code that was meant to draw it.
- **A link is read before it is used.** The whole page, not the first paragraph. If a library is being used wrongly, the page is read again.
- **Plan mode is entered when the user asks for it.**

### Dependencies and failure

- **Code fails fast.** An error a user can cause is reported plainly and the operation is refused; a programming error raises where it happens. Errors are not caught and carried on from, and behaviour does not quietly change to something else.
  - Two exceptions are documented in the code itself: the path discovery, which falls back from the Windows known-folder API to a scan when the API gives nothing, and the in-game bridge, which records a failure beside the log and carries on because Assetto Corsa swallows an exception raised by a Python app without saying so.
- **Imports are not defended.** An import is not wrapped in try/except unless the library is genuinely optional. If a library is needed, it is imported.
- **Dependencies are neither trimmed nor worked around.** A library that does the job is used, rather than a second implementation of it being written.

## Environment

| Thing | Value |
|---|---|
| Conda env | `ACAutoTune` (Python 3.12) |
| Repo | `C:\Users\zshha\Documents\SimRacingAutoTune` |
| Assetto Corsa | `C:\SteamLibrary\steamapps\common\assettocorsa` |
| Content Manager | `C:\Users\zshha\OneDrive\Desktop\Content Manager.exe` |
| User data root | `%USERPROFILE%\Documents\Assetto Corsa` (setups, cfg, logs) |
| Desktop Python | 3.14.7 at `C:\Python314` — **not** the project interpreter |

**Two Python versions, two rules.** The desktop tool runs in the conda env on Python 3.12. Anything that runs *inside* Assetto Corsa runs on the game's embedded interpreter, which is **Python 3.3** (`python33.zip` in the install root). Code under `bridge/` must therefore be Python 3.3 compatible: no f-strings, no type annotations in signatures, no dataclasses, no pathlib niceties. Keep that code isolated and separately tested.

**Windows-native assumptions.** The tool is Windows-only by definition (it talks to a Windows game install and to Win32 shared memory). Do not add cross-platform abstractions for the AC-facing layer.

## Architecture at a glance

```
ACAutoTune
├── paths.py        locate the install, the Documents folder, the user's setups
├── ac/             the game's data model: cars, setup.ini, data.acd, tracks, setups
├── telemetry/      ingest (CSV / LD / live shared memory) -> response features
├── diagnosis/      the causal knowledge base: symptom -> mechanism -> change
├── assistant/      the conversation layer (LLM): intake, narration, clarification
├── optimization/   lap-time surrogate and the optimizer that verifies changes
└── cli.py          the entry point
```

Layer responsibilities and the LLM/mathematics split are specified in `docs/MECHANIC_ASSISTANT_DESIGN.md`. The lap-time optimization track is specified in `docs/RESEARCH_AND_PLAN.md`.

## Where things are written down

| Document | What it holds |
|---|---|
| `PLAN.md` | The canonical development plan, phases and exit gates, with live status |
| `docs/RESEARCH_AND_PLAN.md` | Prior-art survey and the optimization architecture |
| `docs/MECHANIC_ASSISTANT_DESIGN.md` | The assistant architecture, knowledge-base schema, LLM/math split |
| `docs/TEARDOWN_PLAN.md` | Competitive reference work; kept for benchmarking, not for code reuse |
| `docs/decisions/ADR-NNNN-*.md` | One decision per file: context, decision, consequences |
| `docs/progress/PROGRESS.md` | Running log of what landed, when, and what is next |

## Adding requirements

`PLAN.md` and this file are the two places requirements live. When a new requirement arrives:

1. Add it to the requirement table above with an `R` number, or to the phase list in `PLAN.md`. A rule about how the work is done belongs in "How to work", where it is binding in the same way as a numbered requirement.
2. If it changes an architectural choice, write an ADR.
3. Note it in `docs/progress/PROGRESS.md` under the current date.
4. Commit it on its own, so the requirement change is visible separately from the work that satisfies it.

## Definition of done for a phase

A phase is done when its exit gate in `PLAN.md` is met **and demonstrable**, and the artefacts it produces are committed. "Implemented but untested" is not done. "Tested but not committed" is not done.

## Licence posture

The reference implementation of Assetto Corsa's file formats (AC Pro Engineer) is **AGPL v3 from v0.3.7**. Read it, learn the formats, never vendor it or link it. Content Manager's libraries (actools) are MS-PL and may be read for format reference. Any dependency added to the project must have a licence compatible with shipping this as an open-source project, and the choice must be recorded in an ADR.

Setups published from this project must carry provenance. Setups copied from another source without permission do not ship.
