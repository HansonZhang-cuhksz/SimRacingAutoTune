"""Package the in-game bridge for Content Manager.

The bridge has to end up inside the game's `apps/python` folder, and this
tool is not allowed to write there itself. So it builds a zip and the user
drags that onto Content Manager, which does the installing.

    python scripts/build_bridge_zip.py
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "bridge" / "actelemetry"
DIST = ROOT / "dist"

# The files that make up the app. Anything else in the folder is not shipped.
SHIPPED = ("actelemetry.py", "config.ini")

_VERSION = re.compile(r"""^VERSION\s*=\s*["']([^"']+)["']""", re.MULTILINE)


def _version() -> str:
    """The version the bridge source declares.

    It is read out of the bridge rather than written here, so the package and
    the app cannot drift apart.
    """
    text = (BRIDGE / "actelemetry.py").read_text(encoding="utf-8")
    found = _VERSION.search(text)
    if not found:
        raise SystemExit("the bridge does not declare a VERSION")
    return found.group(1)


def build() -> Path:
    if not BRIDGE.is_dir():
        raise SystemExit(f"no bridge at {BRIDGE}")

    missing = [name for name in SHIPPED if not (BRIDGE / name).is_file()]
    if missing:
        raise SystemExit(f"bridge is missing {', '.join(missing)}")

    version = _version()
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / f"ac-telemetry-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in SHIPPED:
            if name == "config.ini":
                # Do not bake developer's local machine absolute paths into end-user release zip
                cfg_content = (
                    "; AC Telemetry -- configuration.\n"
                    ";\n"
                    "; output_dir: If omitted or invalid, defaults to %LOCALAPPDATA%\\ACAutoTune\\telemetry\n"
                    "; sample_hz: rows per second\n"
                    "sample_hz = 50\n"
                )
                archive.writestr("actelemetry/config.ini", cfg_content)
            else:
                archive.write(BRIDGE / name, f"actelemetry/{name}")

    return target


if __name__ == "__main__":
    path = build()
    print(f"built {path}")
    print("drag it onto Content Manager, then enable [ACTELEMETRY] ACTIVE=1")
    print("in Documents/Assetto Corsa/cfg/python.ini")
    sys.exit(0)
