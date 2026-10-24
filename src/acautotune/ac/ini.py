"""A strict INI reader for the files Assetto Corsa ships.

The game's INI files are not quite what `configparser` expects, and the
differences matter:

* section names repeat, and the repeats are meaningful -- `tyres.ini` has
  `[FRONT]` for the default compound and `[FRONT_1]` for the next one, and
  treating them as one section would read a pressure off the wrong tyre.
* values carry trailing tabs and spaces
* comment blocks are written as lines of slashes as well as semicolons
* keys are compared case-insensitively by the game

So this reader keeps sections in order, keeps duplicates apart, and returns a
lookup that is case-insensitive on the keys within a section.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class IniSection:
    """One section of an INI file."""

    name: str
    values: dict[str, str] = field(default_factory=dict)

    def get(self, key: str, default: str | None = None) -> str | None:
        """Case-insensitive key lookup."""
        return self.values.get(key.upper(), default)

    def get_float(self, key: str, default: float | None = None) -> float | None:
        raw = self.get(key)
        if raw is None:
            return default
        try:
            return float(raw.strip())
        except ValueError:
            return default

    def get_int(self, key: str, default: int | None = None) -> int | None:
        raw = self.get(key)
        if raw is None:
            return default
        try:
            return int(float(raw.strip()))
        except ValueError:
            return default


def read_ini(text: str) -> tuple[IniSection, ...]:
    """Parse INI text into its sections, in the order they appear.

    Keys outside any section are ignored rather than raising: the game's
    files occasionally have a stray line at the top.
    """
    sections: list[IniSection] = []
    current: IniSection | None = None

    for raw_line in text.splitlines():
        # A semicolon starts a comment anywhere on the line, not just at the
        # start of one. The game's files lean on that heavily:
        # `PRESSURE_IDEAL=26   ;Ideal pressure for grip`. Taking the value
        # with the comment attached makes it unparseable as a number, which
        # is how a car's own ideal pressure quietly disappears.
        line = raw_line.split(";", 1)[0].strip()
        if not line or line.startswith("/") or line.startswith("#"):
            continue

        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            current = IniSection(name=name)
            sections.append(current)
            continue

        if current is None or "=" not in line:
            continue

        key, _, value = line.partition("=")
        current.values[key.strip().upper()] = value.strip()

    return tuple(sections)


def find_section(sections: tuple[IniSection, ...], name: str) -> IniSection | None:
    """The first section with this exact name, matched case-insensitively.

    Exact matching is deliberate: in `tyres.ini` the section `[FRONT]` holds
    the default compound and `[FRONT_1]` holds another one, and reading the
    wrong one would put a tyre's pressure on the wrong axle.
    """
    wanted = name.upper()
    for section in sections:
        if section.name.upper() == wanted:
            return section
    return None
