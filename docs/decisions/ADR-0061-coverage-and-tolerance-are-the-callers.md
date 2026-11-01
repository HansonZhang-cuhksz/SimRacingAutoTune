# ADR-0061 — Coverage is the caller's decision, and the certificate picks its own tolerance

## Context

Verifying the production entry point end to end
(`scripts/check_production_optimize.py`) found two defects that no
component test could see. Both were introduced by reasonable local
reasoning that turned out to deadlock in combination.

`ADR-0059` spent leftover budget on coverage only when a bound provider was
supplied, arguing that extra stints buy nothing a run without bounds can
claim. That is true of the *claim* and false of the *evidence*: an envelope
is built from measurements, and a run that never explores leaves too few
and too clustered for the envelope generator's leave-one-out refutation to
accept. The first run could not be dense enough to validate an envelope,
and without an envelope no later run would explore either. The bootstrap
deadlocked — a tool whose certificate could never be earned from scratch.

Separately, `--epsilon` defaulted to 0.0. `certify` treats epsilon as the
tolerance the claim must meet, so 0.0 asks for a proof that nothing at all
is faster. Even with a validated envelope the run therefore reported
`best_measured`, and the driver was expected to guess a tolerance the tool
was better placed to compute.

## Decision

**Coverage is the caller's decision.** `optimize()` takes
`explore_unmeasured: bool | None`. `None` keeps the previous default —
coverage only when bounds are supplied — and `True` asks for it
regardless. The `optimize` command sets it whenever the driver asked for a
certificate (`--envelope` or an explicit `--sensitivity-file`), because
that is exactly the case where next run's evidence is the deliverable of
this one.

**The certificate reports the tightest claim its evidence supports.**
`StructuredOptimizer` accepts `epsilon_s: float | None`. When `None`, it
computes the gap between the incumbent's slowest plausible lap and the best
claim anything unmeasured still allows, and certifies at that epsilon. The
`optimize` command's `--epsilon` defaults to `None`, so a driver states a
tolerance only when they actually want one. The page's one-click passes
`None` as well.

## Consequences

- The chain runs from nothing to a certificate at the desk: run 1 measures
  40 setups and reports `best_measured`; its evidence validates an envelope
  at 1.689 s; run 2 through the production entry point reports
  `certified_epsilon_optimal`, with the written setup and the evidence
  document agreeing with the certificate.
- A run asked for a certificate now drives more stints than a run that is
  not. That is a real cost in game time, it is bounded by `--evaluations`,
  and it is the only way the evidence a certificate needs ever exists. The
  command says what it is doing.
- Asking for a tolerance still works and is still honoured exactly: a
  driver who wants "prove nothing is 0.05 s faster" passes `--epsilon 0.05`
  and a run that cannot meet it reports `best_measured`.
- The certificate's epsilon is now a measurement of the evidence rather
  than a guess, which also makes two runs comparable: their epsilons say
  what their evidence was worth.
