"""Finding the game's window, and handing its menu an Enter.

The game waits at its menu for a press of Drive, and the program starts the
session by pressing Enter at that menu, which the owner measured as the key
the menu answers. What is stood in for: the window and the keyboard, because
neither exists on this machine's screen while the tests run. What is real:
the key sequence the module builds, which is the part that decides whether
the game sees a press at all, and the rule that the window is found by the
name the game gives itself rather than by a place on the screen.
"""

from __future__ import annotations

import ctypes

import pytest

from acautotune.reference import screen


def _one_window(monkeypatch, title: str = "Assetto Corsa", rect=(100, 50, 900, 650)):
    """Stand one window in for the whole window list, and let the key be built.

    Every window call the module makes goes through the stand-in, because the
    window list of the machine running the tests holds whatever program the
    owner has open.
    """
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(
        screen._user32, "GetWindowTextLengthW", lambda _hwnd: len(title)
    )

    def get_text(_hwnd, buffer, _length):
        buffer.value = title
        return 0

    def get_rect(_hwnd, out):
        # The argument arrives as a by-reference pointer; the structure it
        # points at is what the window's rectangle is written into.
        out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = rect
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(1234), 0)
        return True

    monkeypatch.setattr(screen._user32, "GetWindowTextW", get_text)
    monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(screen._user32, "EnumWindows", enumerate_windows)


def _a_window_that_takes_the_key(monkeypatch, minimised: bool = False):
    """The rest of the window calls, for a path that sends the key."""
    monkeypatch.setattr(screen._user32, "IsIconic", lambda _hwnd: minimised)
    shown: list[tuple[int, int]] = []
    monkeypatch.setattr(
        screen._user32,
        "ShowWindow",
        lambda hwnd, how: shown.append((hwnd, how)) or 0,
    )
    forwarded: list[int] = []
    monkeypatch.setattr(
        screen._user32,
        "SetForegroundWindow",
        lambda hwnd: forwarded.append(hwnd) or 1,
    )
    # The window the foreground call aimed at is the one that ends up in
    # front, which is what the module checks before sending the key.
    monkeypatch.setattr(screen._user32, "GetForegroundWindow", lambda: 1234)
    monkeypatch.setattr(screen._user32, "BringWindowToTop", lambda _hwnd: 1)
    monkeypatch.setattr(screen, "SETTLE_S", 0.0)
    return shown, forwarded


def test_the_window_is_found_by_the_name_the_game_gives_itself(monkeypatch) -> None:
    """The window is found by name, so the key is never sent to another
    program."""
    _one_window(monkeypatch)

    assert screen.the_game_window() == (100, 50, 800, 600)


def test_a_window_with_another_name_is_not_the_game(monkeypatch) -> None:
    """A window that does not carry the game's name is not where the key
    goes."""
    _one_window(monkeypatch, title="Notepad")

    assert screen.the_game_window() is None


def test_the_key_the_game_answers_is_enter() -> None:
    """The key is Enter, which is what the owner measured the menu answering."""
    assert screen.VK_RETURN == 0x0D


def test_the_input_block_is_the_size_the_operating_system_reads() -> None:
    """The structure is one the operating system will accept.

    It checks the size it is handed against its own and refuses the call when
    they disagree, so a structure that is too small is a key that is never
    delivered -- and it fails silently, because the game simply does nothing.
    """
    assert ctypes.sizeof(screen._INPUT) == 40


def test_pressing_drive_sends_one_enter_to_the_game(monkeypatch) -> None:
    """One press: the key down and the key up, in one block, after the window
    has been given the foreground."""
    _one_window(monkeypatch)
    _shown, forwarded = _a_window_that_takes_the_key(monkeypatch)
    sent: list[tuple[int, list[tuple[int, int]]]] = []

    def fake_send_input(count, events, size):
        sent.append(
            (
                size,
                [
                    (events[index].union.ki.wVk, events[index].union.ki.dwFlags)
                    for index in range(count)
                ],
            )
        )
        return count

    monkeypatch.setattr(screen._user32, "SendInput", fake_send_input)

    screen.press_drive(looks=1)

    assert forwarded == [1234], "the game's window is given the foreground first"
    assert len(sent) == 1, "one press, not two"
    size, presses = sent[0]
    assert size == ctypes.sizeof(screen._INPUT)
    assert presses == [
        (screen.VK_RETURN, 0),
        (screen.VK_RETURN, screen._KEYEVENTF_KEYUP),
    ]


def test_a_window_that_is_minimised_is_put_back_before_the_key(monkeypatch) -> None:
    """A key aimed at a minimised window is a key the game never sees."""
    _one_window(monkeypatch)
    shown, _forwarded = _a_window_that_takes_the_key(monkeypatch, minimised=True)
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert shown == [(1234, 9)], "SW_RESTORE, which is what puts it back"


def test_the_foreground_is_borrowed_when_another_window_has_it(monkeypatch) -> None:
    """A command run from a terminal is not the program in front.

    The system refuses to hand the foreground to a program that is not in
    front, which is the usual case here, so the input state of the window
    that is in front is joined for the length of the call -- and let go of
    afterwards, whatever happens.
    """
    _one_window(monkeypatch)
    _a_window_that_takes_the_key(monkeypatch)
    front = {"window": 999}
    monkeypatch.setattr(screen._user32, "GetForegroundWindow", lambda: front["window"])
    monkeypatch.setattr(
        screen._user32,
        "GetWindowThreadProcessId",
        lambda hwnd, _process: 11 if hwnd == 999 else 22,
    )
    attached: list[tuple[int, int, bool]] = []
    monkeypatch.setattr(
        screen._user32,
        "AttachThreadInput",
        lambda one, other, on: attached.append((one, other, on)) or 1,
    )

    def take_the_front(hwnd):
        front["window"] = hwnd
        return 1

    monkeypatch.setattr(screen._user32, "SetForegroundWindow", take_the_front)
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert attached == [(11, 22, True), (11, 22, False)], (
        "the window in front is joined with, and the join is let go of"
    )


def test_the_foreground_is_not_borrowed_from_a_window_that_is_already_it(
    monkeypatch,
) -> None:
    """Nothing to join when the game is already the window in front."""
    _one_window(monkeypatch)
    _a_window_that_takes_the_key(monkeypatch)
    attached: list[tuple[int, int, bool]] = []
    monkeypatch.setattr(
        screen._user32,
        "AttachThreadInput",
        lambda one, other, on: attached.append((one, other, on)) or 1,
    )
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert not attached


def test_a_key_the_system_did_not_take_is_not_reported_as_pressed(
    monkeypatch,
) -> None:
    """A press the system dropped raises rather than looking like success."""
    _one_window(monkeypatch)
    _a_window_that_takes_the_key(monkeypatch)
    monkeypatch.setattr(screen._user32, "SendInput", lambda _count, _e, _s: 0)

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=1)

    assert "not delivered" in str(error.value)


def test_a_window_that_does_not_come_to_the_front_is_not_sent_a_key(
    monkeypatch,
) -> None:
    """An Enter sent with another window in front goes to that window.

    That is the same failure as a click aimed at a place that was not
    recognised, so it is reported instead of sent.
    """
    _one_window(monkeypatch)
    _a_window_that_takes_the_key(monkeypatch)
    sent: list[int] = []
    # Something else has the focus: the foreground call did not take.
    monkeypatch.setattr(screen._user32, "GetForegroundWindow", lambda: 999)
    monkeypatch.setattr(screen._user32, "SendInput", lambda _count, _e, _s: sent.append(1))

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=1)

    assert not sent, "no key is sent blind"
    assert "could not be brought to the front" in str(error.value)


def test_a_game_that_is_not_up_is_never_sent_a_key(monkeypatch) -> None:
    """No window, no key, and a plain reason."""
    sent: list[int] = []

    monkeypatch.setattr(screen, "the_game_window_handle", lambda: None)
    monkeypatch.setattr(screen, "_press_enter", lambda: sent.append(1))

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=2, look_interval_s=0.0)

    assert not sent
    assert "did not come up" in str(error.value)


def test_the_wait_starts_the_session_when_it_does_not_come(monkeypatch, capsys) -> None:
    """The program starts the session rather than waiting for a person to.

    The wait is given a short while first, and the key is sent only when the
    session has not started on its own.
    """
    from acautotune import cli
    from acautotune.reference.session import DriveError

    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(
        "acautotune.reference.screen.the_game_window", lambda: (0, 0, 800, 600)
    )
    pressed: list[str] = []
    waits: list[float] = []

    def fake_wait(timeout_s, _hint):
        waits.append(timeout_s)
        if len(waits) == 1:
            raise DriveError("no session yet")
        return "the car's state"

    def fake_press():
        pressed.append("pressed")

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    assert pressed == ["pressed"]
    assert waits == [cli.PRESS_DRIVE_AFTER_S, 120.0]
    assert "pressed Enter" in capsys.readouterr().out


def test_the_wait_does_not_press_when_the_session_is_already_running(
    monkeypatch, capsys
) -> None:
    """A session that is running is left alone."""
    from acautotune import cli

    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    pressed: list[str] = []

    def fake_wait(_timeout_s, _hint):
        return "the car's state"

    def fake_press():
        pressed.append("pressed")

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    assert not pressed
    assert "pressed Enter" not in capsys.readouterr().out


def test_a_game_that_is_not_running_is_said_so(monkeypatch, capsys) -> None:
    """A game that is not up has no menu to start a session from."""
    from acautotune import cli
    from acautotune.reference.session import DriveError

    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: None)
    waits: list[float] = []

    def fake_wait(timeout_s, _hint):
        waits.append(timeout_s)
        if len(waits) == 1:
            raise DriveError("no session yet")
        return "the car's state"

    monkeypatch.setattr("acautotune.reference.screen.press_drive", lambda: None)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    printed = capsys.readouterr().out
    assert "the game is not running" in printed
    assert "--launch" in printed


def test_a_key_that_could_not_be_sent_is_not_a_fault(monkeypatch, capsys) -> None:
    """The program says what happened and keeps waiting."""
    from acautotune import cli
    from acautotune.reference.session import DriveError

    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(
        "acautotune.reference.screen.the_game_window", lambda: (0, 0, 800, 600)
    )
    waits: list[float] = []

    def fake_wait(timeout_s, _hint):
        waits.append(timeout_s)
        if len(waits) == 1:
            raise DriveError("no session yet")
        return "the car's state"

    def fake_press():
        raise screen.ScreenError("the game's window did not come up")

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    assert "did not come up" in capsys.readouterr().out
