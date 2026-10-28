# ADR-0017 — Every model on the machine is asked in turn

- Status: accepted
- Date: 2026-10-28
- Decided by: what the machine's own configuration holds

## Context

The assistant needs a model for the two things only a model can do: read
what the driver said, and say it back in the driver's language. It decides
nothing; the numbers come from the tool.

The machine's own provider configuration may name more than one provider.
On the reference machine it held four: one that answers 403, one that is
rate limited, one whose server is not running and one whose key is a
placeholder. The program took the first provider with a key of the right
length and stopped there, so a machine whose second provider answers was
held up by its first.

A key of the right length is not a credential, and a provider that refuses
or is rate limited is a provider that cannot answer at that moment. Neither
is a reason to refuse the whole conversation.

## Decision

Every provider in the machine's configuration that has a usable key is a
candidate, and the candidates are asked in turn until one answers. The
first answer is the one used, and the model that gave it is reported.

When none of them answers, every reason is kept, so that the driver is told
what each provider said rather than only that something went wrong.

The environment still comes first: the settings the driver names for this
program are the ones that are used.

## Consequences

- The conversation works as soon as one provider on the machine answers,
  whatever the others are doing.
- A machine where no provider answers says why each one did not, which is
  the difference between "the model did not answer" and a fact the driver
  can act on.
- A provider whose key is a placeholder is still not a provider: the length
  of the key is what says so, and that rule is unchanged.
- The order the providers are asked in is the order they are set up in, so
  the answer does not change from one call to the next.
