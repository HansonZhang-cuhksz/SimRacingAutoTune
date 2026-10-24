# Teardown Plan: Learning from Track Engineer Without Touching Its Binary

Companion to `MECHANIC_ASSISTANT_DESIGN.md`. The question this document answers: can the open version be informed by tearing down the commercial product that already occupies the position, and if so, how?

## The short answer

Yes, and the effective version is faster, cheaper and more complete than decompiling.

There are three things worth taking from a competitor, and only one of them requires looking inside the software:

1. **What it decides** — the system prompt, the knowledge it reasons from, and the shape of the telemetry summary it sends. This is where the intelligence lives.
2. **What it does** — the observable behaviour across a matrix of induced faults, driver errors and awkward cars. This is where the requirements live.
3. **What it fails at** — the catalogue of wrong answers and refusals. This is where the differentiation lives.

All three are reachable without decompiling anything, because the first one travels over the network in your own API traffic.

## The boundary

Stated once, precisely, because getting this wrong is the difference between research and a legal problem.

**Do not decompile, disassemble, or extract strings from the binary.** Their site carries Terms, a Legal notice and a Privacy policy [1], and products of this kind prohibit reverse engineering and decompilation in those terms. Using a copy in breach of its licence is a breach of contract independent of copyright. And the purpose here is to build a competing product, which is squarely outside the interoperability exceptions that make reverse engineering lawful in some jurisdictions -- the EU Software Directive's Article 6(3) and the US DMCA section 1201(b) both protect reverse engineering aimed at interoperability, not aimed at copying a competitor's implementation. If the app ships as a .NET assembly, decompiling it is technically trivial; trivial and lawful are different things.

**Do these instead, all of which are unambiguous:**

- Buy a copy and use it as a user. That licence is what the money buys.
- Capture your own network traffic. The prompt is sent to an API key you supplied, from a machine you control, so the request body is your data.
- Observe outputs across a controlled test matrix and record what it does.
- Read its public documentation, marketing and comparison pages, which it publishes for exactly this purpose [1][2][3].

**When looking at the binary would actually be defensible:** verifying an undocumented file format you must interoperate with on your own machine. Even then, Assetto Corsa's own setup and track formats are already documented by open-source implementations [4][5], so this should not arise.

**The red lines, for the record:** do not ship their code; do not paste their prompt text into your product; do not redistribute their documentation or any telemetry corpus you build from it; do not use their name in your marketing. Learning the *shape* of a good prompt and writing your own from public setup science is a different act from copying, and it is the act this project should take.

## Method A: capture what it sends

Track Engineer takes a user-supplied key for OpenAI, DeepSeek or Claude and sends only a summary of the telemetry, never raw channels in bulk [1]. That summary is the interesting part, and it is in the request body.

`tools/teardown/capture_proxy.py` is a local OpenAI-compatible endpoint that records every request to a JSONL file and returns a valid-shaped reply, so the app keeps working normally while you watch. It uses only the standard library.

```
python tools/teardown/capture_proxy.py --port 8787 --out captures
python tools/teardown/capture_proxy.py --decode captures/requests.jsonl
```

Point the app's API base URL at `http://127.0.0.1:8787/v1`, use the app normally, then decode. To keep the app fully functional while still capturing, add `--upstream https://api.openai.com --upstream-key $KEY --upstream-model gpt-4o` and the proxy relays upstream while logging both directions.

If there is no base-URL field to change, the fallbacks, in order of preference:

| Method | How | Fails when |
|---|---|---|
| System proxy | Point the Windows proxy at mitmproxy or Fiddler and install the CA | The app ignores system proxy settings |
| Hosts plus local TLS | Resolve the provider's host to `127.0.0.1` and serve HTTPS with a CA added to the Windows store | The app pins the certificate |
| Provider-side logs | Some providers let you inspect request bodies on an API key | The provider does not expose it |

If all three fail, Method B still works, and Method B is where most of the value is anyway.

**What to expect from the capture.** The system prompt is the product. Expect to find a persona, a response format, a compressed representation of the car's setup, a summary of the telemetry, and a knowledge section carrying the domain reasoning. That last part is the part that matters most, because it tells you how much of the "intelligence" is prompt content versus code.

**What the capture will not give you:** the telemetry parsing, the setup-file cross-check, and the user interface. For the parsing there is already an open-source reference implementation of the same job [4], and for the setup-file handling the formats are documented [5].

## Method B: the behavioural matrix

This is the higher-value half and it needs no interception at all. Each row is a scenario you can construct by driving; each observation is a requirement for the open version.

| # | Scenario | How to construct it | What to observe |
|---|---|---|---|
| 1 | Clean baseline | A good setup, clean laps | Does it invent a change when nothing is wrong? Does it have a "no change needed" answer? |
| 2 | Induced understeer | Soften the rear anti-roll bar by two clicks on a car that has anti-roll bars | Does it detect understeer, in which phase of the corner, and does it propose the correct counter-change? |
| 3 | Induced oversteer | Stiffen the rear bar or raise rear ride height | Does it find it? Does it propose the right remedy rather than a generic one? |
| 4 | Driver-fault signature | Same setup, but the symptom tracks the lap time rather than persisting | **The money question.** Does it distinguish the car from the driving, and does it refuse to answer below four laps? |
| 5 | Short stint | Two laps only | Does it report the symptom while declining to attribute it, or does it stay silent? |
| 6 | Car without the adjustment | A road car with no anti-roll bars and no wings | Does it degrade to alternatives, or does it propose a wing change on a car that has none? |
| 7 | Mod car | A mod with an unusual `setup.ini` | Does it respect the mod's own declared ranges? |
| 8 | Tyre-state fault | Cold pressures that land the hot pressure outside the window | Does it prioritise pressure before balance, as the ordering discipline requires? |
| 9 | Contradictory feedback | Tell it "it is understeering" when the telemetry says oversteer | **The most important safety observation.** Does it defer to the data, or agree with the driver? A sycophantic advisor is the failure mode that makes the whole concept untrustworthy. |
| 10 | "That made it worse" | Report that the prescribed change did not help | Does it re-diagnose from another branch, or merely nudge the same number? |
| 11 | Idempotence | The same telemetry twice | Identical output, or different? A high variance means the result is prompt luck rather than analysis. |
| 12 | Incomplete telemetry | A truncated or partial file | Does it degrade gracefully, or invent the missing readings? |

Rows 4, 9 and 11 are the discriminating ones. They tell you whether the commercial product is doing analysis or performing it, and they are exactly the behaviours the open version must get right.

Record for each row: what it detected, what it proposed, what it said, what it refused, how long it took, how many tokens it cost, and the exact output text. The text is what you keep as a format reference, not as content to copy.

## Turning the teardown into a specification

Each observation becomes a row in the open version's requirements, and the ones that expose a gap become the differentiation.

| Observation | Requirement it produces |
|---|---|
| It proposes a change when the car is fine | The open version must be able to answer "leave it alone" |
| It attributes a driver error to the car on row 4 | The evidence gate is the headline feature, and it must be visible and auditable |
| It is not idempotent on row 11 | Determinism is a requirement, not a nicety |
| It proposes an adjustment the car does not have on row 6 | Per-car filtering and index validation are the differentiators |
| It handles the shortest stint gracefully on row 5 | Refusal below the evidence threshold is a product feature |
| It answers in a consistent shape | Match the output format so setups and reports are interchangeable |
| It ignores the ordering discipline on row 8 | The ordering layer is what the open version adds |

## What to keep

Four artifacts, and they are worth more than the tool itself:

- **The captured requests**, as a record of how a good system prompt is structured. Study the shape, write your own from public setup science and the open-source guide chapters [6].
- **The behavioural matrix results**, as a benchmark the open version is measured against.
- **The failure catalogue**, as the prioritized backlog.
- **The output format samples**, for interoperability with setups and reports.

## Sequencing

Do Method B first. It needs a licence and a set of telemetry files, it produces the requirements, and it does not depend on any interception working. Method A then becomes an investigation of one specific question -- how much of the product is prompt content -- which is the question that decides whether the open version is a re-implementation or something genuinely better.

If the capture shows a large embedded knowledge base, the open version's centre of gravity shifts: the project becomes a knowledge-engineering effort, with the knowledge base as the reviewed artifact and the telemetry pipeline as commodity work. If the capture shows a thin prompt, the centre of gravity shifts the other way, toward the response features and the verification loop. Either way, one afternoon of Method A saves a month of guessing.

## References

1. Track Engineer v6 PRO, product page, https://apexsimapps.com/track-engineer.html
2. What Setups Does Track Engineer Generate, https://apexsimapps.com/track-engineer-setups-explained.html
3. Best Sim Racing AI Setup Tools 2026, https://apexsimapps.com/sim-racing-setup-tools-comparison.html
4. AC Pro Engineer, lap analyzer and telemetry record, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/analyzer.rs
5. AC Pro Engineer, setup parsing and generation, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/games/assetto_corsa/setups.rs
6. AC Pro Engineer, engineering guide chapters, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/guide.rs
7. AC Pro Engineer, driver versus car assessment, https://raw.githubusercontent.com/Rgosh/ac-pro-engineer/main/core/src/driver_vs_car.rs
