"""Fixtures the tests share.

The loop writes two things that outlive a round: the standing instruction, which
belongs in the project's own `var/` folder, and a setup file in the user's own
setups folder. A test that let either through would be editing the project's
record and the driver's setups, which is the one thing a test must not do.

So the loop's writes are pointed at a scratch documents folder and a scratch
instruction file, and the real files are left alone. The copy of the driver's
saved setup is made from the real file, so the loop has a setup to work with
and the values it reads are the driver's own.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def bridge():
    """The bridge, loaded the way the game loads it.

    The game's own module is stood in for by the one the project already uses
    to check an installation, and the bridge under test is the real file.
    """
    import importlib.util
    import sys

    from acautotune.telemetry.bridge_check import _modules

    source = (
        Path(__file__).resolve().parent.parent
        / "bridge"
        / "actelemetry"
        / "actelemetry.py"
    )
    ac_module, acsys_module = _modules()
    previous = {name: sys.modules.get(name) for name in ("ac", "acsys")}
    sys.modules["ac"] = ac_module
    sys.modules["acsys"] = acsys_module
    try:
        spec = importlib.util.spec_from_file_location("actelemetry_under_test", source)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, old in previous.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
    return module


@pytest.fixture(autouse=True)
def the_channel_files_are_scratch(tmp_path: Path, monkeypatch):
    """No test writes the files the app in the game reads.

    The file that says whether the program is driving is read by the app while
    the game runs. A test that wrote the real one would hand the driver's car to
    the autopilot and set it lapping, so every test gets scratch files instead,
    whether or not it asks for them.
    """
    from acautotune.reference import channel as channel_module

    scratch = tmp_path / "channel"
    scratch.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(channel_module, "DRIVE_FILE", scratch / "drive.txt")
    monkeypatch.setattr(channel_module, "SETUP_FILE", scratch / "setup.txt")
    monkeypatch.setattr(
        channel_module, "SETUP_RESULT_FILE", scratch / "setup-result.txt"
    )
    # The setup the game published is the game's own live state, and a test
    # that read it would prescribe a change against the car the owner happens
    # to have running.
    monkeypatch.setattr(
        channel_module, "SETUP_CURRENT_FILE", scratch / "setup-current.txt"
    )
    yield scratch


@pytest.fixture
def no_real_state(tmp_path: Path, monkeypatch):
    """Point the loop's writes at scratch files, and hand back the folder.

    The returned path is the scratch documents root, so a test can look at what
    the loop wrote without touching anything of the driver's.
    """
    from acautotune.diagnosis import instruction as instruction_module
    from acautotune.paths import AcPaths, discover
    from acautotune.reference import channel as channel_module

    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )

    # The file that tells the app in the game whether the program is driving.
    # It is a scratch file too, and this is not tidiness: the app reads the
    # real one, so a test that wrote it would hand the driver's car to the
    # autopilot and set it lapping while the test ran.
    telemetry = tmp_path / "telemetry"
    telemetry.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(channel_module, "DRIVE_FILE", telemetry / "drive.txt")

    # The same for the bridge in the game. The test is about the loop's own
    # control flow, and the build installed in the game is the owner's to
    # change; here the game is taken to have the build the tool was written
    # against, which is what the check is asking about.
    from acautotune.telemetry import bridge as bridge_module

    def _current_state(install_root):
        return bridge_module.BridgeState(
            expected=bridge_module._version_of(bridge_module.BUNDLE),
            installed=bridge_module._version_of(bridge_module.BUNDLE),
            path=bridge_module.BUNDLE,
        )

    monkeypatch.setattr(
        "acautotune.reference.readiness.bridge_state", _current_state
    )

    real = discover()
    documents = tmp_path / "documents"
    setups = documents / "setups" / "bmw_z4_gt3" / "generic"
    setups.mkdir(parents=True, exist_ok=True)
    real_setup = real.setups_root / "bmw_z4_gt3" / "generic" / "last.ini"
    if real_setup.is_file():
        (setups / "last.ini").write_bytes(real_setup.read_bytes())

    monkeypatch.setattr(
        "acautotune.cli._paths",
        lambda args: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    return documents
