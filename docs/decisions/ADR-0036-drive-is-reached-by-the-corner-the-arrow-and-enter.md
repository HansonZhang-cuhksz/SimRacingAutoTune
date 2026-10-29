# ADR-0036 — Drive is reached by the corner, the down arrow and Enter

- Status: accepted
- Date: 2026-10-29
- Decided by: the owner, correcting a measurement
- Corrects: ADR-0032

## Context

`ADR-0032` had the program start a session by sending one Enter to the game's
window. That was taken from a measurement: the owner pressed Enter with the
mouse over the Drive button, and the drive started. The measurement was right
about what happened and wrong about why.

The owner corrected it. Enter does not start a drive. Enter clicks **whichever
button the menu has selected**, and the menu has several buttons down its left
side with Drive at the top. Which one is selected depends on where the pointer
is, because each button highlights when the pointer is over it. The press that
started the drive did so because the pointer was over Drive at the time.

So a single Enter is not a way to start a session. It is a way to click
whatever the pointer happens to be over, which on a menu of six buttons is one
chance in six of being right and no way at all to know which one it was.

## Decision

The menu is driven to Drive by a sequence whose starting state is fixed:

1. **The pointer goes to the window's top-left corner.** The buttons do not
   reach the corner, so no button is highlighted there and the selection starts
   from the same place on every run.
2. **The down arrow is pressed once.** It selects the first button, and the
   first button is Drive.
3. **Enter is pressed once.** It clicks the selected button.

A short pause is left between the steps, because the game reads its input once a
frame and two keys delivered in one instant can be read as one press.

Nothing is read from the screen, and no place on the screen is clicked. The
sequence is the one a person uses with a keyboard, and the window it is used in
is the game's own window, identified by the program that owns it.

The rest of ADR-0032 stands: the window is the game's own, it is brought to the
front and checked to be there before any key is sent, a run that cannot start a
session stops with a reason, and the sequence is repeated up to three times
while the game is still loading.

## Consequences

- The start of a session no longer depends on where the pointer happens to be.
  That was the fault: the same command could start a drive, open the setup
  screen or do nothing, according to where the mouse had last been left.
- The pointer is left in the window's corner rather than put back. That is the
  state the sequence starts from, so leaving it there makes the next run
  start from where this one assumed; anything else re-introduces the thing that
  was wrong.
- What is still an assumption: that Drive is the first button and that one press
  of the down arrow selects it from the corner. The owner measured both. If a
  menu with a different order is ever used, the first press will click the wrong
  button, and the run will then say the session did not start rather than
  clicking again blindly.
- What this does not fix: nothing outside the game can see which button is
  selected. The sequence is unconditional, which is the point of it -- a
  sequence that had to look would be a sequence that could be wrong about what
  it saw.
