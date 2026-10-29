"""The session controls, and the one that must not be left in place.

The patch reads the session control as part of its own update, every frame. A
request to restart is therefore acted on again and again while it is written,
which was measured on this machine on 29 October as a game window that reloaded
over and over with no progress -- it looked exactly like somebody clicking
restart in the game's own menu.

What is stood in for: the patch's shared memory, because the patch is a part of
a running game and there is none on this machine while the tests run. What is
real: the decision, the order of the writes, and the fact that the request is
taken back even when the write or the wait goes wrong. The bytes written are
the bytes the patch reads, because the packing is the module's own.
"""

from __future__ import annotations

import pytest

from acautotune.reference import csp


class _Recorded:
    """Stands in for one of the patch's mappings, and keeps what was written."""

    def __init__(self) -> None:
        self.written: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.written.append(data)


def _control(monkeypatch) -> tuple[csp.SessionControl, list[tuple[int, int, bool]]]:
    """A session control whose writes are recorded as flags instead of bytes."""
    control = csp.SessionControl()
    seen: list[tuple[int, int, bool]] = []

    def apply(pause: bool = False, restart: bool = False, time_scale: float = 1.0,
              disable_collisions: bool = False) -> None:
        seen.append((int(pause), int(restart), disable_collisions))
        if pause:
            raise AssertionError("a restart must not change the pause")

    monkeypatch.setattr(control, "apply", apply)
    monkeypatch.setattr(csp, "RESTART_DWELL_S", 0.0)
    return control, seen


def test_a_restart_is_asked_for_and_taken_back(monkeypatch) -> None:
    """The request goes in, and the request comes out again."""
    control, seen = _control(monkeypatch)

    control.restart()

    assert seen == [(0, 1, False), (0, 0, False)], (
        "the patch is asked for a restart, and then told it is not asked any more"
    )


def test_the_request_is_taken_back_when_the_wait_goes_wrong(monkeypatch) -> None:
    """An interrupted run must not leave the game restarting.

    A request left behind outlives the program that made it: the patch goes on
    acting on it with nobody watching, and the game reloads until somebody
    closes it.
    """
    control, seen = _control(monkeypatch)

    def interrupted(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(csp.time, "sleep", interrupted)

    with pytest.raises(KeyboardInterrupt):
        control.restart()

    assert seen[-1] == (0, 0, False), "the request was taken back on the way out"


def test_the_dwell_is_long_enough_to_be_read_and_short_enough_not_to_repeat(
    monkeypatch,
) -> None:
    """The patch reads once a frame, so the dwell is measured in frames.

    Too short and the request is never seen, and the round measures the laps of
    a session it did not restart. Too long and the patch asks for a second
    restart in a later second, which is the reloading that was reported.
    """
    assert 0.04 <= csp.RESTART_DWELL_S <= 0.5, (
        "three frames of a slow game at twenty a second, and under half a second"
    )


def test_the_request_is_the_byte_the_patch_reads(monkeypatch) -> None:
    """The flags are packed where the patch looks for them.

    The first three bytes are the pause, the restart and the collision switch,
    which is the order the structure declares. A byte in the wrong place is a
    request the patch never sees, and nothing else would say so.
    """
    control = csp.SessionControl()
    sim, sim_v1 = _Recorded(), _Recorded()
    monkeypatch.setattr(control, "_sim", sim, raising=False)
    monkeypatch.setattr(control, "_sim_v1", sim_v1, raising=False)

    control.apply(restart=True)

    assert sim.written[-1][:3] == bytes((0, 1, 0)), "pause off, restart on, collisions on"
    assert sim_v1.written[-1][:3] == bytes((0, 1, 0))


def test_a_run_takes_the_controls_back_before_it_asks_for_anything(
    monkeypatch,
) -> None:
    """A request left by an interrupted run is cleared, and nothing is asked.

    Without this, a game still restarting from an earlier run would go on
    restarting while the new run waited for a session that could never settle.
    """
    from acautotune.reference import rig as rig_module

    order: list[str] = []

    class _Control:
        def __init__(self) -> None:
            pass

        def release(self) -> None:
            order.append("release")

        def restart(self) -> None:
            order.append("restart")

        def close(self) -> None:
            order.append("close")

    monkeypatch.setattr(csp, "SessionControl", _Control)

    rig_module.the_game()

    assert order == ["release"], "the controls are taken back, and no restart is asked"
