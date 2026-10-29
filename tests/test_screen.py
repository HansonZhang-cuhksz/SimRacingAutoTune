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

GAME = 1234
OTHER = 999


def _one_window(monkeypatch, program: str = "acs.exe", rect=(100, 50, 900, 650)):
    """Stand one window in for the whole window list, owned by `program`.

    Every window call the module makes goes through the stand-in, because the
    window list of the machine running the tests holds whatever the owner has
    open. Only the window the list yields belongs to `program`; every other
    handle belongs to something else, which is what lets a test tell the game
    from the program somebody is looking at.
    """
    monkeypatch.setattr(
        screen,
        "the_program_behind",
        lambda hwnd: program if hwnd == GAME else "explorer.exe",
    )
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 12)

    def get_rect(_hwnd, out):
        # The argument arrives as a by-reference pointer; the structure it
        # points at is what the window's rectangle is written into.
        out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = rect
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(GAME), 0)
        return True

    monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(screen._user32, "EnumWindows", enumerate_windows)


def _a_window_that_takes_the_key(monkeypatch, minimised: bool = False):
    """The rest of the window calls, for a path that raises the game's window.

    The window in front starts as somebody else's, and taking the front is
    what moves it to the game -- which is the state the module then checks.
    """
    front = {"window": OTHER}
    monkeypatch.setattr(screen._user32, "IsIconic", lambda _hwnd: minimised)
    shown: list[tuple[int, int]] = []
    monkeypatch.setattr(
        screen._user32,
        "ShowWindow",
        lambda hwnd, how: shown.append((hwnd, how)) or 0,
    )
    raised: list[int] = []

    def take_the_front(hwnd):
        raised.append(hwnd)
        front["window"] = hwnd
        return 1

    monkeypatch.setattr(screen._user32, "SetForegroundWindow", take_the_front)
    monkeypatch.setattr(screen._user32, "GetForegroundWindow", lambda: front["window"])
    monkeypatch.setattr(screen._user32, "BringWindowToTop", lambda _hwnd: 1)
    monkeypatch.setattr(screen, "SETTLE_S", 0.0)
    return shown, raised, front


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
    _shown, raised, _front = _a_window_that_takes_the_key(monkeypatch)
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

    assert raised == [GAME], "the game's window is given the foreground first"
    assert order == [
        ("pointer", 100 + screen.CORNER_INSET_PX, 50 + screen.CORNER_INSET_PX),
        ("key", screen.VK_DOWN),
        ("key", screen.VK_RETURN),
    ], "the corner, then the arrow, then Enter -- and in that order"

    for size, presses in sent:
        assert size == ctypes.sizeof(screen._INPUT)
        assert presses[0][1] == 0, "the key goes down"
        assert presses[1] == (presses[0][0], screen._KEYEVENTF_KEYUP), "and comes up"


def test_a_splash_window_is_not_mistaken_for_the_interface(monkeypatch) -> None:
    """The game shows a small window of its own while it starts.

    Two windows belong to the same program, and the interface is drawn in the
    larger one. The largest is therefore the one to raise, and the one the
    handle answers with -- a key sent to the small one is a key the menu never
    sees.
    """
    splash = 1234
    menu = 4321
    monkeypatch.setattr(
        screen, "the_program_behind", lambda hwnd: "acs.exe" if hwnd in (splash, menu) else "explorer.exe"
    )
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 12)

    def get_rect(hwnd, out):
        if hwnd == menu:
            out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = 0, 0, 1920, 1080
        else:
            out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = 560, 240, 1360, 840
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(splash), 0)
        callback(ctypes.c_void_p(menu), 0)
        return True

    monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(screen._user32, "EnumWindows", enumerate_windows)

    assert screen.windows_of("acs.exe") == [splash, menu]
    assert screen.the_game_window_handle() == menu, "the interface is in the larger one"


def test_the_game_in_front_through_another_of_its_windows_is_raised(
    monkeypatch,
) -> None:
    """The game is in front, but through a window the menu is not in.

    Asking whether one named window was in front failed on exactly this: the
    game was in front, the program said it could not bring it forward, and it
    gave up before moving the pointer or pressing a key.
    """
    splash = 1234
    menu = 4321
    monkeypatch.setattr(
        screen, "the_program_behind", lambda hwnd: "acs.exe" if hwnd in (splash, menu) else "explorer.exe"
    )
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 12)

    def get_rect(hwnd, out):
        if hwnd == menu:
            out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = 0, 0, 1920, 1080
        else:
            out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = 560, 240, 1360, 840
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(splash), 0)
        callback(ctypes.c_void_p(menu), 0)
        return True

    monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(screen._user32, "EnumWindows", enumerate_windows)

    front = {"window": splash}
    monkeypatch.setattr(screen._user32, "GetForegroundWindow", lambda: front["window"])
    raised: list[int] = []

    def take_the_front(hwnd):
        raised.append(hwnd)
        front["window"] = hwnd
        return 1

    monkeypatch.setattr(screen._user32, "SetForegroundWindow", take_the_front)
    monkeypatch.setattr(screen._user32, "BringWindowToTop", lambda _hwnd: 1)
    monkeypatch.setattr(screen._user32, "IsIconic", lambda _hwnd: False)
    monkeypatch.setattr(screen, "SETTLE_S", 0.0)
    monkeypatch.setattr(screen, "BETWEEN_KEYS_S", 0.0)
    moved: list[tuple[int, int]] = []

    def move(x, y):
        moved.append((x, y))
        return 1

    monkeypatch.setattr(screen._user32, "SetCursorPos", move)
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert raised == [menu], "the window the menu is in is the one raised"
    assert moved == [(screen.CORNER_INSET_PX, screen.CORNER_INSET_PX)], (
        "and the pointer goes to that window's corner, not the splash's"
    )


def test_a_window_that_is_minimised_is_put_back_before_the_key(monkeypatch) -> None:
    """A key aimed at a minimised window is a key the game never sees."""
    _one_window(monkeypatch)
    shown, _raised, _front = _a_window_that_takes_the_key(monkeypatch, minimised=True)
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert shown == [(GAME, 9)], "SW_RESTORE, which is what puts it back"


def test_the_foreground_is_borrowed_when_another_window_has_it(monkeypatch) -> None:
    """A command run from a terminal is not the program in front.

    The system refuses to hand the foreground to a program that is not in
    front, which is the usual case here, so the input state of the window
    that is in front is joined for the length of the call -- and let go of
    afterwards, whatever happens.
    """
    _one_window(monkeypatch)
    _shown, _raised, _front = _a_window_that_takes_the_key(monkeypatch)
    monkeypatch.setattr(
        screen._user32,
        "GetWindowThreadProcessId",
        lambda hwnd, _process: 11 if hwnd == OTHER else 22,
    )
    attached: list[tuple[int, int, bool]] = []
    monkeypatch.setattr(
        screen._user32,
        "AttachThreadInput",
        lambda one, other, on: attached.append((one, other, on)) or 1,
    )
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
    _shown, raised, front = _a_window_that_takes_the_key(monkeypatch)
    front["window"] = GAME
    attached: list[tuple[int, int, bool]] = []
    monkeypatch.setattr(
        screen._user32,
        "AttachThreadInput",
        lambda one, other, on: attached.append((one, other, on)) or 1,
    )
    monkeypatch.setattr(screen._user32, "SendInput", lambda count, _e, _s: count)

    screen.press_drive(looks=1)

    assert not attached
    assert not raised, "the game is already in front, so nothing is raised"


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
    """A key sent with another program in front goes to that program.

    The only key that may be sent is the lone Alt, which is what asks the
    system to let the next request through; it is not a menu key. The down
    arrow and Enter, which would click a button in whatever has the focus,
    are never sent.
    """
    _one_window(monkeypatch)
    _shown, _raised, front = _a_window_that_takes_the_key(monkeypatch)
    keys: list[int] = []

    def refuse(hwnd):
        # The system did not take the request: somebody else stays in front.
        front["window"] = OTHER
        return 0

    def record(count, events, _size):
        keys.append(events[0].union.ki.wVk)
        return count

    monkeypatch.setattr(screen._user32, "SetForegroundWindow", refuse)
    monkeypatch.setattr(screen._user32, "SendInput", record)

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=1)

    assert screen.VK_DOWN not in keys, "the menu is never driven at another program"
    assert screen.VK_RETURN not in keys
    assert keys == [screen.VK_MENU], "the only key is the one that asks for the front"
    assert "could not be brought to the front" in str(error.value)


def test_a_game_that_is_not_up_is_never_sent_a_key(monkeypatch) -> None:
    """No window, no key, no pointer, and a plain reason."""
    sent: list[object] = []

    monkeypatch.setattr(screen, "game_windows", lambda: [])
    monkeypatch.setattr(screen, "_press_key", lambda key: sent.append(key))
    monkeypatch.setattr(
        screen, "_put_the_mouse_in_the_corner", lambda hwnd: sent.append(hwnd)
    )

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(looks=2, look_interval_s=0.0)

    assert not sent, "nothing is sent when there is no window to send it to"
    assert "did not come up" in str(error.value)
    assert "What was open" in str(error.value), (
        "the reason names what was open, so a run can be read"
    )


def test_the_game_is_recognised_by_its_title_when_the_program_cannot_be_asked(
    monkeypatch,
) -> None:
    """A window whose process cannot be asked is still the game's if it says so.

    The title says "Assetto Corsa". Nothing else on this machine has that
    title -- the launcher that once took the game's place says "Content
    Manager" -- so the title is a safe way to tell.
    """
    monkeypatch.setattr(screen, "the_program_behind", lambda _hwnd: "")
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 15)

    def get_text(_hwnd, buffer, _length):
        buffer.value = "Assetto Corsa"
        return 0

    monkeypatch.setattr(screen._user32, "GetWindowTextW", get_text)

    assert screen.is_the_game(1234) is True


def test_the_launcher_is_never_the_game(monkeypatch) -> None:
    """Content Manager says "Content Manager" and is not the game."""
    monkeypatch.setattr(screen, "the_program_behind", lambda _hwnd: "content manager.exe")
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 16)

    def get_text(_hwnd, buffer, _length):
        buffer.value = "Content Manager"
        return 0

    monkeypatch.setattr(screen._user32, "GetWindowTextW", get_text)

    assert screen.is_the_game(1234) is False


def test_a_window_of_the_game_with_no_title_is_still_the_games(monkeypatch) -> None:
    """A window does not have to carry a caption to belong to the game.

    The lookup used to want a title, and a game that was drawing its loading
    window without one was invisible to it.
    """
    monkeypatch.setattr(
        screen, "the_program_behind", lambda _hwnd: "acs.exe"
    )
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 0)

    assert screen.is_the_game(1234) is True
