# ADR-0050 — The change is put back into the car before it drives

- Status: accepted
- Date: 2026-10-30
- Decided by: a live conversation whose change was gone from the car it drove
- Relates to: ADR-0049, ADR-0016, ADR-0011

## Context

The conversation was run live twice on the night of 30 October. The first
conversation changed the front toe and drove six laps. The second conversation
changed it again and drove six more.

The check of the change against the session that followed it said:

    the change that was prescribed: TOE_OUT_LF 5 -> 4. This session ran
    TOE_OUT_LF = 5, so the change was not in the car and the session says
    nothing about it.

The change had been made in the running session, through the app, and the app
had said `ok`. It was gone by the next session.

A session that starts again takes its setup from the garage: the file the game
keeps. A change made in the running session is in the running session, and
nothing writes it to that file. So the change was in the car for the laps it
was made in and nowhere else.

Two things followed from it. The conversation could not judge its own change,
because the session it drove did not have it. And the atlas recorded a
measurement of a change the car never ran -- two records of `TOE_OUT_LF
5 -> 4`, both `unclear`, both for sessions that ran the toe at five. Those
records then refused the rule's own next step, because the atlas reads its
records as evidence that the change was tried.

## Decision

**The change the standing instruction names is asked for again in the session
that is about to be driven.** The conversation's drive asks the app to make it,
through the app's own route, before the stint begins.

**The file the game keeps is left alone.** It is the driver's own saved setup,
and the app makes the change in the running session without touching it. The
conversation's `apply` still writes only a new file of its own.

**A session whose setup is not known says so, and nothing is recorded.** The
check of a change needs to know that the change was in the car for the session
being judged. When it cannot tell, the session says nothing about the change and
no record is written -- because the atlas reads its records as measurements.

**The two records that measured a change the car never ran are out of the
atlas.** They were written by the version of the check that could not tell the
change was absent. They are not evidence about the change, and one of them was
refusing a change that should have been offered.

## Consequences

- The conversation can judge its own change: the stint it drives is a stint of
  the car with the change in it.
- The atlas holds measurements and nothing else, which is what every refusal in
  it assumes.
- What it costs: the drive asks the app for the change as well as for the
  laps, so a drive is one request more than it was.
- The standing instruction is what carries the change. A conversation that
  applies nothing has nothing to carry, and the stint is of the car as it was.
