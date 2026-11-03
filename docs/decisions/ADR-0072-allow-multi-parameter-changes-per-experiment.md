# ADR-0072 — Allow multi-parameter changes per experiment

## Context

During automated optimization runs and live stint evaluations, `SessionEvaluator` and the CLI optimizer previously enforced that every stint must differ by exactly one parameter from the previous setup. This was checked via `SearchSpace.single_change`, raising:
`SearchSpaceError: one experiment must change exactly one declared parameter`.

This restriction caused failures in live optimization runs:
1. When an optimizer found an improvement, the search advanced `current` to that improved point. The subsequent proposal, while differing by one step from `current`, differed from `space.baseline` by two or more parameters. When `cmd_optimize` called `space.single_change(space.baseline, point)` to format status descriptions, it crashed with `SearchSpaceError`.
2. Grouped multi-parameter experiments, compound adjustments, or setups containing multiple changes could not be evaluated by `SessionEvaluator` or applied via `Rig.ask`, because `SessionEvaluator` rejected any move where `len(changed) != 1`.

## Decision

1. **Add `SearchSpace.changes(before, after)`**:
   Returns a tuple of `SingleChange` records for all axes that differ between `before` and `after`.
2. **Remove single-change gate from `SessionEvaluator`**:
   `SessionEvaluator` validates the target `SetupPoint` within the search space boundaries and invokes `apply_setup(point)` whenever `point != self.physical_point`, allowing stints to evaluate setups with one or more modified parameters.
3. **Iterate changes in `apply(point)`**:
   In `cmd_optimize`, `apply(point)` uses `space.changes(physical, point)` to sequentially ask for each changed parameter (and each of its axle/corner members if grouped) through the bridge, updating `physical = point`.
4. **Multi-parameter description in `drive(point)`**:
   In `cmd_optimize`, `drive(point)` formats stint labels using all changed parameters between the incumbent and target, avoiding `single_change(space.baseline, point)` failures.

## Consequences

- The optimizer can evaluate setups that change multiple parameters in a single stint.
- Subsequent optimization stints after an improvement no longer crash with `SearchSpaceError`.
- `SearchSpace.single_change` is retained for strict single-step transitions where exactly one change is explicitly expected.
