# ADR-0015 — A commit message is written for the commit it describes

- Status: accepted
- Date: 2026-10-28
- Decided by: an incident on the branch, and the owner's instruction

## Context

The contract forbids rewriting published history. A commit for the damper bands
landed on `local-agent` carrying the message of the commit before it, because the
message was taken from `var/commit-message.txt`, a file left over from that earlier
commit, rather than being written for the change being committed.

The branch has nothing on the remote: `origin` holds `main` only. So the commit was
not published, and the question was whether correcting its message fell inside the
forbidden rewrites.

## Decision

A commit message is written for the change it describes and is not read from a file
another commit left behind. A message file is not reused; when one is used it is
written for that commit at that time.

The message of a commit that has not been published may be corrected, because
nothing anyone else has based work on is changed. The rule against rewriting history
protects shared history, and a commit on a branch that exists only on this machine
is not shared. A commit that has been published is not touched: the record of a
wrong message on a published commit stands, and the correction is made in the
progress log.

## Consequences

- The incident is closed by the correction, and the rule that caused the question is
  now written down, so the same ambiguity does not have to be argued again.
- `var/commit-message.txt` is scratch and is not part of the record. It is not to be
  read as the source of a message.
- The distinction between published and unpublished history is now explicit: the
  check is whether the remote has the commit, and it is checked before an amendment
  rather than assumed.
