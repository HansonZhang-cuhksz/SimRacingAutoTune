"""Tests for the in-game bridge.

The bridge runs on Assetto Corsa's embedded Python 3.3, which is a different
language from the rest of the project in one important way. These tests keep
it that way, and they also keep it inside the folder it is allowed to write to.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parent.parent / "bridge" / "actelemetry"
SOURCES = sorted(BRIDGE.glob("*.py"))

# Modules that do not exist in Python 3.3, or that would be a mistake there.
BANNED_IMPORTS = {
    "dataclasses",
    "pathlib",
    "typing",
    "enum",
    "asyncio",
    "subprocess",
    "concurrent",
    "secrets",
    "statistics",
    "fractions",
}


def test_there_are_sources_to_check() -> None:
    assert SOURCES, f"no bridge sources found in {BRIDGE}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_the_bridge_parses_as_old_python(path: Path) -> None:
    """F-strings and annotations are 3.6 and 3.5 features; the game is 3.3.

    Parsing with a 3.4 feature version rejects both outright, which is a
    cheaper guard than discovering it when the game refuses to load the app.
    """
    source = path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(path), feature_version=(3, 4))


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_the_bridge_imports_nothing_from_the_future(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root not in BANNED_IMPORTS, f"{path.name} imports {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            assert root not in BANNED_IMPORTS, f"{path.name} imports from {node.module}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_the_bridge_uses_no_f_strings(path: Path) -> None:
    """An f-string is a 3.6 feature; the game runs 3.3.

    The parse above refuses them already, but this says which one it found
    rather than only that the file would not load.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            pytest.fail(f"{path.name} uses an f-string")


def test_the_bridge_writes_only_to_its_configured_folder() -> None:
    """The app must not write inside the game or inside the game's data folder."""
    config = (BRIDGE / "config.ini").read_text(encoding="utf-8")
    match = re.search(r"^output_dir\s*=\s*(.+)$", config, re.MULTILINE)
    assert match, "config.ini has no output_dir"
    output = Path(match.group(1).strip())

    assert output.is_absolute()
    lowered = str(output).lower()
    assert "steamapps" not in lowered, "the app must not write inside the game install"
    assert "assettocorsa\\setups" not in lowered, "the app must not write into the game data folder"
    assert "onedrive" not in lowered, "the app must not write into the game's data folder"


def test_the_bridge_log_directory_is_inside_the_project() -> None:
    config = (BRIDGE / "config.ini").read_text(encoding="utf-8")
    match = re.search(r"^output_dir\s*=\s*(.+)$", config, re.MULTILINE)
    assert match
    output = Path(match.group(1).strip())
    project = Path(__file__).resolve().parent.parent
    assert project in output.parents, f"{output} is not inside {project}"

#: Library functions that appeared after 3.3. The parse above cannot see these:
#: `contextlib.suppress` is a perfectly ordinary expression in the 3.4 grammar
#: and simply does not exist in the game's interpreter, where it would raise
#: AttributeError in the middle of a session. This is a list of the traps, not
#: a proof of compatibility -- the proof is running on 3.3 -- but combined with
#: the parse and the import list it covers the ways this has actually gone wrong.
TOO_NEW_TO_CALL = {
    "suppress": "contextlib.suppress, 3.4",
    "isclose": "math.isclose, 3.5",
    "scandir": "os.scandir, 3.5",
    "removeprefix": "str.removeprefix, 3.9",
    "removesuffix": "str.removesuffix, 3.9",
    "nullcontext": "contextlib.nullcontext, 3.7",
    "fromisoformat": "datetime.fromisoformat, 3.7",
    "cache": "functools.cache, 3.9",
    "reciprocal": "math.reciprocal, 3.11",
}


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_the_bridge_calls_nothing_the_game_does_not_have(path: Path) -> None:
    """A call the parser accepts and the interpreter lacks is the worst kind.

    It loads, it runs, and it raises inside the session, which is where the
    game swallows it without saying so.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        trap = TOO_NEW_TO_CALL.get(node.attr)
        if trap is not None:
            pytest.fail(f"{path.name} calls {node.attr}, which is {trap}")
