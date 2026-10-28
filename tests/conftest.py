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


@pytest.fixture
def no_real_state(tmp_path: Path, monkeypatch):
    """Point the loop's writes at scratch files, and hand back the folder.

    The returned path is the scratch documents root, so a test can look at what
    the loop wrote without touching anything of the driver's.
    """
    from acautotune.diagnosis import instruction as instruction_module
    from acautotune.paths import AcPaths, discover
    from acautotune.reference import screen

    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )

    # The picture of the Drive button is a one-time thing the owner does, like
    # installing the bridge, and the pre-flight check refuses a stint without
    # it. A test stands in for a machine where that has been done, with a
    # picture in the scratch folder that is never looked at.
    button = tmp_path / "drive-button.png"
    button.write_bytes(b"")
    monkeypatch.setattr(screen, "TEMPLATE_PATH", button)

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
