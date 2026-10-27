"""The patch's own settings, as they stand on this machine.

The patch reads its settings from two places: the files in the game's own
`extension/config` folder, and the copies in the user's own `cfg/extension`
folder. A key the user has declared wins over the one the game ships with,
so a setting is changed by editing the user's copy.

Two of those settings decide what the patch can do with a car:

* `EXTENDED_PHYSICS` in `[PHYSICS_EXPERIMENTS]` of `general.ini` says that
  the patch runs its own physics for every car and track. It is off by
  default, so a car keeps the game's own physics unless its own data asks for
  the patch's. The patch's custom-AI interface and its control override are
  read by the patch's physics, so a car without it is a car the program
  cannot drive by hand.
* `ENABLED` in `[CUSTOM_AI]` of `new_behaviour.ini` says that the custom-AI
  interface is there at all.

The car's own data says which physics it runs: a car whose `car.ini`
declares a version beginning with `extended-` carries the patch's own physics
in its data, and such a car runs it whatever the switch says.

Nothing here writes to the game or to the user's folder. The module reads,
and says where a setting is changed and how to confirm that it took.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..ac.ini import find_section, read_ini

#: Where the patch keeps the settings it ships with.
CONFIG_FOLDER = Path("extension") / "config"

#: Where the user's own copies of those settings live.
OVERRIDE_FOLDER = Path("cfg") / "extension"

#: The file that holds the physics experiments, and the switch among them.
GENERAL_FILE = "general.ini"
PHYSICS_SECTION = "PHYSICS_EXPERIMENTS"
EXTENDED_PHYSICS_KEY = "EXTENDED_PHYSICS"

#: The file that holds the custom-AI switch.
BEHAVIOUR_FILE = "new_behaviour.ini"
CUSTOM_AI_SECTION = "CUSTOM_AI"
CUSTOM_AI_KEY = "ENABLED"

#: The prefix a car's own data version carries when the car runs the patch's
#: own physics.
EXTENDED_VERSION_PREFIX = "extended-"


@dataclass(frozen=True)
class Switch:
    """One setting, and where it is declared."""

    name: str
    value: bool
    source: Path
    override: Path

    @property
    def declared_by_user(self) -> bool:
        """Whether the value in force is the one the user declared."""
        return self.source == self.override

    @property
    def description(self) -> str:
        """One line saying what is in force and where it was declared."""
        where = "the user's copy" if self.declared_by_user else "the game's own copy"
        state = "on" if self.value else "off"
        return f"{self.name} is {state}, set in {where} ({self.source})"

    @property
    def step(self) -> str:
        """Where the setting is changed, for the person who has to change it."""
        return f"change it in {self.override}"


def _read_switch(
    install_root: Path,
    documents_root: Path,
    filename: str,
    section: str,
    key: str,
    name: str,
) -> Switch:
    """One setting, read from the game's copy and then the user's copy.

    The user's copy wins where it declares the key, and the game's copy is
    the value in force everywhere else.
    """
    game_copy = install_root / CONFIG_FOLDER / filename
    user_copy = documents_root / OVERRIDE_FOLDER / filename

    value: bool | None = None
    source = game_copy
    for path in (game_copy, user_copy):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = find_section(read_ini(text), section)
        if found is None:
            continue
        raw = found.get(key)
        if raw is None:
            continue
        value = raw.strip() not in ("", "0", "false", "False", "FALSE")
        source = path

    if value is None:
        # Neither copy declares it. The patch's own default for a switch it
        # ships is off, and the game writes its own copy when the user has
        # none, so the game's file is where the value is read from.
        value = False
        source = game_copy

    return Switch(name=name, value=value, source=source, override=user_copy)


def extended_physics(install_root: Path, documents_root: Path) -> Switch:
    """Whether the patch runs its own physics for every car and track."""
    return _read_switch(
        install_root,
        documents_root,
        GENERAL_FILE,
        PHYSICS_SECTION,
        EXTENDED_PHYSICS_KEY,
        "the patch's own physics for every car",
    )


def custom_ai(install_root: Path, documents_root: Path) -> Switch:
    """Whether the patch's custom-AI interface is there at all."""
    return _read_switch(
        install_root,
        documents_root,
        BEHAVIOUR_FILE,
        CUSTOM_AI_SECTION,
        CUSTOM_AI_KEY,
        "the patch's custom-AI interface",
    )


def car_runs_patch_physics(version: str | None) -> bool:
    """Whether a car carries the patch's own physics in its own data.

    The car's own `car.ini` declares a version, and a version beginning with
    `extended-` is the patch's own format. Such a car runs the patch's
    physics whatever the global switch says, because the data it carries is
    the patch's.
    """
    if not version:
        return False
    return version.strip().lower().startswith(EXTENDED_VERSION_PREFIX)
