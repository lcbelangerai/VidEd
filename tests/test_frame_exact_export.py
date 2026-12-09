"""End-to-end check that exported clips start and end on the exact frames.

Builds small test videos in the three source formats (AVI, MPEG program
stream, MOV) with long keyframe intervals, so a cut almost never lands on a
keyframe, then exports with the real ffmpeg command and compares frames.
"""

import shutil
import subprocess
from fractions import Fraction

import pytest

from vided.export import TrimRange, build_ffmpeg_args
from vided.probe import probe

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")

W, H = 64, 48  # comparison size


def _make(path, vcodec_args, rate, seconds=80, audio=True):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=size=160x120:rate={rate}:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += vcodec_args + [str(path)]
    subprocess.run(cmd, check=True)


def _frames(path):
    """Decode every frame to a small grayscale byte array."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-vf", f"scale={W}:{H},format=gray", "-fps_mode", "passthrough",
         "-f", "rawvideo", "-"],
        check=True, capture_output=True).stdout
    n = W * H
    return [out[i:i + n] for i in range(0, len(out), n)]


def _reference_frames(path, fps):
    """Source frames keyed by frame index, numbered by time like VidEd does:
    frame i is the one shown i/fps seconds after the first video frame."""
    pts = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True).stdout.split()
    pts = [float(p.strip(",")) for p in pts if p.strip(",")]
    frames = _frames(path)
    assert len(frames) == len(pts)
    return {round((t - pts[0]) * float(fps)): f for t, f in zip(pts, frames)}


def _diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _closest(frame, candidates: dict):
    return min(candidates, key=lambda k: _diff(frame, candidates[k]))


SOURCES = {
    "avi": (["-c:v", "mpeg4", "-q:v", "2", "-g", "250", "-c:a", "mp3"], "25"),
    "mpg": (["-c:v", "mpeg2video", "-q:v", "2", "-g", "120", "-c:a", "mp2",
             "-f", "mpeg"], "30000/1001"),
    "mov": (["-c:v", "libx264", "-g", "300", "-crf", "18", "-c:a", "aac"], "30000/1001"),
}


@pytest.fixture(scope="module", params=list(SOURCES))
def source(request, tmp_path_factory):
    ext = request.param
    vargs, rate = SOURCES[ext]
    src = tmp_path_factory.mktemp(ext) / f"src.{ext}"
    _make(src, vargs, rate)
    info = probe(str(src))
    assert info.fps == Fraction(rate)
    return info, _reference_frames(src, info.fps)


# Cuts near the start, deep into the file (so ffmpeg really seeks), and
# running to the very last frame. None of them land on a keyframe.
CUTS = [(137, 211), (1803, 1890), (-60, None), (0, 7)]


@pytest.mark.parametrize("cut", CUTS, ids=["early", "deep", "to-end", "from-start"])
def test_export_is_frame_exact(tmp_path, source, cut):
    info, ref = source
    start, end = cut
    if start < 0:
        start = info.frame_count + start
    end = info.frame_count if end is None else end
    trim = TrimRange(start, end)
    out = tmp_path / "out.mp4"
    args = build_ffmpeg_args(info, trim, str(out), "High (larger file)")
    subprocess.run(["ffmpeg", "-loglevel", "error"] + args, check=True,
                   capture_output=True)

    clip = _frames(out)
    assert len(clip) == trim.frame_count

    want = {n: f for n, f in ref.items() if start - 8 <= n <= end + 8}
    assert _closest(clip[0], want) == trim.start_frame
    assert _closest(clip[-1], want) == trim.end_frame - 1
    mid = len(clip) // 2
    assert _closest(clip[mid], want) == trim.start_frame + mid

    out_info = probe(str(out))
    assert out_info.fps == info.fps
    assert out_info.has_audio
    assert abs(out_info.duration - trim.frame_count / float(info.fps)) < 0.06
