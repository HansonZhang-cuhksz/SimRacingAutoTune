# ADR-0001 — Build from scratch rather than reverse engineer the commercial product

- Status: accepted
- Date: 2026-10-25
- Decided by: Hanson, in response to a proposal to tear down Track Engineer v6 PRO

## Context

Track Engineer v6 PRO (ApexSimApps) occupies the target position commercially: it reads Assetto Corsa telemetry, reasons about car balance with an LLM, accepts plain-language feedback and returns concrete setup values with reasoning. It is a EUR 19.90 one-time purchase and already shipping.

Two routes to an open implementation were possible: capture and reuse what the commercial product does, or build the capability from first principles.

## Decision

Build from scratch. The teardown work is kept as *reference material only* — `docs/TEARDOWN_PLAN.md` and `tools/teardown/capture_proxy.py` remain in the repository for benchmarking and format comparison, but no captured prompt text, no code and no documentation from the commercial product enters the product.

## Rationale

Reverse engineering a shipped binary is a contract breach in the vendor's terms, and the interoperability exceptions that make it lawful in some jurisdictions protect reverse engineering aimed at interoperability, not at copying a competitor's implementation. The goal here is a competing product.

Beyond legality, the commercial product's intelligence is largely *not in its code*. It is in a system prompt and the domain knowledge sent to the LLM at runtime. Reading that prompt teaches us the shape of a good prompt but does not give us a knowledge base, a telemetry pipeline or a verification loop. Building those is the actual project.

Building from scratch also produces something the commercial product structurally cannot: a causal knowledge base the community can correct, a dialogue that holds state, an auditable car-versus-driver gate, and a per-car response atlas.

## Consequences

- The project carries the cost of building its own telemetry parsing and feature extraction. Accepted; the reference implementations for the file formats are open source and readable.
- No dependency on a third-party product's behaviour, availability or pricing.
- The competitive benchmark is used through observable behaviour only, never through its code.
- `docs/TEARDOWN_PLAN.md` is explicitly labelled reference material in `AGENTS.md`.

## Alternatives considered

- Decompile the .NET assembly: rejected, legal and ethical reasons above.
- Capture and reuse the prompt verbatim: rejected, the prompt is the vendor's expression and verbatim reuse is not defensible.
- Capture it to learn the structure, then write our own from public setup science: acceptable, and this is what the teardown plan supports if it is ever needed.
