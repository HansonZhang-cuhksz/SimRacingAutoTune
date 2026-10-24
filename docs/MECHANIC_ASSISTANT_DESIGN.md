# The Mechanic's Assistant: Design and Path

Companion to `RESEARCH_AND_PLAN.md`, which covers the lap-time optimization track. This document covers the other half of the product: a program that understands how the car is behaving, talks to the driver the way a race engineer does, and prescribes setup changes the way a mechanic does.

## What the product actually is

The framing has to change in three ways, and each change is what turns a math program into something that feels like a mechanic.

The objective stops being "minimize lap time" and becomes "diagnose, prescribe one change, predict what the driver should feel". A mechanic never hands over a finished setup; they hand over a change and a reason, and they want to know whether the change worked. The deliverable is therefore a *diagnosis*, a *single next adjustment*, and a *falsifiable prediction* -- not a vector of forty numbers.

The search stops being global and becomes local. The space of adjustments is not forty dimensions that need exploring; it is a small set of moves that the physics actually couples to the symptom being described, applied in the order a mechanic would apply them. This is why the mechanic's method scales where blind search does not: the causal prior prunes the space before any measurement happens.

The measurement stops being lap time and becomes vehicle state. "Understeer" is not a lap-time fact; it is a relationship between front and rear axle slip at matched lateral load, which happens on some corners and not others, and which may be the driver's habit rather than the car. Until the program can read that, it is guessing, and an LLM makes guessing look extremely convincing.

## Market reality

A commercial product already occupies most of this position. Track Engineer v6 PRO (ApexSimApps) imports Assetto Corsa `.CSV` and `.LD` telemetry, parses 150+ channels locally, cross-checks the channels against the setup currently loaded, sends only a summary to a user-supplied OpenAI, DeepSeek or Claude key, and returns concrete values grouped like the in-game setup screen, each with a reasoning block and an expected lap-time delta. It accepts plain-language or voice feedback such as "still understeers mid-corner at the hairpin, turn-in is fine" and regenerates only the affected parameters, and it reports in under five seconds for EUR 19.90 once [1][2][3].

That is a serious validation of the product shape and of the willingness to pay. It also removes the naive framing of this project. The open-source gap is not "nobody has built an AC setup advisor". The gap is narrower and more interesting.

## The open gap

Five differences separate an open implementation from a commercial one, and each is a real engineering commitment rather than a feature checkbox.

Auditability. The reasoning chain is the product, and a black box cannot be corrected by the community. An open implementation makes the causal knowledge base a readable, versioned, pull-requestable artifact: every rule is a typed record with a symptom, a mechanism, candidate changes, expected effects, counter-effects and prerequisites. A mechanic who disagrees with a rule can edit it. In a closed product that feedback does not exist, which is exactly where the long-term quality comes from.

Dialogue rather than submission. The commercial tool takes feedback as input to a regeneration step. A mechanic conversation is different: it holds state across the session, asks clarifying questions when the complaint is ambiguous ("which corner, entry or mid-corner, does it persist over the stint?"), refuses to act on an under-specified complaint, and remembers what it already tried on this car. The difference in felt quality is large, and it is mostly about state and interrogation rather than model capability.

Evidence discipline on the car-versus-driver question. The reference implementation already contains the rule that matters: one lap cannot separate a car that understeers from a driver who turns in too early, because both produce the same trace. Attribution needs at least four laps, the symptom must persist across them, and the lap times must have varied -- otherwise there is no variation for the symptom to follow. A symptom that is consistent while pace varies is the car; a symptom that comes and goes with the lap is the driving; five identical laps with an identical symptom separate neither [4]. A public implementation that shows this reasoning, and refuses to answer below the evidence threshold, is trustworthy in a way a confident free-form chatbot is not.

Closed-loop verification. The commercial loop is human-in-the-loop: you drive, you report back, it regenerates. An open implementation can close the measurement side of the loop itself -- propose a change, apply it, drive the reference corners, measure whether the predicted signature appeared, and either confirm the hypothesis or falsify it and re-diagnose. That converts advice into a tested hypothesis, and it produces data nobody else has.

Per-car response memory. Every invocation of a stateless tool re-derives the car's behaviour from the telemetry in front of it. A project that accumulates a response atlas per car and track -- for this car, one click of front anti-roll bar moved mid-corner understeer by this much, and the change that finally fixed it was this -- is qualitatively more useful after ten sessions than it is on the first, and the atlas is the asset that cannot be copied.

## Architecture

Six layers. The split that matters is between the layer that interprets language and the layers that decide numbers.

| Layer | Responsibility | Decides numbers? |
|---|---|---|
| L0 Sensing | Session records and personal bests from files first; the physics channels from our own in-game app, because Assetto Corsa ships no telemetry logger | No |
| L1 Response features | Compute the car's dynamic state from the trace and lap aggregates | No |
| L2 Causal knowledge base | Typed rules: symptom, mechanism, candidates, expected signature, counter-effect, prerequisites | No |
| L3 Conversation | LLM intake, diagnosis narrative, ordered plan, clarification | Only in the sense of choosing which rule applies |
| L4 Application and verification | Write the setup in each parameter's own declared representation, validate it, measure the predicted signature, falsify or confirm | Yes |
| L5 Response atlas | Per car and track, the history of what worked, what did not, and by how much | Yes |

The critical property is that the LLM sits in L3 only. It is the interpreter and the narrator. It turns "the car is nervous on turn-in but the back feels planted" into a structured complaint, it retrieves the rules that match that complaint, it explains the mechanism in the mechanic's idiom, and it proposes the ordering. It does not choose the number of clicks, it does not decide whether the car or the driver is at fault, and it does not rank setups by lap time. Those go to L4 and to the optimizer from the other document.

This split is what keeps the thing trustworthy. An LLM allowed to invent numbers will produce a confident, plausible, wrong setup. An LLM that can only choose among rules that a deterministic layer has already filtered to what this car actually has, and that must then be confirmed by measurement, can only produce advice that is either right or visibly wrong -- and visibly wrong is recoverable.

## The car response model

Every feature below is computable from channels the game already publishes, which is what makes L1 tractable. The reference implementation's per-lap record already carries most of them [5].

| Response feature | Source channel | What it reveals |
|---|---|---|
| Axle balance, understeer gradient | Front and rear wheel slip, wheel load, lateral acceleration | Whether the front or the rear is the limiting axle, and by how much |
| Understeer / oversteer episodes | Counted per lap as episodes, not per sample | Whether a balance problem exists at all, and how often |
| Corner-phase attribution | Episode positions against `data/sections.ini` corner bounds | Entry, mid-corner or exit -- which separates mechanical balance from aero and alignment |
| Aero rake and rake loss | Front and rear ride height, vertical acceleration, wing angles | Downforce balance and whether the rear is losing diffuser height at speed |
| Roll distribution | Left and right ride height difference in corners | How much of the roll couple the anti-roll bars are carrying |
| Tyre thermal state | Inner, middle and outer temperatures, core temperature, pressure, wear | Camber and pressure correctness; overheating of a specific corner |
| Damper behaviour | Suspension velocity histograms split into slow bump, fast bump, slow rebound, fast rebound | Whether the dampers are matching what the kerbs and transitions ask of them |
| Braking behaviour | Brake bias, lockup count, brake temperatures, peak longitudinal g | Whether the bias is wrong for the tyres, or the car is locking under too much pressure |
| Bottoming out | Ride height excursions, suspension travel | Whether the springs travel to their limit before the corner does |
| Driver metrics | Steering and throttle smoothness, trail braking, coasting, pedal overlap, grip usage | Whether the driving itself is the problem |
| Track context | Track grip, air and road temperature, corner names | Whether the conditions explain the behaviour |

Two details are worth carrying into the implementation because they are easy to get wrong. Understeer, oversteer and lockup must be counted as *episodes* rather than per-sample hits: a single slide held for half a lap is one incident, and per-sample counting reports the same condition twice and turns one fault into hundreds [5]. And the ground grip published by the game, the tyre temperatures and the ride heights are the three channels most likely to be wrong on mod cars -- the reference implementation explicitly avoids the shared-memory suspension travel field because several mods report it broken, and prefers the Python API value for the same reason [6].

## The causal knowledge base

A rule is a record, not a paragraph. The reference implementation's engineering guide already has the right shape: sixteen chapters whose lines are typed as symptom, fix, warning, mechanism, calculation or key insight, and two of those chapters are literally troubleshooting matrices mapping a complaint to an ordered list of changes [7].

The record format for one rule:

```
symptom            understeer, mid-corner, low-speed corners
preconditions      pressures in window; rear anti-roll bar not at limit
mechanism          front axle saturates at low speed; roll couple
                   distribution too stiff at the front relative to the rear
candidates         [soften front anti-roll bar, 1 click]
                   [soften front springs, 10-15%]
                   [increase front camber, 0.2 deg more negative]
expected_signature front axle slip angle at the reference corner falls;
                   understeer episodes per lap fall; car rotates earlier
counter_effects    softer front bar costs turn-in sharpness on entry;
                   softer front springs raise the centre of gravity on kerbs
falsifier          if understeer episodes do not fall after the bar change,
                   roll stiffness was not the limiter -- go to pressures
                   and alignment first
```

Two structural properties make this more than a lookup table.

The knowledge is layered, and the layers compose. The symptom rules say what usually fixes a complaint; a separate ordering layer says what must be fixed first. The ordering is not cosmetic: the standard discipline is pressures, then springs and ride height, then alignment, then dampers, then aerodynamics, and the explicit warning is that touching dampers before springs and alignment are sorted means chasing phantom problems through the dampers while the root cause stays [8]. So the ordering layer can override a symptom rule: if the hot pressures are off target, the assistant says so first and explains that everything else builds on that, regardless of which symptom rule matched.

The rules are filtered per car. The car's own `setup.ini` declares which adjustments it has and their legal ranges, and its `tyres.ini` declares the pressures the tyre was built around [9]. A rule that proposes an anti-roll bar change is dropped for a car with no anti-roll bars, and a rule that proposes a camber change is re-routed to the alternative when the camber is already at its limit. This is the behaviour that makes the assistant read as someone who knows the car rather than someone reciting a manual.

## The conversation

The conversation is the product surface, and it has a defined turn structure rather than a free chat loop.

Intake normalizes the driver's language into a structured complaint: symptom class, the phase of the corner, the speed regime, whether it appears on one corner or many, and whether it gets worse over the stint. Unstructured complaint text is mapped onto the symptom vocabulary, and the assistant asks for the one missing field that changes the diagnosis rather than asking for everything.

Diagnosis retrieves the matching rules, applies the ordering layer, and checks the car's capabilities and current state. The output is a mechanism in one or two sentences, the chosen change, the counter-effect the driver should expect to dislike, and the reference corners to judge it on.

Application writes the change as a single adjustment, in the representation that parameter declares, validated against the car's declared range, into the setup file, with a name that records the intent.

Verification compares the predicted signature against what the car actually did. If the understeer episodes did not fall, the hypothesis is falsified and the assistant says so and re-diagnoses from the other branch. If they fell but a new symptom appeared, it proposes the counter-effect fix.

The split between LLM and mathematics inside the turn is fixed:

| Step | Handled by | Why |
|---|---|---|
| Parse felt language into a complaint | LLM | Free-form to structured |
| Choose which rules apply | LLM over a retrieved set | Needs judgement over the catalogue |
| Explain the mechanism | LLM | Narrative quality |
| Order the changes | Deterministic ordering layer | Discipline must not vary per session |
| Choose the magnitude | Playbook prior plus the car's ranges plus the atlas | Never a free number |
| Decide car or driver | Statistical gate: 4+ laps, symptom consistency, pace variation | A guess here sends the driver down a two-hour setup rabbit hole |
| Write the setup file | Deterministic | Index validation, no hallucinated fields |
| Confirm or falsify | Measurement against the predicted signature | The only thing that makes advice trustworthy |

## The verification loop

Three rules make the loop a mechanic's loop rather than a random walk, and all three are enforceable by the program.

One change at a time. A change that moves five parameters produces one measurement and no knowledge. The assistant proposes exactly one adjustment per iteration, and the atlas records the response to that single change.

Reference corners, not lap time. For a given complaint the assistant selects two or three corners that exercise that behaviour, and the judgement is made at those corners rather than on the lap as a whole.

Enough laps to attribute anything. Below four laps the symptom is reported but the car-versus-driver question is left open, and the assistant says so explicitly instead of guessing. This is a refusal, and it is a feature.

## The response atlas

The atlas is the project's compounding asset. For each car and track it stores, for every attempt: the complaint, the change made, the measured response in the response features, whether the predicted signature appeared, and the final lap-time effect. From that, two products fall out. A per-car prior that lets the assistant say "on this car, one click of front bar moved mid-corner understeer by about a third" instead of giving a generic magnitude. And a shared, publishable knowledge base of which adjustments actually work for which symptoms on which cars, with evidence attached, which is the thing the community can improve and the commercial tool cannot accept.

## Path

| Phase | Deliverable | Exit gate | Effort |
|---|---|---|---|
| 0 | Telemetry import and the response-feature extractor | From one session record and one in-game log, reproduce the understeer/oversteer/lockup episode counts, thermal state, ride-height series and damper histograms | 2 weeks |
| 1 | Causal knowledge base with the ordering layer and per-car filtering | 25 canonical complaints each return a valid, applicable, correctly ordered plan for a car that has those adjustments | 2 weeks |
| 2 | The conversation: intake, clarification, diagnosis, one prescribed change | On a scripted complaint set, the first prescribed change matches an experienced mechanic's answer, and the assistant refuses to attribute below four laps | 3 weeks |
| 3 | Application and the verification loop | A prescribed change written to the setup file, and after the reference corners are driven, the predicted signature is confirmed or the hypothesis is falsified and re-diagnosed | 3 weeks |
| 4 | Response atlas and per-car priors | The second prescription for a car is measurably better than the first, and the atlas reproduces known results on a second car | 2 weeks |
| 5 | The time layer as tie-breaker, and race setups | Between two mechanically valid alternatives the time layer chooses, and it never proposes a change the car cannot make | 3 weeks |
| 6 | Live telemetry capture, ACC support, a shared atlas | -- | Later |

Phase 0 has a deliberate scope reduction worth stating: **start from the session records the game already writes.** Assetto Corsa saves a JSON record per session under `Progress/Sessions/`, carrying per-lap times, sector splits, cut counts, tyre compound, ambient and road temperature, the weather preset and the race configuration, and `personalbest.ini` carries personal bests per car and track. Both are readable today, with no driving and no game running. The physics channels the diagnosis needs -- per-wheel slip angles, loads, tyre temperatures, ride height, live aero downforce -- are not in those files, and the game ships no telemetry logger and no shared-memory reader, so those come from an in-game app we write against the game's own Python API, which exposes 73 state channels including everything the response features need. Live capture is therefore not a prerequisite for the first phase, and the unattended-session question that the other document flags as unresolved does not block it.

## Risks

The central risk is that the LLM's confidence outruns its grounding. The mitigations are structural rather than prompt-level: the LLM selects among retrieved rules rather than inventing them, the deterministic layer rejects any adjustment the car does not have or any value outside its legal index range, every prescription carries a predicted signature, and the signature is checked against measurement before the advice is treated as established. An assistant that can say "I do not have enough laps to tell whether that is the car or you" is worth more than one that always has an answer.

The second risk is the ordering layer being treated as advisory. If a session skips pressures because the driver asked about understeer, the project has silently become a random tuner. The ordering is therefore a hard gate, not a suggestion.

The third is the knowledge base rotting into folklore. Every rule needs its evidence attached -- which car, which symptom, which measured response -- or it should be marked as unverified. The atlas is what keeps that honest.

The fourth is the competition. Track Engineer is good, fast, cheap and already shipping [1][2][3]. An open project should not try to beat it on raw convenience. It should win on the things the commercial product structurally cannot offer: a readable and correctable causal model, a real dialogue, an auditable evidence gate, and a per-car memory that improves.

## References

1. Track Engineer v6 PRO, product page, https://apexsimapps.com/track-engineer.html
2. What Setups Does Track Engineer Generate, https://apexsimapps.com/track-engineer-setups-explained.html
3. Best Sim Racing AI Setup Tools 2026, https://apexsimapps.com/sim-racing-setup-tools-comparison.html
4. AC Pro Engineer, driver versus car assessment, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/driver_vs_car.rs
5. AC Pro Engineer, lap analyzer and telemetry record, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/analyzer.rs
6. AC Pro Engineer, confidence model, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/confidence.rs
7. AC Pro Engineer, engineering guide chapters, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/guide.rs
8. Assetto Corsa Setup Guide for Beginners, ApexSimApps, https://apexsimapps.com/assetto-corsa-setup-guide.html
9. AC Pro Engineer, car data reader, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/car_data.rs
10. Suspension Tuning Guide for High Performance Vehicles, Ridetech, https://ridetech.com/tech/suspension-tuning-guide-high-performance-vehicles/
11. AC Pro Engineer, engineer and advice layer, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/engineer.rs
12. AI Setup Engineer, https://github.com/andreasntr/open-ai-setup-engineer
13. acr-setup-engineer, Assetto Corsa Rally setup skill, https://github.com/fredmayor88/acr-setup-engineer
14. Track Engineer setup guide and symptom ordering, https://apexsimapps.com/track-engineer-setups-explained.html
15. Assetto Corsa setup and tuning guide, https://eathealthy365.com/how-to-tune-any-assetto-corsa-car-for-performance
