"""Frame/time conversions and timestamp parsing.

All positions inside VidEd are whole frame indexes. Frame ``i`` is shown from
``i / fps`` up to (but not including) ``(i + 1) / fps`` seconds. A trim range is
``[start_frame, end_frame)``: the end frame itself is not part of the clip.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

# Tolerance for float noise when a time sits exactly on a frame boundary.
_EPS = 1e-6


def frame_at(seconds: float, fps: Fraction) -> int:
    """Index of the frame that is on screen at ``seconds``."""
    return max(0, math.floor(seconds * float(fps) + _EPS))


def frame_time(frame: int, fps: Fraction) -> Fraction:
    """Exact start time of ``frame`` in seconds."""
    return Fraction(frame) / fps


def frame_to_ms(frame: int, fps: Fraction) -> int:
    """A millisecond position that falls inside ``frame``.

    Rounding up keeps the position at or after the frame's start, and frames
    are always longer than a millisecond, so it never spills into the next one.
    """
    return math.ceil(frame_time(frame, fps) * 1000)


def ms_to_frame(ms: int, fps: Fraction) -> int:
    return frame_at(ms / 1000.0, fps)


def format_time(seconds: float | Fraction) -> str:
    """Format as ``HH:MM:SS.mmm`` (milliseconds truncated, never rounded up)."""
    if isinstance(seconds, Fraction):
        total_ms = math.floor(seconds * 1000)
    else:
        total_ms = math.floor(seconds * 1000 + _EPS)
    total_ms = max(0, total_ms)
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def format_frame_time(frame: int, fps: Fraction) -> str:
    """Format the start of ``frame``, rounded up to the next millisecond.

    Rounding up (as in :func:`frame_to_ms`) means the displayed time always
    falls inside the frame, so typing it back in selects the same frame.
    """
    return format_time(Fraction(frame_to_ms(frame, fps), 1000))


_SMPTE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})[:;](\d{1,3})$")
_FRAME = re.compile(r"^(?:#|f|frame\s*)(\d+)$", re.IGNORECASE)
_CLOCK = re.compile(r"^(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d*)?)$")


class TimecodeError(ValueError):
    pass


def parse_to_frame(text: str, fps: Fraction) -> int:
    """Parse a user-entered timestamp into a frame index.

    Accepted forms:
      * ``HH:MM:SS.mmm``, ``MM:SS.mmm`` or plain seconds (``75.5``)
      * ``HH:MM:SS:FF`` (frame number within the second, like SMPTE timecode)
      * ``#1234`` or ``f1234`` for an absolute frame number
    """
    s = text.strip().replace(",", ".")
    if not s:
        raise TimecodeError("Empty timestamp")

    m = _FRAME.match(s)
    if m:
        return int(m.group(1))

    m = _SMPTE.match(s)
    if m:
        h, mi, se, ff = (int(g) for g in m.groups())
        if mi >= 60 or se >= 60:
            raise TimecodeError(f"Invalid timestamp: {text!r}")
        nominal = math.ceil(fps)  # e.g. 30 for 29.97
        if ff >= nominal:
            raise TimecodeError(f"Frame field must be below {nominal}: {text!r}")
        return frame_at(h * 3600 + mi * 60 + se, fps) + ff

    m = _CLOCK.match(s)
    if m:
        a, b, sec = m.groups()
        if a is not None and b is not None:
            h, mi = int(a), int(b)
        elif a is not None:
            h, mi = 0, int(a)
        else:
            h, mi = 0, 0
        secf = float(sec)
        if (a is not None) and (mi >= 60 or secf >= 60):
            raise TimecodeError(f"Invalid timestamp: {text!r}")
        return frame_at(h * 3600 + mi * 60 + secf, fps)

    raise TimecodeError(
        f"Could not read {text!r}. Use HH:MM:SS.mmm, HH:MM:SS:FF or #frame."
    )
