# ADR-0004 — What the game's corner channels actually hold

- Status: accepted
- Date: 2026-10-25
- Decided by: implementation, on evidence from a real session

## Context

Assetto Corsa publishes several channels that answer with a tuple of four numbers. The obvious reading is "one number per corner". The bridge that was installed named the wheel it wanted and wrote the tuple under that name, and the game handed back the same four numbers whatever corner was asked for. Every such channel therefore ended up in the file sixteen times over under four different corner names: four values, four copies, sixteen labels. The file was the right width, so nothing looked broken.

The file has been repaired and the bridge rewritten, but repairing the file left a question open: when the tuple holds four numbers, which number is which corner?

The session provides several ways to answer it, and they do not all agree.

## Evidence

**The axle split is settled.** The Z4 GT3 declares `CAMBER_LF` and `CAMBER_RF` over −5…−0.5 degrees and `CAMBER_LR` and `CAMBER_RR` over −3…0.5. The four values of the camber tuple average −2.84, −2.92, −1.62 and −1.84 degrees. The first pair is the front axle, the second the rear, and the values sit inside the car's own declared ranges.

**The two values of a pair are on opposite sides.** Under cornering the load transfer flips between them: with the lateral acceleration above one gram, one pair carries 11 271 N and the other 3 020 N, and with the acceleration reversed the two swap over.

**The left and right are not settled by the data alone.** The steering wheel angle and the lateral acceleration have opposite signs (correlation −0.67), so one of them is left-positive and the other right-positive, and the telemetry does not say which. The order used is the game's own wheel order, front left, front right, rear left, rear right.

**The tyre temperature zones are inner, middle and outer.** The middle band of the tyre is never the hottest; the outer band is, on all four wheels. The band order is the same on the left and on the right, and the front tyres run about 20 degrees cooler than the rear.

**Some channels are not what their names say.**

| Channel | What the data shows | Usable? |
|---|---|---|
| `tyre_temp` | Per wheel, three bands, inner to outer. Holds −200 for the first 98 s of the session, which is the game's "no reading" marker. | yes, with the sentinel dropped |
| `toe_in_deg` | The rear wheels hold a constant ±0.07 degrees with opposite signs left and right, which is the toe. The front wheels hold the steered wheel angle: correlation 0.999 with the steering wheel angle and a constant ratio of about 17. | rear only |
| `core_temp_c` | Does not track the surface temperature of the same tyre under any ordering of the four values. | no |
| `camber_deg` | Swings to ±16 degrees while driving, including on samples with no contact. | no; the static value comes from the setup |
| `slip_angle_patch`, `tyre_slip` | The same value in all four corners. | no |
| `local_velocity` | The third value is the forward speed (correlation 0.998 with it), so the tuple is not the three axes in the order their names suggest. | only the forward speed |
| `local_angular_velocity` | The third value does not correlate with the lateral acceleration, so it is not the yaw rate. | no |

## Decision

- The tuple of a corner channel is the game's own wheel order: front left, front right, rear left, rear right. The axle split and the opposite-side relationship are confirmed from the data; the left and right assignment rests on the game's wheel order and is the one part of this that the telemetry cannot confirm on its own.
- The bridge reads a tuple channel once and writes four columns for it, so the file cannot end up with four copies of the same value again.
- The analysis layer decides from the values whether a corner channel really varies from corner to corner, and says so when it does not. The bridge no longer makes that judgement, because a probe taken while the car is standing still sees the same reading on every corner and would call every channel a corner repeated.
- A channel that does not hold what its name says is reported and not used. The static value of an alignment setting comes from the car's own setup, not from the telemetry.

## Consequences

- The tool can talk about the front axle and the rear axle with confidence, and about a left/right asymmetry on the strength of the game's wheel order.
- The channels in the table above are marked as not usable and are not fed to the diagnosis layer. The setup file, not the telemetry, is the source for camber and toe.
- A channel that the game does not implement for a particular car simply does not appear in the file, because the bridge plans its columns from what the car answers.

## Alternatives considered

- Trust the channel names: rejected, four of them do not hold what they say.
- Read the corners by asking the game for one corner at a time: rejected, that is what produced four copies of the same four numbers.
- Leave the corner order unnamed and index the corners: rejected, the axle split is known and naming it makes the diagnosis legible; the left and right are recorded here as the assumption they are.
