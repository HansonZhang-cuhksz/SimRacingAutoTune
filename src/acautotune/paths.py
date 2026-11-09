"""Locating Assetto Corsa, the user's data folder, and Content Manager.

Nothing here is hardcoded to one machine. Assetto Corsa is installed by Steam
into a library folder, and the game's own data lives in the user's *Documents*
folder -- which on a machine with OneDrive redirection is neither called
"Documents" nor found under the profile directory. On the reference machine it
is `OneDrive/ãƒ‰ã‚­ãƒ¥ãƒ¡ãƒ³ãƒˆ/Assetto Corsa`, because Windows localises the
redirected folder name. So the folder is discovered through the Windows known
folder API first, which returns the redirected path whatever it is called, and
only then by scanning.

Nothing in this module writes to any of these paths.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    import ctypes
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]
except Exception:
    ctypes = None  # type: ignore[assignment]
    wintypes = None  # type: ignore[assignment]
    _GUID = None  # type: ignore[assignment]

# The game and the data folder are not called the same thing. The Steam
# install folder is `assettocorsa` with no space; the folder the game keeps
# its own data in is `Assetto Corsa` with one. Getting these the wrong way
# round finds neither.
INSTALL_FOLDER = "assettocorsa"
DATA_FOLDER = "Assetto Corsa"
GAME_FOLDER = DATA_FOLDER
CM_EXE_NAME = "Content Manager.exe"

# Environment overrides, checked before anything is searched.
ENV_INSTALL = "ACAUTOTUNE_AC_INSTALL"
ENV_DOCUMENTS = "ACAUTOTUNE_AC_DOCUMENTS"
ENV_CONTENT_MANAGER = "ACAUTOTUNE_CONTENT_MANAGER"

# Known Steam library roots, tried in order before any disk-wide search.
_STEAM_ROOTS = (
    Path("C:/Program Files (x86)/Steam"),
    Path("C:/Program Files/Steam"),
    Path("D:/Program Files (x86)/Steam"),
    Path("D:/Program Files/Steam"),
)


class PathsError(RuntimeError):
    """Raised when a required location cannot be found."""


def app_root() -> Path:
    """Return the repository or portable application root folder."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def telemetry_root(install_root: Path | None = None) -> Path:
    """The directory where the in-game telemetry bridge writes session logs.

    The bridge writes to the output folder configured in its config.ini beside
    the app in Assetto Corsa (or DEFAULT_OUTPUT_DIR if not configured).
    If that configured folder exists or can be created, that is the authoritative
    folder where the game's bridge will write telemetry logs and look for channel
    files (controls.txt, setup.txt, drive.txt).

    If the game install is not available or config.ini is absent, the project's
    local var/telemetry folder is checked next, followed by the user's
    AppData/Local/ACAutoTune/telemetry folder.
    """
    if install_root is None:
        try:
            install_root = find_install_root()
        except Exception:
            install_root = None

    if install_root is not None:
        cfg = install_root / "apps" / "python" / "actelemetry" / "config.ini"
        if cfg.is_file():
            try:
                for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.split(";")[0].split("#")[0].strip()
                    if not line or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    if key.strip().lower() == "output_dir":
                        target_str = value.strip().strip('"').strip("'")
                        if target_str:
                            target = Path(target_str)
                            try:
                                target.mkdir(parents=True, exist_ok=True)
                                if target.is_dir():
                                    return target
                            except OSError:
                                pass
            except Exception:
                pass

    try:
        candidate = app_root() / "var" / "telemetry"
        if candidate.is_dir() and any(candidate.glob("*.csv")):
            return candidate
        candidate.mkdir(parents=True, exist_ok=True)
        if candidate.is_dir():
            return candidate
    except Exception:
        pass

    local_app_data = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    fallback = Path(local_app_data) / "ACAutoTune" / "telemetry"
    try:
        fallback.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return fallback


@dataclass(frozen=True)
class AcPaths:
    """The three locations the tool needs, all verified to exist."""

    install_root: Path
    documents_root: Path
    content_manager: Path | None = None

    @property
    def cars_root(self) -> Path:
        return self.install_root / "content" / "cars"

    @property
    def tracks_root(self) -> Path:
        return self.install_root / "content" / "tracks"

    @property
    def python_apps_root(self) -> Path:
        """Where an in-game Python app is installed to be picked up by the game."""
        return self.install_root / "apps" / "python"

    @property
    def telemetry_root(self) -> Path:
        """Where the bridge writes session logs and reads channel files."""
        return telemetry_root(self.install_root)

    @property
    def setups_root(self) -> Path:
        """Where the game reads and writes saved setups."""
        return self.documents_root / "setups"

    @property
    def cfg_root(self) -> Path:
        return self.documents_root / "cfg"

    @property
    def session_file(self) -> Path:
        """The session the game is set up to run."""
        return self.cfg_root / "race.ini"

    @property
    def logs_root(self) -> Path:
        return self.documents_root / "logs"

    @property
    def progress_root(self) -> Path:
        """Session records, lap-time databases and the profile."""
        return self.documents_root / "Progress"

    @property
    def sessions_root(self) -> Path:
        return self.progress_root / "Sessions"

    @property
    def personal_best_file(self) -> Path:
        return self.documents_root / "personalbest.ini"

    def describe(self) -> str:
        lines = [
            f"install        {self.install_root}",
            f"user data      {self.documents_root}",
            f"Content Manager{'' if self.content_manager else ' (not found)'}",
        ]
        if self.content_manager:
            lines[-1] = f"Content Manager {self.content_manager}"
        return "\n".join(lines)


# --- Windows known folder API -------------------------------------------


def _known_folder(guid: str) -> Path | None:
    """Resolve a Windows known folder, following OneDrive redirection.

    This is the only reliable way to find the Documents folder on a machine
    where it has been redirected and localised. Everything else is a guess.
    """
    if sys.platform != "win32" or ctypes is None:
        return None
    try:
        ole32 = ctypes.windll.ole32
        shell32 = ctypes.windll.shell32
        folder_id = _GUID()
        if ole32.CLSIDFromString(ctypes.c_wchar_p(guid), ctypes.byref(folder_id)) != 0:
            return None
        pointer = ctypes.c_wchar_p()
        if (
            shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(pointer))
            != 0
        ):
            return None
        try:
            value = pointer.value
        finally:
            ole32.CoTaskMemFree(pointer)
        return Path(value) if value else None
    except Exception:
        return None


_FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"
_FOLDERID_DESKTOP = "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"


def _looks_like_ac_documents(path: Path) -> bool:
    """True when a directory has the shape of the game's data folder."""
    if not path.is_dir():
        return False
    return (path / "cfg").is_dir() or (path / "setups").is_dir()


# --- discovery -----------------------------------------------------------


def find_documents_root(explicit: Path | None = None) -> Path:
    """Find the folder Assetto Corsa keeps its own data in.

    Order: explicit override, the environment, the Windows known folder, then
    a scan for a directory that actually looks like the game's data folder.
    """
    if explicit:
        candidate = Path(explicit).expanduser()
        if _looks_like_ac_documents(candidate):
            return candidate
        raise PathsError(f"configured documents path does not look like AC data: {candidate}")

    from_env = os.environ.get(ENV_DOCUMENTS)
    if from_env:
        candidate = Path(from_env).expanduser()
        if _looks_like_ac_documents(candidate):
            return candidate
        raise PathsError(f"{ENV_DOCUMENTS} does not look like AC data: {candidate}")

    candidates: list[Path] = []

    known = _known_folder(_FOLDERID_DOCUMENTS)
    if known:
        candidates.append(known / DATA_FOLDER)
        candidates.append(known)

    home = Path.home()
    candidates.append(home / "Documents" / DATA_FOLDER)
    candidates.append(home / "OneDrive" / "Documents" / DATA_FOLDER)

    # Language-independent fallback: any folder under OneDrive that contains
    # the game's data folder, whatever the redirect is called locally.
    for one_drive in (home / "OneDrive", home / "OneDrive - Personal"):
        if one_drive.is_dir():
            for child in sorted(one_drive.iterdir()):
                if child.is_dir():
                    candidates.append(child / DATA_FOLDER)

    for candidate in candidates:
        if _looks_like_ac_documents(candidate):
            return candidate

    raise PathsError(
        "could not find the Assetto Corsa data folder. Looked in:\n  "
        + "\n  ".join(str(c) for c in candidates)
        + f"\nSet {ENV_DOCUMENTS} to point at it."
    )


def _steam_install_dirs() -> list[Path]:
    """Where Steam itself is installed.

    Read from the registry, because Steam is very often not in a standard
    location -- on the reference machine it is on `D:` while its game
    library is on `C:`. The hardcoded roots are only a fallback.
    """
    directories: list[Path] = []

    if sys.platform == "win32":
        import winreg

        for hive, key_path, value_name in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
            except OSError:
                continue
            if value:
                directories.append(Path(value))

    directories.extend(_STEAM_ROOTS)
    return directories


def _steam_libraries() -> list[Path]:
    """The `steamapps` folders of every Steam library on this machine.

    A library root is the folder holding `steamapps`; the library file lists
    the roots themselves, so the `steamapps` part is added here rather than
    at the point of use.
    """
    libraries: list[Path] = []

    for steam_dir in _steam_install_dirs():
        if not steam_dir.is_dir():
            continue
        libraries.append(steam_dir / "steamapps")
        for vdf in (
            steam_dir / "steamapps" / "libraryfolders.vdf",
            steam_dir / "config" / "libraryfolders.vdf",
        ):
            if not vdf.is_file():
                continue
            try:
                text = vdf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in re.finditer(r'"path"\s*"([^"]+)"', text):
                libraries.append(Path(match.group(1).replace("\\\\", "\\")) / "steamapps")

    seen: set[Path] = set()
    unique: list[Path] = []
    for library in libraries:
        if library not in seen:
            seen.add(library)
            unique.append(library)
    return unique


def find_install_root(explicit: Path | None = None) -> Path:
    """Find the Assetto Corsa installation directory."""
    if explicit:
        candidate = Path(explicit).expanduser()
        if (candidate / "content" / "cars").is_dir():
            return candidate
        raise PathsError(f"configured install path has no content/cars: {candidate}")

    from_env = os.environ.get(ENV_INSTALL)
    if from_env:
        candidate = Path(from_env).expanduser()
        if (candidate / "content" / "cars").is_dir():
            return candidate
        raise PathsError(f"{ENV_INSTALL} has no content/cars: {candidate}")

    searched: list[Path] = []
    for library in _steam_libraries():
        candidate = library / "common" / INSTALL_FOLDER
        searched.append(candidate)
        if (candidate / "content" / "cars").is_dir():
            return candidate

    # Not a Steam install, or the library file was unreadable.
    for candidate in (
        Path.home() / "Games" / INSTALL_FOLDER,
        Path("C:/Games") / INSTALL_FOLDER,
        Path("D:/Games") / INSTALL_FOLDER,
    ):
        searched.append(candidate)
        if (candidate / "content" / "cars").is_dir():
            return candidate

    raise PathsError(
        "could not find the Assetto Corsa installation. Looked in:\n  "
        + "\n  ".join(str(c) for c in searched)
        + f"\nSet {ENV_INSTALL} to point at it."
    )


def find_content_manager(explicit: Path | None = None) -> Path | None:
    """Find Content Manager. Optional: the tool works without it."""
    if explicit:
        candidate = Path(explicit).expanduser()
        return candidate if candidate.exists() else None

    from_env = os.environ.get(ENV_CONTENT_MANAGER)
    if from_env:
        candidate = Path(from_env).expanduser()
        if candidate.exists():
            return candidate

    searched: list[Path] = []
    home = Path.home()
    desktop = _known_folder(_FOLDERID_DESKTOP)
    desktop_roots = [desktop] if desktop else []
    desktop_roots.extend(
        [home / "Desktop", home / "OneDrive" / "Desktop", home / "OneDrive" / "ãƒ‰ã‚­ãƒ¥ãƒ¡ãƒ³ãƒˆ"]
    )

    for root in desktop_roots:
        if not root or not root.is_dir():
            continue
        candidate = root / CM_EXE_NAME
        searched.append(candidate)
        if candidate.is_file():
            return candidate
        # Some installs keep it in a folder rather than loose on the desktop.
        for child in sorted(root.iterdir()):
            if child.is_dir():
                nested = child / CM_EXE_NAME
                searched.append(nested)
                if nested.is_file():
                    return nested
    return None


def discover(
    install_root: Path | None = None,
    documents_root: Path | None = None,
    content_manager: Path | None = None,
) -> AcPaths:
    """Resolve all three locations, raising if the required two are missing."""
    return AcPaths(
        install_root=find_install_root(install_root),
        documents_root=find_documents_root(documents_root),
        content_manager=find_content_manager(content_manager),
    )
