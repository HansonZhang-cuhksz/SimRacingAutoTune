"""The screen: finding the game's window and driving its menu to Drive.

The one thing Assetto Corsa does not offer a way to ask for is starting a
session. The game waits at its menu for somebody to press Drive, and the
patch, the shared memory and Content Manager all stop short of that button.

How the menu is driven was measured, not assumed, and it took two attempts.
Enter does not start a session on its own: it clicks whichever button the menu
has selected. The buttons sit down the left side, and the one the pointer is
over is the one that is highlighted, so which button Enter would click depends
on where the pointer happens to be.

The sequence that does not depend on that is three steps: put the pointer in
the window's top-left corner, where no button is, so the selection starts the
same every time; press the down arrow once, which selects the first button, and
the first button is Drive; press Enter, which clicks it.

What this module does not do. It does not look at the screen, and it does not
click a place that was worked out from a picture. The menu is driven the way a
person drives it with a keyboard, and the window it is driven in is the one
owned by the game's own program.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

# The types the calls below are made with. A window handle is pointer sized,
# so a call that answers with one has to say so: the default answer is a
# 32-bit integer and would be the wrong handle on a 64-bit screen, which
# reads as a window that cannot be found rather than as a type mistake.
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_user32.GetWindowThreadProcessId.argtypes = (
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
)
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
_user32.AttachThreadInput.restype = wintypes.BOOL
_user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.BringWindowToTop.argtypes = (wintypes.HWND,)
_user32.BringWindowToTop.restype = wintypes.BOOL
_user32.IsIconic.argtypes = (wintypes.HWND,)
_user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
_user32.SetCursorPos.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
)
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

#: The programs that draw the game's interface. The window that belongs to one
#: of these is the one the key belongs to.
#:
#: A window was once found by the name in its title, and Content Manager's
#: title carries the game's name -- so the program took the launcher for the
#: game, decided the game was already running, never started it, and then
#: brought the launcher forward and tried to press Enter there.
GAME_EXECUTABLES = ("acs.exe", "assettocorsa.exe")

#: The title the game's own window carries, without spaces or punctuation.
GAME_TITLE = "assettocorsa"

#: The message that asks a window to close.
WM_CLOSE = 0x0010

#: The programs that are never the game, whatever their titles say.
NOT_THE_GAME = ("content manager.exe",)

#: The right to ask a process what its own program is. Asking is all that is
#: done with it.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

#: The keys the menu is driven with. Enter clicks the selected button, and the
#: down arrow selects the next one, so the two together reach the first
#: button from a known starting place.
VK_RETURN = 0x0D
VK_DOWN = 0x28
#: Alt on its own. Pressed only to tell the operating system that a person is
#: here, which is what lets the next request for the foreground through.
VK_MENU = 0x12
_KEYEVENTF_KEYUP = 0x0002
_INPUT_KEYBOARD = 1

#: How far into the window's top-left corner the pointer is put, in pixels.
#: Far enough in to be inside the window, near enough the corner to be over no
#: button at all.
CORNER_INSET_PX = 2

#: How long to leave between the steps of the sequence, in seconds. The game
#: reads its input once a frame, so a key sent in the same instant as the one
#: before it can arrive in the same frame as it and be read as one press.
BETWEEN_KEYS_S = 0.2

#: How many times the window is looked for before the program says the game
#: is not up. The game can take a moment to open its window after it starts.
LOOKS = 10

#: How long to wait between looks, in seconds.
LOOK_INTERVAL_S = 0.6

#: How long the window is given to come forward before the key is sent. A
#: key aimed at a window that is still settling behind another one is a key
#: the game never sees.
SETTLE_S = 1.0


class ScreenError(RuntimeError):
    """Raised when the game's window cannot be found or handed the key."""


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    )


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    )


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = (
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    )


class _INPUTUNION(ctypes.Union):
    # The union carries all three shapes, because the operating system checks
    # the size of the structure against its own and refuses the call when they
    # disagree. The mouse shape is the largest of them and is what sets that
    # size; only the key shape is ever used.
    _fields_ = (
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    )


class _INPUT(ctypes.Structure):
    _fields_ = (
        ("type", wintypes.DWORD),
        ("union", _INPUTUNION),
    )


def the_program_behind(hwnd: int) -> str:
    """The name of the program that owns a window, or an empty string.

    A window is a window: it says nothing about what drew it. The program that
    owns it does, and that is the question that matters, because Content
    Manager's title carries the game's name and Assetto Corsa's does not have
    to.
    """
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = _kernel32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
    )
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not _kernel32.QueryFullProcessImageNameW(
            handle, 0, buffer, ctypes.byref(size)
        ):
            return ""
        return buffer.value.rsplit("\\", 1)[-1].lower()
    finally:
        _kernel32.CloseHandle(handle)


def title_of(hwnd: int) -> str:
    """The title a window carries, or an empty string."""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def is_the_game(hwnd: int) -> bool:
    """Whether a window belongs to Assetto Corsa.

    Two ways of telling, and both are needed, because each has failed on this
    machine.

    **By the program that owns it.** That is the reliable one in principle, and
    it works: it named `content manager.exe` and `acs.exe` correctly when it
    was read off this screen. But a window whose process cannot be asked
    answers with nothing, and a window with no title was hidden by a filter
    that wanted a title.

    **By the title.** The game's own window says "Assetto Corsa". The launcher
    that once took its place said "Content Manager", which is why the title
    alone is not enough either -- but a title of "assettocorsa" is the game and
    nothing else on this machine has it.
    """
    program = the_program_behind(hwnd)
    if program in GAME_EXECUTABLES:
        return True
    if program in NOT_THE_GAME:
        return False
    title = title_of(hwnd).replace(" ", "").lower()
    return title == GAME_TITLE


def _scan_windows_desktop_tolerant(collector) -> list:
    """Enumerate windows matching a collector callback, checking the current desktop first,
    and falling back to the interactive 'default' desktop when running in an isolated desktop.
    """
    found = collector()
    if found:
        return found
    current_hdesk = _user32.GetThreadDesktop(_kernel32.GetCurrentThreadId())
    hdesk_def = _user32.OpenDesktopW("default", 0, False, 0x01FF)
    if hdesk_def:
        try:
            if _user32.SetThreadDesktop(hdesk_def):
                found = collector()
                if found:
                    return found
        finally:
            if not found and current_hdesk:
                _user32.SetThreadDesktop(current_hdesk)
    return found


def windows_of(program: str) -> list[int]:
    """Every visible window owned by the program of that name."""
    def _scan() -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _lparam):
            if _user32.IsWindowVisible(hwnd) and the_program_behind(hwnd) == program:
                found.append(int(hwnd))
            return True

        _user32.EnumWindows(each, 0)
        return found

    return _scan_windows_desktop_tolerant(_scan)


def game_windows() -> list[int]:
    """Every visible window of Assetto Corsa.

    More than one, while the game is starting: a program can show a small
    window of its own before it draws its interface, and a key sent to the
    small one is a key the menu never sees.
    """
    def _scan() -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _lparam):
            if _user32.IsWindowVisible(hwnd) and is_the_game(hwnd):
                found.append(int(hwnd))
            return True

        _user32.EnumWindows(each, 0)
        return found

    return _scan_windows_desktop_tolerant(_scan)


def visible_windows() -> list[tuple[int, str, str]]:
    """Every visible window on the screen, as handle, title and program.

    This is what a person would look at to see what is open, and it is what
    the tool says when it cannot find the game: the list of what was there.
    """
    def _scan() -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _lparam):
            if _user32.IsWindowVisible(hwnd):
                found.append((int(hwnd), title_of(hwnd), the_program_behind(hwnd)))
            return True

        _user32.EnumWindows(each, 0)
        return found

    return _scan_windows_desktop_tolerant(_scan)


def _area(hwnd: int) -> int:
    """How many pixels a window covers, so the largest can be picked."""
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)


def the_largest(handles: list[int]) -> int:
    """The window among these that the interface is drawn in."""
    return max(handles, key=_area)


def window_handle(program: str) -> int | None:
    """The window owned by the program of that name, as a handle.

    The largest one, because that is the one the interface is in.
    """
    handles = windows_of(program)
    return the_largest(handles) if handles else None


def window_rect(program: str) -> tuple[int, int, int, int] | None:
    """The window owned by the program of that name, as left, top, width,
    height."""
    hwnd = window_handle(program)
    if hwnd is None:
        return None
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (
        rect.left,
        rect.top,
        rect.right - rect.left,
        rect.bottom - rect.top,
    )


def the_game_window_handle() -> int | None:
    """The handle the key belongs to, or None when the game is not up."""
    handles = game_windows()
    return the_largest(handles) if handles else None


def the_game_window() -> tuple[int, int, int, int] | None:
    """The window the key belongs in, as left, top, width, height."""
    hwnd = the_game_window_handle()
    if hwnd is None:
        return None
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (
        rect.left,
        rect.top,
        rect.right - rect.left,
        rect.bottom - rect.top,
    )


def close_the_game_window(timeout_s: float = 30.0) -> bool:
    """Ask the game to close, and say whether it went.

    The game is asked the way a person asks it: the window is sent the close
    message, so the game saves what it saves and leaves as it leaves. It is
    used for the one case where the program started the game itself and the
    game has not opened a session: the session file has to go back to its
    owner, and a game sitting at its menu would read that file the moment
    somebody pressed Drive.
    """
    import time

    handles = game_windows()
    if not handles:
        return True
    for hwnd in handles:
        _user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not game_windows():
            return True
        time.sleep(0.5)
    return not game_windows()


def _raise_one(hwnd: int) -> None:
    """Give one window the foreground, and put it back if it was minimised.

    The operating system refuses to hand the foreground to a program that is
    not itself in front -- which is the usual case here, because the command
    is run from a window somebody else is looking at. The way round it is to
    join the input state of the window that does have the foreground for the
    length of the call, so the request comes from a program the system
    counts as being in front. The join is undone afterwards whatever happens.
    """
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE

    front = _user32.GetForegroundWindow()
    joined = False
    if front and front != hwnd:
        ours = _user32.GetWindowThreadProcessId(front, None)
        theirs = _user32.GetWindowThreadProcessId(hwnd, None)
        if ours and theirs and ours != theirs:
            joined = bool(_user32.AttachThreadInput(ours, theirs, True))
    try:
        _user32.SetForegroundWindow(hwnd)
        _user32.BringWindowToTop(hwnd)
    finally:
        if joined:
            _user32.AttachThreadInput(
                _user32.GetWindowThreadProcessId(front, None),
                _user32.GetWindowThreadProcessId(hwnd, None),
                False,
            )


def bring_the_game_to_the_front() -> None:
    """Put the game's window back in front, and say so when it cannot be.

    The game pauses itself when another window takes the focus, and a paused
    game counts no laps. A stint that is already running has its window
    somewhere behind the program that started it, so this is called when the
    laps stop coming rather than only before the menu is driven.
    """
    handles = game_windows()
    if not handles:
        raise ScreenError("the game's window is not on the screen")
    _bring_the_game_to_the_front(handles)


def _try_to_raise(handles: list[int]) -> int | None:
    """Raise each window in turn, and answer the one that ended up in front."""
    for hwnd in handles:
        _raise_one(hwnd)
        time.sleep(SETTLE_S)
        front = _user32.GetForegroundWindow()
        if front and is_the_game(front):
            return int(front)
    return None


def _bring_the_game_to_the_front(handles: list[int]) -> int:
    """Bring the game to the front, and answer the window that ended up there.

    It is the *program* that has to be in front, not a particular window of
    it. A game shows more than one window while it starts -- a small one of
    its own, then the one its interface is drawn in -- and which of them the
    system puts in front is not ours to choose. Asking whether one named
    window happened to be in front failed on exactly that: the game was in
    front, and the program said it could not bring it forward, so it gave up
    before moving the pointer or pressing anything.

    Every window of the game is tried, largest first, because the largest is
    the one the interface is drawn in. Whatever the system ends up putting in
    front is taken, as long as it belongs to the game.

    If the system refuses every request, a lone Alt press is sent -- the
    smallest input that lifts the refusal -- and the whole list is tried once
    more. If something else is still in front then, the run stops here: the
    only key that has been sent is that Alt, and a menu key aimed at another
    program's window would click a button nobody asked for.
    """
    largest = the_largest(handles)
    front = _user32.GetForegroundWindow()
    if front and is_the_game(front):
        if int(front) == largest:
            # The game is in front through the window the menu is in, so
            # there is nothing to do and nothing to disturb.
            return int(front)
        if _user32.IsIconic(front):
            _user32.ShowWindow(front, 9)

    ordered = [largest] + [other for other in handles if other != largest]
    in_front = _try_to_raise(ordered)
    if in_front is not None:
        return in_front

    # The system can refuse the request outright, and it keeps refusing until
    # it has seen some input.
    _press_key(VK_MENU)
    in_front = _try_to_raise(ordered)
    if in_front is not None:
        return in_front

    raise ScreenError(
        "the game's window could not be brought to the front, so a key would have "
        "gone to whatever window has the focus instead. Click once on the game's "
        "window and run this again"
    )


def _press_key(key: int) -> None:
    """One key press, down and up, the way a person's press is made.

    The two events go into one block, because that is what the operating
    system reads: it is handed a count and the address of the first of them,
    so a second structure kept somewhere else in memory would not be the
    second event.
    """
    events = (_INPUT * 2)()
    events[0].type = _INPUT_KEYBOARD
    events[0].union.ki.wVk = key
    events[0].union.ki.wScan = 0
    events[0].union.ki.dwFlags = 0
    events[1].type = _INPUT_KEYBOARD
    events[1].union.ki.wVk = key
    events[1].union.ki.wScan = 0
    events[1].union.ki.dwFlags = _KEYEVENTF_KEYUP
    sent = _user32.SendInput(
        2, ctypes.cast(events, ctypes.POINTER(_INPUT)), ctypes.sizeof(_INPUT)
    )
    if sent != 2:
        raise ScreenError(
            f"the key {key:#04x} was not delivered: the operating system took {sent} of "
            "the 2 key events, so the game did not see a press"
        )
    time.sleep(BETWEEN_KEYS_S)


def _put_the_mouse_in_the_corner(hwnd: int) -> None:
    """Put the pointer in the window's top-left corner.

    The menu's buttons highlight the one the pointer is over, so which button
    is selected depends on where the pointer happens to be. A place with no
    button on it is what makes the selection the same on every run, and the
    top-left corner of the window is that place: the buttons are down the left
    side and none of them reaches the corner.
    """
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    _user32.SetCursorPos(rect.left + CORNER_INSET_PX, rect.top + CORNER_INSET_PX)
    time.sleep(BETWEEN_KEYS_S)


def press_drive(
    looks: int = LOOKS,
    look_interval_s: float = LOOK_INTERVAL_S,
    on_step=None,
) -> None:
    """Start the session the game is waiting for, from its menu.

    Enter does not start a session on its own: it clicks whichever button the
    menu has selected, and which one that is depends on where the pointer is,
    because the buttons highlight the one the pointer is over. The owner found
    the sequence that does not depend on that at all:

    1. the pointer goes to the window's top-left corner, where there is no
       button, so the selection is the same on every run;
    2. one press of the down arrow selects the first button, which is Drive;
    3. one press of Enter clicks it.

    The game's window is looked for a number of times first, because the game
    can take a moment to open its window after it starts.

    Every step is reported to `on_step`, because a run that stops somewhere in
    here has to say where it stopped: two runs of this failed in different
    places, and each time the only thing to go on was that the mouse had not
    moved.
    """
    handles: list[int] = []
    for look in range(1, looks + 1):
        handles = game_windows()
        if handles:
            if on_step is not None:
                on_step(
                    f"the game has {len(handles)} window(s) open; the interface is "
                    f"in the largest, {the_size(the_largest(handles))}"
                )
            break
        if on_step is not None:
            on_step(f"looking for the game's window ({look} of {looks})")
        time.sleep(look_interval_s)
    if not handles:
        raise ScreenError(
            f"the game's window did not come up in {looks} looks, so there is "
            "no menu to start a session from. What was open: "
            + _what_was_open()
        )
    if on_step is not None:
        on_step("bringing the game to the front")
    front = _bring_the_game_to_the_front(handles)
    if on_step is not None:
        on_step(f"the game is in front, in its window of {the_size(front)}")
    if on_step is not None:
        on_step("putting the pointer in the corner of that window")
    _put_the_mouse_in_the_corner(front)
    if on_step is not None:
        on_step("pressing the down arrow, which selects the first button")
    _press_key(VK_DOWN)
    if on_step is not None:
        on_step("pressing Enter, which clicks it")
    _press_key(VK_RETURN)
    if on_step is not None:
        on_step("the menu has been driven")


def the_size(hwnd: int) -> str:
    """A window's size, as it would be said out loud."""
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return f"{rect.right - rect.left} by {rect.bottom - rect.top} at {rect.left}, {rect.top}"


def _what_was_open() -> str:
    """The windows that were on the screen, for a reason to name."""
    lines = []
    for _hwnd, title, program in visible_windows():
        lines.append(f"{program or 'an unknown program'} -- {title or 'no title'}")
    return "; ".join(lines[:8]) if lines else "nothing was visible"
