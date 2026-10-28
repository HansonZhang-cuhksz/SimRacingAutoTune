"""The screen: reading it, finding a button on it, and clicking it.

The one thing Assetto Corsa does not offer a way to ask for is starting a
session. The game waits at its menu for somebody to press Drive, and the
patch, the shared memory and Content Manager all stop short of that button. So
the program does what a person does: it looks at the screen, finds the button,
and clicks it.

How the button is found. The window is found by the name the game gives itself,
so the program is never clicking on something else on the screen. Inside that
window the button is found by its picture: a small patch of the screen around
the button, captured once, and matched against the screen by how well the
patch's shape agrees with what is there now. The match is judged on the
grayscale picture, so it survives the window being a different size, and the
program refuses to click unless one place agrees clearly and no other place
agrees as well.

The capture is one press of Enter with the mouse over the button. The program
reads where the mouse is, cuts a patch around it, and keeps it. That is done
once, by a person, and every run after that is automatic.

What this module deliberately does not do. It does not move the mouse around
the screen looking for something, and it does not click a place it has not
recognised. A click on the wrong thing is worse than a click that was never
made.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

_user32 = ctypes.windll.user32

#: Where the button's picture is kept. It belongs to the machine the program
#: runs on, because the button is drawn by this game's interface on this
#: screen.
TEMPLATE_PATH = Path(__file__).resolve().parents[3] / "var" / "drive-button.png"

#: The window names the game's interface is found by. The launcher and the
#: game itself both carry the game's name in their title.
WINDOW_NAMES = ("assettocorsa", "content manager")

#: How far the patch reaches around the mouse, in pixels. The button's own
#: picture is a little inside that, and the border around it is what makes the
#: patch a particular shape rather than a rectangle of letters.
PATCH_RADIUS = 90
#: How alike two pictures have to be for the program to be sure it has found
#: the button. Below this the program says it did not find it rather than
#: clicking on a guess.
MATCH_LIMIT = 0.72

#: How far the best place may be from the second best for the program to be
#: sure there is one button and not two. A patch that matches two places
#: equally well is not a patch that found a button.
UNIQUENESS_LIMIT = 1.06

#: How many times the screen is looked at before the program says the game is
#: not showing its menu. The interface can take a moment to draw itself after
#: the window appears.
LOOKS = 10

#: How long to wait between looks, in seconds.
LOOK_INTERVAL_S = 0.6


class ScreenError(RuntimeError):
    """Raised when the screen cannot be read or the button cannot be found."""


class ClickResult:
    """What one click did, so the caller can say what happened."""

    def __init__(self, x: int, y: int, score: float, found_in: int) -> None:
        self.x = x
        self.y = y
        #: How well the button's picture agreed with what was on the screen.
        self.score = score
        #: How many looks it took to find the button.
        self.found_in = found_in


def grab(region: tuple[int, int, int, int] | None = None):
    """A picture of the screen, or of the part of it named by the region.

    The region is left, top, width and height.
    """
    from PIL import ImageGrab

    if region is None:
        return ImageGrab.grab()
    left, top, width, height = region
    return ImageGrab.grab(bbox=(left, top, left + width, top + height))


def window_rect(title_part: str) -> tuple[int, int, int, int] | None:
    """The window whose title carries the given text, as left, top, width, height.

    The game and the launcher report themselves by name, so the window is found
    by that name rather than by where the mouse happens to be. The window that
    answers first is the one that is up.
    """
    found: list[tuple[int, int, int, int]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lparam):
        if _user32.IsWindowVisible(hwnd):
            length = _user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buffer = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(hwnd, buffer, length + 1)
                title = buffer.value.replace(" ", "").lower()
                if title_part.replace(" ", "") in title:
                    rect = wintypes.RECT()
                    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    found.append(
                        (
                            rect.left,
                            rect.top,
                            rect.right - rect.left,
                            rect.bottom - rect.top,
                        )
                    )
        return True

    _user32.EnumWindows(each, 0)
    return found[0] if found else None


def the_game_window() -> tuple[int, int, int, int] | None:
    """The window the click belongs in, or None when it is not up."""
    for name in WINDOW_NAMES:
        rect = window_rect(name)
        if rect is not None:
            return rect
    return None


def cursor_position() -> tuple[int, int]:
    """Where the mouse is on the screen."""
    point = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def capture_template(path: Path = TEMPLATE_PATH) -> Path:
    """Keep a picture of the button, cut from around the mouse.

    The program waits for a press of Enter, and the mouse is expected to be
    over the button when it is pressed. What is kept is the picture of the
    screen around that place, which is what the button is later looked for by.

    The picture is cut out of a picture of the whole screen rather than taken
    as a second grab, so that the two are the same moment of the screen and
    the button's place in the window can be worked out from it.

    The picture is checked against the screen as it is after the capture, and
    how well it agrees is reported: the owner is told whether the program will
    find the button, and not only that the picture was taken.
    """
    print(
        "put the mouse over the middle of the game's Drive button and press Enter; "
        "the picture around it is what the program will look for"
    )
    try:
        input()
    except (EOFError, KeyboardInterrupt) as error:
        raise ScreenError("the capture was cancelled") from error

    x, y = cursor_position()
    whole = grab()
    radius = PATCH_RADIUS
    left = max(0, min(x - radius, whole.width - 1))
    top = max(0, min(y - radius, whole.height - 1))
    right = min(whole.width, left + radius * 2)
    bottom = min(whole.height, top + radius * 2)
    picture = whole.crop((left, top, right, bottom))
    path.parent.mkdir(parents=True, exist_ok=True)
    picture.save(path)

    # The picture is checked against the screen as it is now. The game's menu
    # may have something moving behind the button, and a picture of a moving
    # thing is a picture that will not match later -- so the owner is told
    # what the agreement is rather than only that the capture happened.
    later = grab()
    found = find_template(later, picture)
    if found is None:
        print(
            "  the picture is kept, but it does not agree with the screen as it is "
            "now; the game's menu may have something moving behind the button. The "
            "program will still look for it on every run"
        )
    else:
        print(
            f"  the picture agrees with the screen to {found[2]:.2f}, and it is at "
            f"{found[0]}, {found[1]}; the program will find the button by it"
        )
    return path


def _grayscale(picture):
    import numpy

    return numpy.asarray(picture.convert("L"), dtype="float32")


#: The sizes the button's picture is looked for at, as factors of the size it
#: was taken at. The window may be a different size than the one the picture
#: was taken from -- a different resolution, or the game running in a window
#: rather than across the screen -- and the button is the same button at a
#: different size.
SCALES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8)


def find_template(picture, template, scales=SCALES) -> tuple[int, int, float] | None:
    """Where the template is in the picture, as x, y and how well it agrees.

    The agreement is the normalised correlation of the two grayscale pictures:
    it is one when they are the same picture and near zero when they are not.
    The picture is looked for at several sizes, and the place that agrees best
    is the answer.

    The energy of the picture around each place is taken from a summed table
    of the picture's own squares, so every place is measured exactly rather
    than through an approximation.
    """
    best: tuple[int, int, float] | None = None
    for scale in scales:
        found = _find_one(picture, template, scale)
        if found is not None and (best is None or found[2] > best[2]):
            best = found
    return best


def _find_one(picture, template, scale: float) -> tuple[int, int, float] | None:
    """Where the template is in the picture at one size."""
    import numpy
    from scipy.signal import fftconvolve

    if scale != 1.0:
        width = max(1, int(round(template.width * scale)))
        height = max(1, int(round(template.height * scale)))
        template = template.resize((width, height))

    scene = _grayscale(picture)
    needle = _grayscale(template)
    height, width = needle.shape
    if height > scene.shape[0] or width > scene.shape[1]:
        return None

    correlation = fftconvolve(scene, needle[::-1, ::-1], mode="valid")
    needle_energy = float((needle**2).sum())
    if needle_energy <= 0.0:
        return None

    # The summed table of the picture's own squares, so that the energy of any
    # rectangle of it is a difference of four entries.
    #
    # The squares are kept in double precision. The table reaches the size of
    # the whole screen's brightness squared, and a difference of four numbers
    # that large loses its last digits in single precision -- enough to come
    # out negative, and then the score is a division by nothing at all.
    squares = scene.astype("float64") ** 2
    table = numpy.zeros((scene.shape[0] + 1, scene.shape[1] + 1), dtype="float64")
    table[1:, 1:] = squares.cumsum(axis=0).cumsum(axis=1)
    local = (
        table[height : height + correlation.shape[0], width : width + correlation.shape[1]]
        - table[0 : correlation.shape[0], width : width + correlation.shape[1]]
        - table[height : height + correlation.shape[0], 0 : correlation.shape[1]]
        + table[0 : correlation.shape[0], 0 : correlation.shape[1]]
    )

    # A place with no brightness of its own cannot hold the button, and the
    # score there is a division by nothing. It is marked as no match rather
    # than left to become a large number.
    dark = local < needle_energy * 0.02
    with numpy.errstate(invalid="ignore", divide="ignore"):
        scores = correlation / numpy.sqrt(numpy.maximum(local, 1e-9) * needle_energy)
    scores = numpy.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
    scores[dark] = -1.0

    best = int(numpy.argmax(scores))
    best_y, best_x = divmod(best, scores.shape[1])
    best_score = float(scores[best_y, best_x])

    # The second best place, away from the best one, says whether the match
    # is a single button or a shape that happens to occur twice.
    away = scores.copy()
    half_y = height // 2
    half_x = width // 2
    away[
        max(0, best_y - half_y) : best_y + half_y + 1,
        max(0, best_x - half_x) : best_x + half_x + 1,
    ] = -1.0
    second = float(numpy.max(away))
    if best_score < MATCH_LIMIT or second > best_score / UNIQUENESS_LIMIT:
        return None

    # The template's middle, which is the button's own middle.
    return (
        int(best_x + width // 2),
        int(best_y + height // 2),
        best_score,
    )


def click_at(x: int, y: int) -> None:
    """A click at a place on the screen, the way a person's click is made.

    The mouse is put where the button is, pressed and released, and put back
    where it was, so the program leaves the person's pointer where they had
    it.
    """
    previous = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(previous))
    try:
        _user32.SetCursorPos(x, y)
        _user32.mouse_event(0x0002, 0, 0, 0, 0)  # left button down
        time.sleep(0.05)
        _user32.mouse_event(0x0004, 0, 0, 0, 0)  # left button up
    finally:
        _user32.SetCursorPos(previous.x, previous.y)


def press_drive(
    template_path: Path = TEMPLATE_PATH,
    looks: int = LOOKS,
    look_interval_s: float = LOOK_INTERVAL_S,
    on_look=None,
) -> ClickResult:
    """Find the Drive button on the screen and click it.

    The screen is looked at a number of times, because the interface can take
    a moment to draw itself after the window appears.
    """
    if not template_path.is_file():
        raise ScreenError(
            f"the Drive button's picture is not there: {template_path}. It is taken "
            "once, with `acautotune drive-button --capture`, with the mouse over "
            "the button"
        )
    from PIL import Image

    template = Image.open(template_path)
    for look in range(1, looks + 1):
        window = the_game_window()
        if window is not None:
            picture = grab(window)
            found = find_template(picture, template)
            if found is not None:
                x, y, score = found
                click_at(window[0] + x, window[1] + y)
                return ClickResult(window[0] + x, window[1] + y, score, look)
        if on_look is not None:
            on_look(look)
        time.sleep(look_interval_s)
    raise ScreenError(
        f"the Drive button was not found in {looks} looks at the screen, so the "
        "game is not showing its menu, or its button looks different from the "
        "picture that was taken"
    )
