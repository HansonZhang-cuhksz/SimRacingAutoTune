"""Entry point for ACAutoTune executable and portable distributions."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

# Ensure src/ is on sys.path
root_dir = Path(__file__).resolve().parent
src_dir = root_dir / "src"
if src_dir.is_dir() and str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

if __name__ == "__main__":
    try:
        from acautotune.cli import main

        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        crash_log = root_dir / "crash.log"
        with open(crash_log, "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        traceback.print_exc()
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                f"ACAutoTune encountered an unhandled exception:\n\n{e}\n\nDetails saved to {crash_log}",
                "ACAutoTune Error",
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass
        sys.exit(1)
