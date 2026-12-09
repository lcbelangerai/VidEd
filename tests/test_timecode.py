from fractions import Fraction

import pytest

from vided.timecode import (
    TimecodeError, format_frame_time, format_time, frame_at, frame_to_ms,
    ms_to_frame, parse_to_frame,
)

NTSC = Fraction(30000, 1001)
PAL = Fraction(25)


@pytest.mark.parametrize("fps", [PAL, NTSC, Fraction(24000, 1001), Fraction(60)])
def test_ms_round_trip_is_exact_for_every_frame(fps):
    # Hours-long range: every frame maps to a ms inside itself and back.
    for frame in list(range(0, 5000)) + list(range(10_000_000 // 10, 10_000_000 // 10 + 2000)):
        assert ms_to_frame(frame_to_ms(frame, fps), fps) == frame


def test_format_time():
    assert format_time(0) == "00:00:00.000"
    assert format_time(3725.5) == "01:02:05.500"
    assert format_time(Fraction(1001, 30000)) == "00:00:00.033"
    assert format_frame_time(1, NTSC) == "00:00:00.034"  # rounded up into the frame
    assert format_frame_time(30, NTSC) == "00:00:01.001"
    assert format_time(10 * 3600) == "10:00:00.000"


@pytest.mark.parametrize("text,fps,expected", [
    ("00:00:01.000", PAL, 25),
    ("00:00:01", PAL, 25),
    ("1:00", PAL, 1500),
    ("01:00:00.000", PAL, 90000),
    ("2.5", PAL, 62),  # 2.5 s * 25 = 62.5 -> frame 62 is on screen
    ("00:00:02,04", PAL, 51),  # comma as decimal separator -> 2.04 s
    ("00:00:02:04", PAL, 54),  # HH:MM:SS:FF
    ("#1234", PAL, 1234),
    ("f99", NTSC, 99),
    ("00:00:01.001", NTSC, 30),
    ("00:00:01.000", NTSC, 29),
])
def test_parse(text, fps, expected):
    assert parse_to_frame(text, fps) == expected


def test_formatted_value_parses_back_to_same_frame():
    for fps in (PAL, NTSC, Fraction(24000, 1001), Fraction(50)):
        for frame in range(0, 400_000, 997):
            assert parse_to_frame(format_frame_time(frame, fps), fps) == frame


@pytest.mark.parametrize("bad", ["", "abc", "00:61:00", "1:2:3:99", "00:00:75"])
def test_parse_errors(bad):
    with pytest.raises(TimecodeError):
        parse_to_frame(bad, PAL)


def test_frame_at_boundary_noise():
    assert frame_at(0.04 * 3, PAL) == 3  # 0.12000000000000001 or 0.11999999999
