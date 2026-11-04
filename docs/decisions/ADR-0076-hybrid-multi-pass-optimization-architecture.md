# ADR-0076 — Hybrid Multi-Pass Optimization Architecture with Physical State Gating

## Context

The initial optimization loop operated as a single-pass staged coordinate walk: Stage 1 (pressures) $\to$ Stage 2 (springs & ride height) $\to$ Stage 3 (alignment) $\to$ Stage 4 (dampers) $\to$ Stage 5 (aerodynamics).

While this hierarchical sequence respects physical causal ordering (Rule R4), physical parameters are cross-coupled:
1. Changing roll stiffness (springs and anti-roll bars in Stage 2) or aerodynamic downforce (Stage 5) changes the vehicle's roll angle and vertical load distribution.
2. A vehicle with less body roll experiences less dynamic camber loss under cornering, meaning the optimal static camber angle changes after suspension tuning.
3. Similarly, altered normal load impulses and lateral grip change the tyre carcass deflection and heat generation, shifting optimal hot operating pressures.
4. A purely linear, single-pass search leaves early parameters tuned to the old, soft baseline platform rather than the newly optimized platform.
5. In addition, relying exclusively on lap times can reward lucky laps where the vehicle scraped the floor or overheated tyre crowns.

## Decision

1. **Multi-Pass Cyclic Outer Loop (`StructuredOptimizer`)**:
   - Introduce `max_passes: int = 2` into `StructuredOptimizer` (`src/acautotune/optimization/optimizer.py`) and `optimize()` (`src/acautotune/optimization/run.py`).
   - **Pass 1 (Platform & Balance):** Explores all declared stages in hard tuning order to establish vehicle heave stiffness, roll balance, and aerodynamic pitch.
   - **Pass 2 (Contact Patch Reconciliation):** Re-visits the primary coupled contact-patch stages (Stage 1: tyre pressures; Stage 3: camber and toe alignment) starting from the incumbent established in Pass 1.
   - **Early Convergence:** If a pass produces no improvement across any of its stages, the cyclic loop terminates immediately without consuming remaining budget.
   - Total evaluations remain strictly capped by `max_evaluations`.

2. **Physical Telemetry State Target Validation (`judge` in `cli.py`)**:
   - Before evaluating lap time, `judge` checks vehicle physical telemetry states per Rule R16:
     - **Bottoming & Grounding:** If bottoming events increase significantly (`now.bottoming_events > was.bottoming_events + 2`), the proposal is rejected as `"worse"` to prevent aerodynamic platform stalling.
     - **Tyre Crown Overheating:** If middle tyre temperature excess indicates severe carcass distortion, the proposal is rejected as `"worse"`.
     - **Behavioral Falsification:** If dynamic handling response contradicts the causal playbook signature, the proposal is rejected.
   - Only changes that satisfy physical stability are accepted or evaluated for lap-time improvement.

3. **Bayesian Residual Coupling (`GaussianResidualPredictor`)**:
   - The Gaussian Process residual predictor retains observations across all passes, learning non-linear residual interaction terms ($x_i \cdot x_j$) across the full search domain.

4. **Role of LLM**:
   - Per Rule R7, the LLM is **not** included in the numerical optimization loop. Numerical decisions and physical gating are performed entirely by the mathematical surrogate and deterministic telemetry filters. The LLM remains dedicated to high-level driver narration, progress reporting, and conversational chat.

## Consequences

- Parameter cross-couplings between roll stiffness and contact patch are resolved through cyclic outer passes.
- Setups are validated for physical platform health and tyre operating windows, eliminating false positives from erratic or bottoming laps.
- Stint budget is conserved through early convergence checks.
