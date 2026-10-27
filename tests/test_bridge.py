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
