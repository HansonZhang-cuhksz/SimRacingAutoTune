"""Reading Assetto Corsa's packed car data archive (`data.acd`).

Almost every car ships its physics in one obfuscated archive rather than as
loose `.ini` files: 180 of the 182 cars on the reference install have no
`data/` directory at all. So the archive has to be readable or the tool can
only describe two cars out of the whole game.

The container is a flat sequence of entries -- a name length, the name, a
payload length, and the payload -- where each payload byte is stored in the
low eight bits of a little-endian `u32`, shifted by a key. The key is derived
from the car's *folder name*, which is also what binds an archive to its car:
renaming a car folder makes the game unable to read its own car, and it makes
the archive undecodable.

The key derivation reproduces eight arithmetic passes over the folder name.
Two of them divide, and the game's C truncates towards zero where Python
floors, so the division and remainder helpers below implement truncation
explicitly. Getting this wrong yields noise rather than an error, which is
why every decoded file is sanity-checked by the caller.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

# The container version this module understands.
ACD_VERSION = 7


class AcdError(RuntimeError):
    """Raised when an archive cannot be read."""


def _trunc_div(numerator: int, denominator: int) -> int:
    """Integer division truncated towards zero, as C and Rust do."""
    quotient = abs(numerator) // abs(denominator)
    return quotient if numerator >= 0 else -quotient


def _trunc_rem(numerator: int, denominator: int) -> int:
    """Remainder whose sign follows the dividend, as C and Rust do."""
    remainder = abs(numerator) % abs(denominator)
    return remainder if numerator >= 0 else -remainder


def packing_key(folder_name: str) -> str:
    """Derive the archive key from the car's folder name.

    Eight passes over the name, each masked to a byte and printed as a decimal
    number, joined with hyphens. The result is the game's own scheme; it is
    not a secret, and reproducing it exactly matters because a key one digit
    out decrypts an archive into noise that looks like text.
    """
    chars = [ord(c) for c in folder_name]
    count = len(chars)
    if count == 0:
        raise AcdError("cannot derive a key from an empty folder name")

    def at(index: int) -> int:
        return chars[index]

    one = sum(chars) & 0xFF

    two = 0
    index = 0
    while index + 1 < count:
        two = (two * at(index)) & 0xFFFFFFFFFFFFFFFF
        index += 1
        two = (two - at(index)) & 0xFFFFFFFFFFFFFFFF
        index += 1
    two &= 0xFF

    three = 0
    index = 1
    while index + 3 < count:
        three *= at(index)
        index += 1
        three = _trunc_div(three, at(index) + 0x1B)
        index -= 2
        three += -0x1B - at(index)
        index += 4
    three &= 0xFF

    four = 0x1683
    for char in chars[1:]:
        four -= char
    four &= 0xFF

    five = 0x42
    index = 1
    while index + 4 < count:
        scaled = (five * (at(index) + 0xF)) & 0xFFFFFFFFFFFFFFFF
        five = ((at(index - 1) + 0xF) * scaled + 0x16) & 0xFFFFFFFFFFFFFFFF
        index += 4
    five &= 0xFF

    six = 0x65
    index = 0
    while index + 2 < count:
        six -= at(index)
        index += 2
    six &= 0xFF

    seven = 0xAB
    index = 0
    while index + 2 < count:
        seven = _trunc_rem(seven, at(index))
        index += 2
    seven &= 0xFF

    eight = 0xAB
    index = 0
    while index + 1 < count:
        eight = _trunc_div(eight, at(index))
        index += 1
        eight += at(index)
    eight &= 0xFF

    return f"{one}-{two}-{three}-{four}-{five}-{six}-{seven}-{eight}"


@dataclass(frozen=True)
class AcdEntry:
    """One file inside the archive."""

    name: str
    offset: int
    length: int


class AcdArchive:
    """A packed `data.acd`, readable once the car's folder name gives the key."""

    def __init__(self, data: bytes, key: str) -> None:
        self._data = data
        self._key = [ord(c) for c in key]
        self._entries: list[AcdEntry] | None = None

    @classmethod
    def from_file(cls, path: Path, folder_name: str) -> "AcdArchive":
        """Open an archive using the key derived from the car's folder name."""
        try:
            data = path.read_bytes()
        except OSError as error:
            raise AcdError(f"cannot read {path}: {error}") from error
        return cls(data, packing_key(folder_name))

    def _u32(self, offset: int) -> int:
        if offset + 4 > len(self._data):
            raise AcdError("archive ended while reading a length")
        return struct.unpack_from("<I", self._data, offset)[0]

    def _header_end(self) -> int:
        """Skip the optional archive header."""
        if len(self._data) < 4:
            return 0
        first = struct.unpack_from("<i", self._data, 0)[0]
        if first != -1111:
            return 0
        offset = 4
        version = self._u32(offset)
        offset += 4
        if version == 1:
            offset += 8
        return offset

    def entries(self) -> tuple[AcdEntry, ...]:
        """Every file in the archive, in stored order.

        Bodies are skipped rather than decrypted, so listing the contents of a
        large archive costs reads and no arithmetic.
        """
        if self._entries is not None:
            return tuple(self._entries)

        offset = self._header_end()
        found: list[AcdEntry] = []
        while offset < len(self._data):
            name_length = self._u32(offset)
            offset += 4
            if name_length == 0 or name_length > 255:
                break
            name = self._data[offset : offset + name_length].decode("utf-8", "replace")
            offset += name_length
            size = self._u32(offset)
            offset += 4
            body_length = size * 4
            if offset + body_length > len(self._data):
                break
            found.append(AcdEntry(name=name, offset=offset, length=body_length))
            offset += body_length

        self._entries = found
        return tuple(found)

    def names(self) -> tuple[str, ...]:
        return tuple(entry.name for entry in self.entries())

    def read(self, name: str) -> bytes | None:
        """Decrypt one file out of the archive, or None when it is absent."""
        wanted = name.lower()
        for entry in self.entries():
            if entry.name.lower() != wanted:
                continue
            body = self._data[entry.offset : entry.offset + entry.length]
            key_length = len(self._key)
            out = bytearray()
            for index in range(entry.length // 4):
                raw = struct.unpack_from("<I", body, index * 4)[0]
                out.append((raw - self._key[index % key_length]) & 0xFF)
            return bytes(out)
        return None

    def read_text(self, name: str) -> str | None:
        """Read one file and decode it as UTF-8 text, or None."""
        payload = self.read(name)
        if payload is None:
            return None
        try:
            return payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise AcdError(
                f"{name} did not decode as UTF-8; the key is probably wrong ({error})"
            ) from error
