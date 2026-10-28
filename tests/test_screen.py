"""Finding the Drive button on the screen, and clicking it.

The game waits at its menu for a press of Drive, and the owner asked the
program to press it. What is stood in for: the screen and the mouse. What is
real: the matching, which is the part that decides whether a click lands on
the button or on nothing, and it is tested against a picture with the word
drawn on it, matched the same way a button's picture would be.

The window is not on this machine's screen during the tests, so the pictures
are made here rather than taken from the screen. They are pictures of the same
kind of thing: a dark button with a word on it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.reference import screen

ROOT = Path(__file__).resolve().parents[1]


def _button_picture(text: str = "DRIVE", size=(180, 60)):
    """A picture of a button with a word on it, as the interface draws one."""
    from PIL import Image, ImageDraw, ImageFont

    picture = Image.new("RGB", size, (20, 20, 24))
    draw = ImageDraw.Draw(picture)
    font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 28)
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(
        ((size[0] - (box[2] - box[0])) / 2, (size[1] - (box[3] - box[1])) / 2 - 2),
        text,
        font=font,
        fill=(235, 235, 235),
    )
    return picture


def _scene_with_a_button_at(where: tuple[int, int]):
    """A picture of a window with a button in it, at the given place."""
    from PIL import Image

    scene = Image.new("RGB", (800, 400), (12, 12, 16))
    scene.paste(_button_picture(), where)
    return scene


def test_the_button_is_found_where_it_is() -> None:
    """The picture of the button is found in a picture that holds it."""
    scene = _scene_with_a_button_at((300, 120))
    template = _button_picture()

    found = screen.find_template(scene, template)

    assert found is not None
    x, y, score = found
    assert (x, y) == (300 + 90, 120 + 30)
    assert score > 0.9


def test_a_button_that_is_not_there_is_not_found() -> None:
    """A picture without the button in it does not produce a place."""
    from PIL import Image

    scene = Image.new("RGB", (800, 400), (12, 12, 16))
    template = _button_picture()

    assert screen.find_template(scene, template) is None

def test_a_different_word_is_not_the_button() -> None:
    """The picture of another word is not found in this one.

    The menu carries several words, and the program has to pick one of them.
    """
    scene = _scene_with_a_button_at((300, 120))
    template = _button_picture("SETUP")

    assert screen.find_template(scene, template) is None


def test_the_button_is_found_in_a_window_of_another_size() -> None:
    """The window's size does not have to be the one the picture was taken in.

    The picture is looked for at several sizes, which is what lets the program
    find the button after the window has been resized.
    """
    scene = _scene_with_a_button_at((300, 120))
    small = scene.resize((400, 200))
    template = _button_picture()

    found = screen.find_template(small, template)

    assert found is not None
    x, y, _score = found
    # The scene was half as wide, so the button's middle is at half the place.
    assert abs(x - (300 + 90) // 2) <= 6
    assert abs(y - (120 + 30) // 2) <= 6


def test_the_middle_of_the_button_is_where_the_click_goes() -> None:
    """The click lands on the button, not on its edge."""
    scene = _scene_with_a_button_at((300, 120))
    template = _button_picture()

    found = screen.find_template(scene, template)

    assert found is not None
    x, y, _score = found
    assert (x, y) == (390, 150)


def test_the_window_is_found_by_the_name_the_game_gives_itself(monkeypatch) -> None:
    """The window is found by name, so the click is never on another program."""
    import ctypes

    def fake_enum(callback, _lparam):
        handle = ctypes.c_void_p(1234)

        def is_visible(_hwnd):
            return True

        def text_length(_hwnd):
            return 20

        def get_text(_hwnd, buffer, _length):
            buffer.value = "Assetto Corsa"
            return 0

        def get_rect(_hwnd, rect):
            # The argument arrives as a by-reference pointer; the structure it
            # points at is what the window's rectangle is written into.
            rect._obj.left = 100
            rect._obj.top = 50
            rect._obj.right = 900
            rect._obj.bottom = 650
            return 0

        monkeypatch.setattr(screen._user32, "IsWindowVisible", is_visible)
        monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", text_length)
        monkeypatch.setattr(screen._user32, "GetWindowTextW", get_text)
        monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
        callback(handle, 0)
        return True

    monkeypatch.setattr(screen._user32, "EnumWindows", fake_enum)

    rect = screen.the_game_window()

    assert rect == (100, 50, 800, 600)


def test_a_click_is_made_and_the_mouse_is_put_back(monkeypatch) -> None:
    """The click is made where it was asked for, and the pointer is left alone."""
    calls: list[tuple[str, tuple[int, ...]]] = []

    def fake_get_cursor(out):
        out._obj.x = 5
        out._obj.y = 7

    def fake_set_cursor(x, y):
        calls.append(("move", (x, y)))

    def fake_mouse_event(flags, _dx, _dy, _data, _extra):
        calls.append(("button", (flags,)))

    monkeypatch.setattr(screen._user32, "GetCursorPos", fake_get_cursor)
    monkeypatch.setattr(screen._user32, "SetCursorPos", fake_set_cursor)
    monkeypatch.setattr(screen._user32, "mouse_event", fake_mouse_event)

    screen.click_at(400, 300)

    moves = [call for call in calls if call[0] == "move"]
    buttons = [call for call in calls if call[0] == "button"]
    assert moves[0] == ("move", (400, 300)), "the mouse goes to the button"
    assert moves[-1] == ("move", (5, 7)), "and comes back to where it was"
    assert [call[1][0] for call in buttons] == [0x0002, 0x0004], "pressed and released"


def test_the_button_is_clicked_when_the_picture_agrees(monkeypatch, tmp_path: Path) -> None:
    """The whole path: read the screen, find the button, click it."""
    scene = _scene_with_a_button_at((60, 40))
    template = _button_picture()
    template_path = tmp_path / "drive.png"
    template.save(template_path)

    clicked: list[tuple[int, int]] = []

    monkeypatch.setattr(screen, "the_game_window", lambda: (100, 200, 800, 400))
    monkeypatch.setattr(screen, "grab", lambda region=None: scene)
    monkeypatch.setattr(screen, "click_at", lambda x, y: clicked.append((x, y)))

    result = screen.press_drive(template_path=template_path, looks=2)

    assert clicked == [(100 + 150, 200 + 70)]
    assert result.found_in == 1
    assert result.score > 0.9


def test_nothing_is_clicked_when_the_button_is_not_there(
    monkeypatch, tmp_path: Path
) -> None:
    """No picture of the button, no click, and a plain reason."""
    from PIL import Image

    template_path = tmp_path / "drive.png"
    _button_picture().save(template_path)
    clicked: list[tuple[int, int]] = []

    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 400))
    monkeypatch.setattr(screen, "grab", lambda region=None: Image.new("RGB", (800, 400)))
    monkeypatch.setattr(screen, "click_at", lambda x, y: clicked.append((x, y)))

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(template_path=template_path, looks=2, look_interval_s=0.0)

    assert not clicked
    assert "was not found" in str(error.value)


def test_the_capture_keeps_a_picture_and_says_how_well_it_agrees(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    """The capture checks its own work and reports it."""
    scene = _scene_with_a_button_at((300, 120))
    target = tmp_path / "drive.png"

    monkeypatch.setattr(screen, "cursor_position", lambda: (390, 150))
    monkeypatch.setattr(screen, "grab", lambda region=None: scene)
    monkeypatch.setattr("builtins.input", lambda: "")

    path = screen.capture_template(target)

    assert path == target
    assert target.is_file()
    printed = capsys.readouterr().out
    assert "agrees with the screen" in printed


def test_a_capture_that_does_not_agree_is_said_so(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    """A picture of something that moves is a picture that will not match later."""
    from PIL import Image

    target = tmp_path / "drive.png"

    monkeypatch.setattr(screen, "cursor_position", lambda: (390, 150))
    monkeypatch.setattr(screen, "grab", lambda region=None: Image.new("RGB", (800, 400)))
    monkeypatch.setattr("builtins.input", lambda: "")

    screen.capture_template(target)

    printed = capsys.readouterr().out
    assert "does not agree with the screen" in printed


def test_the_reason_says_how_to_take_the_picture(tmp_path: Path) -> None:
    """Without the picture, the reason says what to do about it."""
    missing = tmp_path / "not-there.png"

    with pytest.raises(screen.ScreenError) as error:
        screen.press_drive(template_path=missing)

    assert "drive-button --capture" in str(error.value)


def test_the_score_is_never_more_than_one() -> None:
    """The agreement is a correlation, and a correlation is between minus one
    and one.

    A picture with a black part in it is where this goes wrong: the energy of
    the black part is nothing, and dividing by nothing gives a large number
    that looks like a very good match. The black part must not produce one.
    """
    from PIL import Image

    scene = Image.new("RGB", (800, 400), (12, 12, 16))
    scene.paste(_button_picture(), (300, 120))
    # A black rectangle with nothing in it.
    scene.paste(Image.new("RGB", (120, 120), (0, 0, 0)), (620, 240))
    template = _button_picture()

    found = screen.find_template(scene, template)

    assert found is not None
    assert -1.0001 <= found[2] <= 1.0001, f"the score was {found[2]}"
    assert (found[0], found[1]) == (390, 150)


def test_a_black_picture_is_not_a_match() -> None:
    """A picture with nothing in it is not a place where the button is."""
    from PIL import Image

    scene = Image.new("RGB", (800, 400), (0, 0, 0))
    template = _button_picture()

    assert screen.find_template(scene, template) is None


def test_the_wait_presses_drive_when_the_session_does_not_come(
    monkeypatch, capsys
) -> None:
    """The program presses Drive rather than waiting for a person to.

    The wait is given a short while first, and the button is pressed only when
    the session has not started on its own.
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
        return screen.ClickResult(400, 300, 0.91, 1)

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    assert pressed == ["pressed"]
    assert waits == [cli.PRESS_DRIVE_AFTER_S, 120.0]
    printed = capsys.readouterr().out
    assert "pressed Drive at 400, 300" in printed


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
        return screen.ClickResult(400, 300, 0.91, 1)

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    assert not pressed
    assert "pressed Drive" not in capsys.readouterr().out


def test_a_game_that_is_not_running_is_said_so(monkeypatch, capsys) -> None:
    """A game that is not up has no Drive button to press, and that is said."""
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


def test_a_game_that_is_not_showing_its_menu_is_not_a_fault(
    monkeypatch, capsys
) -> None:
    """The program says what it saw and keeps waiting."""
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
        raise screen.ScreenError("the Drive button was not found in 10 looks")

    monkeypatch.setattr("acautotune.reference.screen.press_drive", fake_press)

    state = cli._wait_for_the_session(fake_wait, None, 120.0)

    assert state == "the car's state"
    printed = capsys.readouterr().out
    assert "was not found" in printed
