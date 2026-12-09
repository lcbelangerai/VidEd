"""Building the ffmpeg command for a frame-exact MP4 export."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from vided.probe import MediaInfo
from vided.timecode import frame_time

QUALITY_PRESETS = {
    # label: (x264 preset, CRF)
    "High (larger file)": ("slow", 16),
    "Standard": ("medium", 20),
    "Compact (smaller file)": ("medium", 26),
}
DEFAULT_QUALITY = "Standard"


@dataclass(frozen=True)
class TrimRange:
    start_frame: int  # first frame kept
    end_frame: int    # first frame NOT kept (exclusive)

    @property
    def frame_count(self) -> int:
        return self.end_frame - self.start_frame


# How far before the cut ffmpeg jumps to. MPEG program/transport streams have
# no index and their seeks can land a whole keyframe interval late, so they
# get a wide margin. The frames in the margin are decoded and thrown away.
SEEK_MARGIN_MPEG = 30.0
SEEK_MARGIN_OTHER = 5.0


def seek_margin(info: MediaInfo) -> float:
    names = set(info.format_name.split(","))
    return SEEK_MARGIN_MPEG if names & {"mpeg", "mpegts", "mpegvideo", "vob"} \
        else SEEK_MARGIN_OTHER


def _num(x: Fraction | float) -> str:
    return f"{float(x):.6f}"


def build_ffmpeg_args(info: MediaInfo, trim: TrimRange, output: str,
                      quality: str = DEFAULT_QUALITY) -> list[str]:
    """Arguments (without the ffmpeg executable) for a frame-exact trim.

    How the cut stays frame-exact without reading the whole file:
      * ``-ss`` before ``-i`` jumps close to the cut (a few seconds early, see
        :func:`seek_margin`), so even a cut hours into a file starts quickly.
      * ``-copyts`` keeps the file's own timestamps, and the ``trim`` filter
        keeps frames from the exact start frame's timestamp onward. Selecting
        by timestamp, not by where the seek landed, makes the cut exact even
        when the container's seeking is imprecise. A quarter-frame margin
        absorbs timestamp rounding.
      * ``-frames:v`` stops after exactly the requested number of frames.
      * The video is re-encoded to H.264, so the clip can begin on any frame,
        not only on a keyframe. Audio is cut to the same span.
    """
    if trim.frame_count <= 0:
        raise ValueError("The end must come after the start.")
    if trim.start_frame < 0 or trim.end_frame > info.frame_count:
        raise ValueError("The trim range is outside the video.")

    preset, crf = QUALITY_PRESETS.get(quality, QUALITY_PRESETS[DEFAULT_QUALITY])
    fps = info.fps
    half = Fraction(1, 4) / fps
    rel_start = Fraction(info.video_offset) + frame_time(trim.start_frame, fps)
    abs_start = Fraction(info.video_start) + frame_time(trim.start_frame, fps)
    duration = Fraction(trim.frame_count) / fps
    seek = rel_start - Fraction(seek_margin(info))

    args = ["-hide_banner", "-nostdin", "-y"]
    if seek > 0:
        args += ["-ss", _num(seek)]
    args += ["-copyts", "-i", info.path]

    vf = (f"trim=start={_num(abs_start - half)},setpts=PTS-STARTPTS,"
          "scale=trunc(iw/2)*2:trunc(ih/2)*2")  # H.264 4:2:0 needs even sizes
    graph = f"[0:v:0]{vf}[v]"
    if info.has_audio:
        graph += (f";[0:a:0]atrim=start={_num(abs_start)}:duration={_num(duration)},"
                  "asetpts=PTS-STARTPTS[a]")
    args += ["-filter_complex", graph, "-map", "[v]"]
    if info.has_audio:
        args += ["-map", "[a]"]
    args += [
        "-frames:v", str(trim.frame_count),
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", f"{fps.numerator}/{fps.denominator}",
    ]
    if info.has_audio:
        args += ["-c:a", "aac", "-b:a", "192k"]
    args += [
        "-map_metadata", "-1",
        "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats",
        output,
    ]
    return args
