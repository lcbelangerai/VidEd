"""Reading video metadata with ffprobe (no frames are loaded into memory)."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from fractions import Fraction

from vided.tools import find_tool


class ProbeError(RuntimeError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    path: str
    duration: float  # seconds
    fps: Fraction
    frame_count: int
    width: int
    height: int
    video_codec: str
    has_audio: bool
    # Seconds from the start of the file (as ffmpeg -ss and the player count
    # time) to the first video frame. Usually 0; MPEG files often differ.
    video_offset: float = 0.0
    # Timestamp of the first video frame as stored in the file.
    video_start: float = 0.0
    format_name: str = ""

    @property
    def fps_float(self) -> float:
        return float(self.fps)


def _rate(value: str | None) -> Fraction | None:
    if not value or value in ("0/0", "0"):
        return None
    try:
        r = Fraction(value)
    except (ValueError, ZeroDivisionError):
        return None
    # Ignore nonsense rates some containers report (e.g. 90000/1 time bases).
    return r if 1 <= r <= 300 else None


def _float(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def _start(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def parse_probe_json(path: str, data: dict) -> MediaInfo:
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise ProbeError("No video stream found in this file.")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    if fps is None:
        raise ProbeError("Could not determine the video frame rate.")

    fmt = data.get("format", {})
    duration = _float(video.get("duration")) or _float(fmt.get("duration"))
    if duration is None:
        raise ProbeError("Could not determine the video duration.")

    nb = video.get("nb_frames")
    frame_count = int(nb) if nb and str(nb).isdigit() and int(nb) > 0 else 0
    if not frame_count:
        frame_count = max(1, math.floor(duration * fps + Fraction(1, 1000)))

    v_start = _start(video.get("start_time"))
    f_start = _start(fmt.get("start_time"))
    if f_start is None:
        f_start = min((t for t in (_start(st.get("start_time")) for st in streams)
                       if t is not None), default=0.0)
    video_offset = max(0.0, (v_start or 0.0) - f_start) if v_start is not None else 0.0

    return MediaInfo(
        path=path,
        duration=duration,
        fps=fps,
        frame_count=frame_count,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        video_codec=str(video.get("codec_name", "?")),
        has_audio=has_audio,
        video_offset=video_offset,
        video_start=v_start if v_start is not None else f_start,
        format_name=str(fmt.get("format_name", "")),
    )


def probe(path: str) -> MediaInfo:
    cmd = [find_tool("ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", path]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                             **_no_window())
    except subprocess.TimeoutExpired as e:
        raise ProbeError("ffprobe took too long to read the file.") from e
    if out.returncode != 0:
        raise ProbeError(out.stderr.strip() or "ffprobe could not read the file.")
    return parse_probe_json(path, json.loads(out.stdout or "{}"))


def _no_window() -> dict:
    """Keep a console window from flashing up on Windows."""
    import os
    if os.name == "nt":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}
