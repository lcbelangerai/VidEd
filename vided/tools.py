"""Locating the ffmpeg and ffprobe executables."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


class ToolMissingError(RuntimeError):
    pass


def _candidate_dirs() -> list[Path]:
    dirs = []
    if getattr(sys, "frozen", False):  # PyInstaller build
        exe_dir = Path(sys.executable).parent
        base = Path(getattr(sys, "_MEIPASS", exe_dir))
        # The Windows installer puts its own FFmpeg copy in <install dir>\bin.
        dirs += [exe_dir / "bin", exe_dir, base / "bin", base]
    here = Path(__file__).resolve().parent
    dirs += [here / "bin", here.parent / "bin"]
    return dirs


def find_tool(name: str) -> str:
    """Return the path to ``ffmpeg`` or ``ffprobe``.

    Search order: the ``VIDED_FFMPEG`` / ``VIDED_FFPROBE`` environment
    variable, a ``bin`` folder shipped next to the app, then the system PATH.
    """
    env = os.environ.get(f"VIDED_{name.upper()}")
    if env and Path(env).is_file():
        return env
    exe = name + (".exe" if os.name == "nt" else "")
    for d in _candidate_dirs():
        p = d / exe
        if p.is_file():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    raise ToolMissingError(
        f"Could not find {name}. Install FFmpeg (https://ffmpeg.org/download.html) "
        f"and make sure '{name}' is on your PATH, or set VIDED_{name.upper()} "
        f"to its full path."
    )
