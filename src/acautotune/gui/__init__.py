"""Native desktop GUI for SimRacingAutoTune.

Provides a local window interface (Tkinter) with full feature parity with
the web interface:
- Car & track selection from the game's catalog
- Profile inspection and editing with strict validation against the car's setup.ini
- One-click global optimization with live stint and lap progress notifications
- Real-time AI Mechanic Assistant powered by NVIDIA NIM (Gemma 4 31B)
"""

from __future__ import annotations

from .app import AcAutoTuneApp, main

__all__ = ["AcAutoTuneApp", "main"]
