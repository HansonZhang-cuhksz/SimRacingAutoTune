# ADR-0068 — The program drives the stints, and hands each measurement to the model

## Context

`ADR-0067` gave the program an agent: a model that acts on the car through a
tunnel of seven tools, with the owner's NVIDIA chain behind it. It left the
question of who drives unanswered, because the first shape was the model's to
decide — the model called `run_stint` when it wanted one, and wrote a single
report at the end.

The owner then asked for the thing that shape does not deliver. The
optimization half of the program should find a car's setup on a track in a
few automatic drives, with no human driver, and the agent should be in the
middle of it: the program repeatedly gives the model the lap times and the
dynamics measurements of the stint it just drove, and asks it to improve lap
time and driveability. He also asked for the agent to be in conversation with
him, adapting what he says into the tuning.

Those are two different questions about the same model. One is "make this car
faster on its own"; the other is "answer me, and change the car while you
do". One loop cannot be both: the automatic run has a fixed budget of stints
and a deliverable file, and the conversation has a driver waiting for words
and no reason to stop.

The first shape also had a defect that only shows when the model is in charge
of driving. A model that calls `run_stint` twice before prescribing anything
spends two stints to learn nothing, and a model that prescribes two changes
before the first is measured gets the second refused by the gate and wastes
a turn. The budget the client is paying for is stints; the model should not
be able to spend it without a change to show for it.

## Decision

Three things change, and the fourth is unchanged.

**The automatic run drives, and the model prescribes.** `agent.autotune`
takes the session, drives the baseline stint, and then, for each stint that
is left, asks the model for exactly one prescription before driving it. It
gets up to three turns to land one legal change: a refused value or a
reading tool costs a turn and not a stint, and a model that has proposed
nothing legal after those turns ends the run with the reason rather than
being asked until something breaks. Each measurement — the lap times the
game counted, the steady laps the measurement gate kept, the symptoms the
balance and braking read, and the change it is measuring — goes back into
the conversation the model is answering in. When the stints are spent, the
model writes the report, and the run writes the setup the car stands in to
`autotune-result.ini`, beside the setup the optimizer writes.

**What comes after the last measurement is not kept.** Once the budget is
spent, `set_parameter` is answered with the fact that the budget is spent
rather than being obeyed: a change nothing measured would be a change nobody
can defend, and the file the run leaves behind must not carry it.

**The run refuses to start without the car's own setup.** The setup a run
leaves behind is built from the one the car stands in, so a run that cannot
read it would spend every stint and then have nothing to write. That is said
before the first stint is driven.

**The conversation is the driver's.** `agent.conversation.Conversation` keeps
one message history across the driver's messages; one message is one turn,
the model may act through the tunnel on the way to words, and a message it
never answers in words after twelve turns is stopped rather than left
hanging. It is reached by `acautotune chat --agent` on the console and by the
page's chat sidebar with agent mode ticked, which keeps one conversation per
car and track so a second message is answered with the first one's history.

**The single-report flow stays.** `agent --once` is `ADR-0067`'s loop
unchanged: the model plans and acts on its own word. It is kept because it
is the freer instrument, and because the two flows answer different
questions.

`agent` with no flag is the automatic run: `--stints` is the budget, the
first stint of it the baseline.

## Consequences

- A run of six stints with eight laps each is five measured changes and a
  baseline, which is what "a few automatic drives" means here. The number of
  changes the car receives is the stint budget minus one, whatever the model
  would have preferred.
- The model still decides what to change and what each change should do; the
  program decides when the car is measured. Neither can spend the other's
  budget.
- The tunnel's one-change gate and the run's one-prescription-per-stint rule
  now say the same thing from two sides, so a model that ignores the gate
  still cannot get two unmeasured changes into the car.
- The automatic run leaves a setup file; the conversation leaves none, and
  says what it changed instead. A driver who wants his conversation written
  into a setup runs the automatic run afterwards, or asks for the change
  again in the optimizer.
- What this does not do: it does not judge a change by a rule's predicted
  signature the way `optimize` does — the model reads the prediction it made
  and the measurement side by side and decides. A rule book check on the
  model's own prescriptions is the next thing this wants.

## Amendment, same day — the run hands over the best setup, not the last

The first version of the automatic run wrote out whatever the car stood in
when the budget ran out. That is the wrong artifact. A model that makes
five changes will usually make one of them worse, and a file carrying it is
a file that hands the driver a slower car than the run had already found.

So the run keeps an incumbent. After every measured stint it compares the
stint with the best so far by the lap the game counted, and separates two
stints the clock cannot tell apart by the number of symptoms the car
reported — the same order `optimize` uses when the clock stops speaking. A
stint that is not better has its change put back through the channel before
the next prescription, by a `restore` that is the program's own act and does
not arm the one-change gate, because the value it restores is one the car
was already measured on. The next change is therefore made against a setup
that was measured, and the file at the end carries the incumbent's values.

The verdict goes back to the model with the measurement, so it judges its
own change by the numbers the program used rather than by its own
recollection of them. What the run measured — every stint, its change, its
lap times, its symptoms, its whole setup, and which stint was handed over —
is written beside the transcript, so a later run or a person can read what
happened without replaying the conversation.

## Amendment, same day — the run checks the machine before it spends the hour

A run that is going to fail should fail in the first ten seconds. Every
failure this machine has produced in a live attempt so far was outside the
code: no model that answered, a bridge build the tool was not written
against, a session that would not open, a car whose setup could not be read.
Four of those five are readable without starting anything, so `agent
--check` reads them and says what is missing, where it is, and what makes it
pass (rule R14): the key in the environment, the endpoint's own model list —
which also catches one of the four chain names being renamed before the run
slides down the chain for a reason nobody can see — the bridge build
installed in the game, and the car's saved setup. A missing key does not
make the endpoint look unreachable; the endpoint is reported as not asked.

What only a session can answer — that the game is up and the session for
this car and track opened — is left to the run, and said by the run.


