"""Finding the game's window, and handing its menu an Enter.

The game waits at its menu for a press of Drive, and the program starts the
session by pressing Enter at that menu, which the owner measured as the key the
menu answers.

The window is told from every other window on the screen by the program that
owns it, which is `acs.exe`. That rule was learned the hard way: the window used
to be found by a word in its title, and Content Manager's title carries the
game's name -- so the program took the launcher for the game, decided the game
was already running, never started it, brought the launcher forward and tried to
press Enter there.

What is stood in for: the window list and the keyboard, because neither exists
on this machine's screen while the tests run. What is real: the key sequence the
module builds, which is the part that decides whether the game sees a press at
all, and the rule that tells the game's window from another program's.
"""

from __future__ import annotations

import ctypes

import pytest

from acautotune.reference import screen


def _one_window(monkeypatch, program: str = "acs.exe", rect=(100, 50, 900, 650)):
    """Stand one window in for the whole window list, owned by `program`.

    Every window call the module makes goes through the stand-in, because the
    window list of the machine running the tests holds whatever the owner has
    open.
    """
    monkeypatch.setattr(screen, "the_program_behind", lambda _hwnd: program)
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 12)

    def get_rect(_hwnd, out):
        # The argument arrives as a by-reference pointer; the structure it
        # points at is what the window's rectangle is written into.
        out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = rect
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(1234), 0)
        return True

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


def test_the_window_is_found_by_the_program_that_owns_it(monkeypatch) -> None:
    """The game's own program owns the window the key belongs to."""
    _one_window(monkeypatch)

    assert screen.the_game_window() == (100, 50, 800, 600)


def test_the_launcher_is_not_the_game(monkeypatch) -> None:
    """Content Manager is up and the game is not, and that is not the game.

    This is the fault that stopped a whole run: the launcher's title carries
    the game's name, so it matched, the program said the game was already up,
    started nothing, and pressed Enter at the launcher.
    """
    _one_window(monkeypatch, program="content manager.exe")

    assert screen.the_game_window() is None
    assert screen.the_game_window_handle() is None


def test_the_program_behind_a_window_is_the_name_of_its_exe(monkeypatch) -> None:
    """The question asked of a window is answered by its process' own file."""
    asked: list[int] = []

    def open_process(_access, _inherit, pid):
        asked.append(pid)
        return 4321

    def full_name(_handle, _flags, buffer, size):
        buffer.value = r"C:\SteamLibrary\steamapps\common\assettocorsa\acs.exe"
        size._obj.value = len(buffer.value)
        return 1

    closed: list[int] = []
    monkeypatch.setattr(screen._kernel32, "OpenProcess", open_process)
    monkeypatch.setattr(screen._kernel32, "QueryFullProcessImageNameW", full_name)
    monkeypatch.setattr(screen._kernel32, "CloseHandle", lambda handle: closed.append(handle))

    def thread_process(_hwnd, out):
        out._obj.value = 777
        return 1

    monkeypatch.setattr(screen._user32, "GetWindowThreadProcessId", thread_process)

    assert screen.the_program_behind(1234) == "acs.exe"
    assert asked == [777]
    assert closed == [4321], "the handle is let go of"


def test_the_key_the_game_answers_is_enter() -> None:
    """Enter clicks the selected button, and the down arrow selects the next.

    The owner measured both: pressing Enter at the menu does not start a drive,
    it clicks whichever button is highlighted, and the down arrow moves the
    highlight.
    """
    assert screen.VK_RETURN == 0x0D
    assert screen.VK_DOWN == 0x28


def test_the_input_block_is_the_size_the_operating_system_reads() -> None:
    """The structure is one the operating system will accept.

    It checks the size it is handed against its own and refuses the call when
    they disagree, so a structure that is too small is a key that is never
    delivered -- and it fails silently, because the game simply does nothing.
    """
    assert ctypes.sizeof(screen._INPUT) == 40


def test_drive_is_reached_by_the_corner_the_arrow_and_enter(monkeypatch) -> None:
    """The whole sequence, in the order the menu needs it.

    Enter clicks whatever is highlighted, and what is highlighted depends on
    where the pointer is. So the pointer is put where there is no button, the
    down arrow selects the first button, and Enter clicks it.
    """
    _one_window(monkeypatch)
    _shown, forwarded = _a_window_that_takes_the_key(monkeypatch)
    monkeypatch.setattr(screen, "BETWEEN_KEYS_S", 0.0)
    order: list[object] = []

    def move(x, y):
        order.append(("pointer", x, y))
        return 1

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
        order.append(("key", sent[-1][1][0][0]))
        return count

    monkeypatch.setattr(screen._user32, "SetCursorPos", move)
    monkeypatch.setattr(screen._user32, "SendInput", fake_send_input)

    screen.press_drive(looks=1)

    assert forwarded == [1234], "the game's window is given the foreground first"
    assert order == [
        ("pointer", 100 + screen.CORNER_INSET_PX, 50 + screen.CORNER_INSET_PX),
        ("key", screen.VK_DOWN),
        ("key", screen.VK_RETURN),
    ], "the corner, then the arrow, then Enter -- and in that order"

    for size, presses in sent:
        assert size == ctypes.sizeof(screen._INPUT)
        assert presses[0][1] == 0, "the key goes down"
        assert presses[1] == (presses[0][0], screen._KEYEVENTF_KEYUP), "and comes up"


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
    monkeypatch.setattr(
        screen._user32, "SendInput", lambda _count, _e, _s: sent.append(1)
    )

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=1)

    assert not sent, "no key is sent blind"
    assert "could not be brought to the front" in str(error.value)


def test_a_game_that_is_not_up_is_never_sent_a_key(monkeypatch) -> None:
    """No window, no key, no pointer, and a plain reason."""
    sent: list[object] = []

    monkeypatch.setattr(screen, "window_handle", lambda _program: None)
    monkeypatch.setattr(screen, "_press_key", lambda key: sent.append(key))
    monkeypatch.setattr(screen, "_put_the_mouse_in_the_corner", lambda hwnd: sent.append(hwnd))

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=2, look_interval_s=0.0)

    assert not sent, "nothing is sent when there is no window to send it to"
    assert "did not come up" in str(error.value)
