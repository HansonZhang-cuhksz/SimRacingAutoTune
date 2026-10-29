# ADR-0049 — The conversation can have the car drive

- Status: accepted
- Date: 2026-10-30
- Decided by: the objective: an agent that tunes the car in conversation
- Relates to: ADR-0020, ADR-0041, ADR-0016

## Context

The conversation could talk about a session and write a change to the car. It
could not make the car drive, and it could not find out whether the change it
had made was worth anything.

That is half a conversation about tuning. The design document says the closed
loop is what converts advice into a tested hypothesis: propose a change, apply
it, drive the reference corners, measure whether the predicted signature
appeared, and either confirm the hypothesis or falsify it and re-diagnose. The
loop command did all of that. The conversation did none of it, so a driver
talking to the assistant was talking about a car that was not being measured.

The two commands were also two different programs. The loop's state was
computed once per round from the session it had just driven, and the
conversation's state was computed once at the start from the session it was
given. Neither could pick up the other's session.

## Decision

**The conversation has a third word.** `apply` writes the change, `drive` has
the car drive and be measured again, and anything else is talk.

**A drive is the loop's own drive.** The session is started again first, so
the stint does not inherit the laps of the one before it, and the laps are
driven by the game's own autopilot through the loop's own rig. The game is
stood in for in the tests in exactly the way the loop's tests stand it in.

**The conversation's state is rebuilt from the session that was driven.** The
diagnosis, the plan, the facts the model is given and the check of the last
change are all made from the new session, so the conversation and the
measurement cannot disagree about what the car did. That state lives in one
place, `_conversation_state`, and it is made once for a session.

**The car is handed back when the stint is over.** A conversation is a
conversation, and the car should not go on lapping while nobody is watching.

**The game is started by the program when it is asked for.** `chat --launch`
does what `tune --launch` does, so a conversation that has the car drive needs
nobody at the keyboard.

## Consequences

- The conversation is a closed loop: describe the car, change it, have the
  car drive, and find out whether the change was worth anything.
- Verified on this machine: the conversation started the game by itself, the
  car drove six laps, the session was measured, and the change that had been
  prescribed earlier was checked against the session that followed it --
  `the entry_understeer_ratio went 1.6573 -> 1.6609 (falls, not far enough to
  say)`, and the best lap went from 71.566 s to 71.715 s.
- A conversation that cannot drive still works: the word is refused plainly,
  with the reason, and the conversation carries on with what it knows.
- What it costs: the conversation's state is now a function of a session
  rather than a set of values computed once, so a drive costs a re-read of the
  log -- several seconds for a long session, which is the same cost the loop
  pays for a round.
