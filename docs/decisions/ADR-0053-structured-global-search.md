# ADR-0053 — Structured global search needs a conditional certificate

## Context

The optimizer must search a car's complete declared setup space for a fixed
track and default driver without evaluating every combination. Assetto Corsa
lap times are noisy measurements, and the setup space is mixed: some values are
physical quantities, some are click indices, and the available parameters vary
by car.

No algorithm can prove that an untested point of an arbitrary noisy black-box
function is slower without either testing every point or using a valid bound on
the untested points. Bayesian optimization and racing methods reduce the
number of expensive laps, but their guarantees are conditional on the model,
noise, and safety assumptions.

The phrase "default driver" is also ambiguous. The repository currently has a
project reference driver; it is not automatically the same policy as
Assetto Corsa's stock AI.

## Decision

The global search will use a physics-informed, mixed-variable, staged method:

1. Build the finite candidate grid from the car's own setup declarations. A
   physical parameter with no finite grid must receive an explicit measured
   grid before it can enter a certificate.
2. Keep the hard tuning order and make every physical experiment one parameter
   at a time. A full candidate may require an ordered sequence of single
   changes before it is evaluated.
3. Use telemetry-derived sensitivities and the existing vehicle model as priors
   for trust-region Bayesian proposals. Use racing and short-stint
   multi-fidelity checks to discard clearly slower candidates before full
   validation.
4. Re-test finalists in independent sessions with the driver, track, tyres,
   fuel, weather, damage, and session protocol held fixed.
5. Return `best_measured` unless every untested region has a validated
   optimistic lap-time lower bound. Return `certified_epsilon_optimal` only
   when the incumbent's confidence interval and those bounds show that no
   remaining legal setup can be faster by more than the requested epsilon.
6. Record the driver identity in every result. A result is not a claim about
   Assetto Corsa's stock AI until the stock-AI path is measured and named; the
   project reference driver is reported as its own driver.

The first implementation of this contract is the pure search-space,
certificate, and staged proposal layer in
`src/acautotune/optimization/search.py` and
`src/acautotune/optimization/optimizer.py`.

Proposal ranking is adaptive: `optimization/bayesian.py` fits a Gaussian
process to the residual between the car-derived prior and each measured stint.
The optimizer calls the predictor's observer after the baseline and every new
measurement. This model only chooses the next experiment; its posterior is
never accepted as a global proof.

The live command accepts a validated sensitivity envelope through
`--sensitivity-file`. The JSON must declare `validated: true`, identify the
same car, track and `project_reference_ai` driver as the run, and provide one
non-negative sensitivity in seconds per physical unit for every declared setup
parameter. Click-index values are converted through the car's own
`MIN + index * STEP` declaration before distances are priced. The bound
provider covers all remaining grid points in one conservative region without
materialising their Cartesian product. The validation declaration is a run
assumption recorded in the evidence file; it is not inferred from a filename
or from the optimizer's proposal model.
The loader performs these checks before the game is taken over, so a malformed
or mismatched document cannot start a driving run.

## Consequences

- The program can make a defensible near-optimality claim without pretending
  that ordinary Bayesian optimization proves an exact optimum.
- A bound that is only a heuristic produces `best_measured`, not a proof.
- The expensive game loop still needs a high-fidelity evaluator, racing
  controller, and stock-AI driver integration before the full product
  requirement is met.
- The search space and setup transitions inherit the car's representation,
  range, and ordering rules instead of maintaining a second parameter list.
- An envelope that has not been independently validated for the named car,
  track, driver and fixed session conditions is refused by the live command,
  so it cannot turn a heuristic into a global certificate by accident.

## Research basis

- Gaussian-process confidence bounds: Srinivas et al.,
  <https://www.dna.caltech.edu/Papers/Srinivas-2010-regret-ICML.pdf>
- Safe exploration: Sui et al., <https://proceedings.mlr.press/v37/sui15.html>
- Trust-region Bayesian optimization: Eriksson et al.,
  <https://proceedings.neurips.cc/paper/2019/file/6c990b7aca7bc7058f5e98ea909e924b-Paper.pdf>
- Racing and multi-fidelity allocation: Falkner et al.,
  <https://jmlr.org/papers/volume18/16-558/16-558.html>
- Physics-informed race-car sensitivity and setup studies: Corradini et al.,
  <https://pubblicazioni.unicam.it/handle/11581/115934>
