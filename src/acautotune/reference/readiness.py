"""What stands between the program and a driven, measured lap.

Two things have to be in place before the car drives itself, and both of them
live in the game rather than in this project:

* the app that hands the car to the game's autopilot, which is a Lua app in
  the game's own folder of apps;
* the bridge that writes the telemetry of the session, without which the
  laps cannot be measured.

Neither of them is written by the tool. The tool says what is in place, what
is missing, where the missing thing belongs, and how to confirm that it
took -- and then it refuses to start a stint that would be lost.

The patch's own settings are read as well. They do not stand in the way of
the autopilot, which drives any car, but they decide whether the program can
drive a car *by hand*, which is a different question and is worth answering
in the same place.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..ac.setups import last_setup_path
from ..telemetry.bridge import state as bridge_state
from ..telemetry.bridge_check import BridgeCheck
from ..telemetry.bridge_check import check as check_bridge
from .lua import APP_NAME, APPS_FOLDER, SHIPPED_FOLDER, LuaState
from .lua import state as lua_state
from .settings import Switch, custom_ai, extended_physics


@dataclass(frozen=True)
class Readiness:
    """Everything the tool checks before it asks the car to drive."""

    app: LuaState
    bridge: BridgeCheck
    physics: Switch
    custom_ai: Switch
    bridge_version: str | None = None
    bridge_expected: str | None = None
    setup_file: Path | None = None
    car_id: str | None = None
    telemetry_folder: Path | None = None
    telemetry_writable: bool = True
    #: Whether the program can press the Drive button by itself, and where the
    #: picture of the button is. The game offers no way to ask for a session
    #: from outside, so the button is found on the screen and clicked, and the
    #: picture it is found by is taken once by a person.
    drive_button: Path | None = None
    #: The name of the zip that carries the build the tool was written
    #: against, so that the reason names the file and not the folder.
    bridge_zip_name: str = ""

    @property
    def reasons(self) -> tuple[str, ...]:
        """What is missing, each with the place it belongs and the way to confirm it."""
        found: list[str] = []

        if self.app.moved_aside:
            found.append(
                f"the app that hands the car to the game's autopilot was moved aside by "
                f"the patch, which is what the patch does with an app that has stopped "
                f"the game; copy {SHIPPED_FOLDER} to {APPS_FOLDER / APP_NAME} to put it "
                f"back, and `acautotune telemetry` says so once it is there"
            )
        elif self.app.installed is None:
            found.append(
                f"the app that hands the car to the game's autopilot is not installed in "
                f"the game; copy {SHIPPED_FOLDER} to {APPS_FOLDER / APP_NAME}, and "
                f"`acautotune telemetry` says so once it is there"
            )
        elif not self.app.current:
            found.append(
                f"the app that hands the car to the game's autopilot in the game is "
                f"{self.app.installed or 'older than 1.0'}, and the project ships "
                f"{self.app.expected}; the one in the game is the one that runs"
            )

        if not self.bridge.ok:
            found.append(
                f"the telemetry bridge in the game does not work: {self.bridge.detail}; "
                f"the laps would be lost, so the bridge has to be installed and working "
                f"before the car drives"
            )
        elif self.bridge_version != self.bridge_expected:
            found.append(
                f"the telemetry bridge in the game is {self.bridge_version or 'older than 0.2.0'} "
                f"and the tool was written against {self.bridge_expected}; a log from that "
                f"build does not say whose car it was, so it cannot be checked against the "
                f"car it is read against. Install {self.bridge_zip_name} from the "
                f"project's own dist folder by dragging it onto Content Manager"
            )

        # The two things in the owner's own folders that the stint would be
        # lost without. Both are checked here for the same reason the bridge
        # is: a stint that cannot be measured is a stint wasted, and the
        # driver is the one who pays for it.
        if not self.telemetry_writable and self.telemetry_folder is not None:
            found.append(
                f"the folder the telemetry is written into cannot be written: "
                f"{self.telemetry_folder}; the laps of the stint would be lost, so the "
                f"folder has to be writable before the car drives"
            )

        if self.car_id is not None and self.setup_file is None:
            found.append(
                f"{self.car_id} has no setup the game keeps, so there is nothing for the "
                f"loop to change; save a setup in the game for this car once, and "
                f"`acautotune setups --car {self.car_id} --track generic` says so once "
                f"it is there"
            )

        # The button the program presses to start a session. Without its
        # picture the program can wait for a person to press it, but it cannot
        # start a stint by itself, and the stint is the whole point.
        if self.drive_button is None:
            found.append(
                "the picture of the game's Drive button has not been taken, so the "
                "program cannot press it and start a session by itself; put the mouse "
                "over the button at the game's menu and run "
                "`acautotune drive-button --capture`, which is one press of Enter and "
                "is done once"
            )

        return tuple(found)

    @property
    def ready(self) -> bool:
        """Whether a stint would not be lost before it began."""
        return not self.reasons

    @property
    def description(self) -> str:
        """One line saying whether the car can be driven."""
        if self.ready:
            return "the car can drive itself and the laps will be measured"
        return "; ".join(self.reasons)

    def notes(self) -> tuple[str, ...]:
        """What is in force that the driver may want to know about."""
        lines = [self.physics.description, self.custom_ai.description]
        if not self.physics.value:
            lines.append(
                "the patch's own physics is off for every car, so the channels it "
                "would read the downforce and the suspension forces from read zero; the "
                "car's behaviour with the patch's own physics on is not the behaviour "
                "the atlas's priors were measured on, and turning it on is the owner's "
                "decision"
            )
            lines.append(
                "a car that is not marked for the patch's own physics cannot be driven "
                "by the program by hand; the game's autopilot drives any car"
            )
        if self.drive_button is not None:
            lines.append(
                "the program presses the game's Drive button by itself, so a stint "
                "needs nobody at the keyboard"
            )
        return tuple(lines)


def readiness(
    install_root: Path,
    documents_root: Path,
    car_id: str | None = None,
    telemetry_folder: Path | None = None,
) -> Readiness:
    """Read everything the tool needs to know before it starts a stint.

    `car_id` and `telemetry_folder` are optional because the app and the
    bridge can be checked without knowing which car is about to drive. When
    they are given, the two things in the owner's own folders are checked as
    well: the setup the loop will change, and the folder the laps are written
    into.
    """
    versions = bridge_state(install_root)
    from .screen import TEMPLATE_PATH

    return Readiness(
        app=lua_state(install_root),
        bridge=check_bridge(install_root),
        physics=extended_physics(install_root, documents_root),
        custom_ai=custom_ai(install_root, documents_root),
        bridge_version=versions.installed,
        bridge_expected=versions.expected,
        setup_file=last_setup_path(documents_root / "setups", car_id) if car_id else None,
        car_id=car_id,
        telemetry_folder=telemetry_folder,
        telemetry_writable=(
            True if telemetry_folder is None else _can_write(telemetry_folder)
        ),
        drive_button=TEMPLATE_PATH if TEMPLATE_PATH.is_file() else None,
        bridge_zip_name=(
            f"ac-telemetry-{versions.expected}.zip" if versions.expected else ""
        ),
    )


def _can_write(folder: Path) -> bool:
    """Whether a file can actually be written into a folder.

    A folder that is missing is created first, because the bridge creates the
    one it writes into and a missing folder is not the failure this is
    looking for. The probe is written and removed in the same call: asking
    the operating system for permission is not the same question as writing
    a file, and the answer that matters is the one the write gives.
    """
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False
