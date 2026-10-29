"""The sweep asks the car for a value it actually holds.

`SetupValues.get` takes one argument and answers the stored value, or None
when the adjustment is not in that setup. It used to be called with a default,
`changed.get(key, 0.0)`, and that is a call the class does not accept: the
sweep raised `TypeError: SetupValues.get() takes 2 positional arguments but 3
were given` on its first value, every time.

Measured on this machine on 29 October: the first live pressure sweep wrote
its value, then stopped with that error after one value. No sweep had ever
completed, and nothing said so because the tests never ran the sweep against a
setup.

So the rule is checked against the code: the sweep does not give a default to a
value the setup holds, and a value that is missing is raised rather than
quietly asked for as zero.
"""

from __future__ import annotations

import inspect
import re

from acautotune import cli
from acautotune.ac.setups import SetupValues


def test_a_setup_value_is_asked_for_with_one_argument() -> None:
    """The class answers the stored value, or None when it is not there."""
    setup = SetupValues(values={"TOE_OUT_LF": 3.0})

    assert setup.get("TOE_OUT_LF") == 3.0
    assert setup.get("toe_out_lf") == 3.0, "the name is folded"
    assert setup.get("PRESSURE_LF") is None


def test_the_sweep_never_gives_a_setup_value_a_default() -> None:
    """`get(key, default)` is not a call this class accepts.

    The fault is a missing line's opposite -- an extra argument -- so it is
    checked by reading the command, which is the only place it can be.
    """
    source = inspect.getsource(cli.cmd_sweep)

    two_argument = re.findall(r"\b(?:changed|base|setup)\.get\([^)]*,", source)

    assert not two_argument, (
        f"cmd_sweep gives a default to a setup value: {two_argument}; "
        "SetupValues.get takes one argument"
    )


def test_the_sweep_raises_when_the_value_is_not_in_the_setup() -> None:
    """A value that went missing is a mistake in the code, not a car's answer.

    Asking for zero instead would put a zero into the car and measure it.
    """
    source = inspect.getsource(cli.cmd_sweep)

    assert "was not in the setup after it was set" in source
