from fractions import Fraction

import pytest

from vided.export import TrimRange, build_ffmpeg_args
from vided.probe import MediaInfo, ProbeError, parse_probe_json


def info(**kw):
    base = dict(path="/v/in.avi", duration=7200.0, fps=Fraction(25), frame_count=180000,
                width=720, height=576, video_codec="mpeg4", has_audio=True)
    base.update(kw)
    return MediaInfo(**base)


def test_args_seek_and_exact_frame_count():
    args = build_ffmpeg_args(info(), TrimRange(90000, 90250), "/o/out.mp4")
    assert args[args.index("-ss") + 1] == "3595.000000"  # 1 h minus 5 s margin
    assert args.index("-ss") < args.index("-i")  # fast input seek
    graph = args[args.index("-filter_complex") + 1]
    assert "trim=start=3599.990000," in graph  # 1 h minus 1/4 frame
    assert "atrim=start=3600.000000:duration=10.000000" in graph
    assert args[args.index("-frames:v") + 1] == "250"
    assert "libx264" in args and "aac" in args
    assert args[-1] == "/o/out.mp4"


def test_mpeg_gets_wide_seek_margin_and_offsets():
    mi = info(format_name="mpeg", video_start=0.533367, video_offset=0.010911)
    args = build_ffmpeg_args(mi, TrimRange(90000, 90010), "o.mp4")
    assert args[args.index("-ss") + 1] == "3570.010911"
    assert "trim=start=3600.523367," in args[args.index("-filter_complex") + 1]


def test_no_seek_from_start_and_no_audio():
    args = build_ffmpeg_args(info(has_audio=False), TrimRange(0, 10), "o.mp4")
    assert "-ss" not in args
    assert "aac" not in args and "atrim" not in args[args.index("-filter_complex") + 1]


@pytest.mark.parametrize("r", [TrimRange(5, 5), TrimRange(10, 5), TrimRange(-1, 5),
                               TrimRange(0, 180001)])
def test_invalid_ranges(r):
    with pytest.raises(ValueError):
        build_ffmpeg_args(info(), r, "o.mp4")


def test_parse_probe_json():
    data = {
        "streams": [
            {"codec_type": "video", "codec_name": "mpeg2video", "width": 720, "height": 480,
             "avg_frame_rate": "30000/1001", "r_frame_rate": "60000/1001"},
            {"codec_type": "audio", "codec_name": "mp2"},
        ],
        "format": {"duration": "3600.0"},
    }
    mi = parse_probe_json("x.mpg", data)
    assert mi.fps == Fraction(30000, 1001)
    assert mi.frame_count == 107892
    assert mi.has_audio


def test_parse_probe_json_falls_back_to_r_frame_rate_and_rejects_no_video():
    data = {"streams": [{"codec_type": "video", "avg_frame_rate": "0/0",
                         "r_frame_rate": "25/1", "duration": "4", "nb_frames": "100"}],
            "format": {}}
    mi = parse_probe_json("x.avi", data)
    assert mi.fps == 25 and mi.frame_count == 100 and not mi.has_audio
    with pytest.raises(ProbeError):
        parse_probe_json("x", {"streams": [{"codec_type": "audio"}], "format": {}})
