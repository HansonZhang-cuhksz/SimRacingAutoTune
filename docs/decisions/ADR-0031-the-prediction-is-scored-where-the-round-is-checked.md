# ADR-0031 — The model's prediction is scored where the round is checked

- Status: accepted
- Date: 2026-10-29
- Decided by: reading where `optimization/score.py` was called from

## Context

The time layer says what a change is worth before the round is spent on it. A
prediction that is never scored is advice that cannot be wrong, which `R6`
forbids: advice that cannot be falsified cannot be right either.

The scoring existed (`optimization/score.py`), and it was called from one place:
`acautotune verify`, the command a person runs by hand after a session.

The loop — the rounds the program drives itself, which is the whole point of the
tool — never called it. The model made a prediction before every round, the
round was driven, the round was verified against the rule's signature, and the
prediction was never mentioned again.

## Decision

The loop scores the prediction as part of verifying the round, and the score is
kept with the response.

- `Response` carries `predicted_s` and `prediction_verdict`.
- `_verify_round` scores the instruction's prediction against the measured
  change, using the same yardstick the refusals use: the scatter of the car's
  own best laps here.
- `verify` score and keeps it too, so both routes record the same thing.
- The prescription says how the model's predictions have held on this car here
  wherever it quotes a price, because a price from a model that has been wrong
  every time is not the same statement as one from a model that has held.
- A response written before the field existed reads as no prediction, which is
  an absence and not a fault.

The score is how far the prediction was from what the car did, judged against
the scatter. A model that predicted a gain of a third of a tenth and measured
three times that has failed, even though it was wrong in a favourable direction:
being better than predicted is still being wrong about the car.

## Consequences

- The model can be seen drifting across the rounds of a run instead of only at
  the moment somebody thought to ask.
- The atlas now answers "how good is this model on this car" as well as "what
  did this change do".
- A prediction inside the scatter is not called right and not called wrong: it
  is `held`, which is the honest answer when the number cannot be told apart
  from the driving.
- With fewer than three rounds there is no scatter, and the prediction is
  `unscored`. A prediction nobody could check has not been checked.
