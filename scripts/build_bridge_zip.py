"""Package the in-game bridge for Content Manager.

The bridge has to end up inside the game's `apps/python` folder, and this
tool is not allowed to write there itself. So it builds a zip and the user
drags that onto Content Manager, which does the installing.

    python scripts/build_bridge_zip.py
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "bridge" / "actelemetry"
DIST = ROOT / "dist"
VERSION = "0.1.0"

# The files that make up the app. Anything else in the folder is not shipped.
SHIPPED = ("actelemetry.py", "config.ini")


def build() -> Path:
    if not BRIDGE.is_dir():
        raise SystemExit(f"no bridge at {BRIDGE}")

    missing = [name for name in SHIPPED if not (BRIDGE / name).is_file()]
    if missing:
        raise SystemExit(f"bridge is missing {', '.join(missing)}")

    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / f"ac-telemetry-{VERSION}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in SHIPPED:
            archive.write(BRIDGE / name, f"actelemetry/{name}")

    return target


if __name__ == "__main__":
    path = build()
    print(f"built {path}")
    print("drag it onto Content Manager, then enable [ACTELEMETRY] ACTIVE=1")
    print("in Documents/Assetto Corsa/cfg/python.ini")
    sys.exit(0)
