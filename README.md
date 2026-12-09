# VidEd

A simple desktop video trimmer. Open a video, choose the part to keep, and
export it as an MP4. Cuts are **frame-exact**, and long videos (hours) work
fine because nothing is loaded into memory: playback streams from disk and the
export jumps straight to the cut.

## Features

- Opens **MPEG** (`.mpg`, `.mpeg`, `.vob`, `.ts`), **AVI** and **MOV** files, plus MP4, MKV and others FFmpeg reads.
- **Drag the yellow start and end handles inward** to the spot you want to keep. The preview shows the exact frame under the handle while you drag.
- **Or type the start and end timestamps** and press Enter. Accepted forms:
  - `HH:MM:SS.mmm` (for example `01:02:03.040`), `MM:SS` or plain seconds
  - `HH:MM:SS:FF` (timecode with a frame number)
  - `#1234` (an absolute frame number)
- **Frame-by-frame control:** step one frame with ◀| / |▶ (or the arrow keys), nudge either handle by one frame, and zoom the timeline (mouse wheel) down to single frames even on a three-hour video.
- **Export to MP4** (H.264 video, AAC audio) with a quality choice, a progress bar and a Cancel button.

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| Space | Play / pause |
| ← / → | Back / forward one frame |
| Shift+← / Shift+→ | Back / forward one second |
| I / O | Set start / end at the playhead (the frame under the playhead is the last frame kept) |
| Home / End | Jump to the first / last frame |
| Ctrl+O | Open a video |
| Ctrl+E | Export the clip |
| Mouse wheel on timeline | Zoom in / out around the pointer |
| Shift+drag or middle-drag on timeline | Pan |

## Install on Windows 11

Download `VidEd-Setup-<version>.exe` from the repository's **Releases** page
(or from the **Windows installer** workflow run under **Actions**) and run it.

Python and Qt are bundled inside VidEd. The installer checks for the other
things VidEd needs, **FFmpeg** and the **Microsoft Visual C++ Redistributable**,
lists any that are missing and asks whether to install them. If you answer
**Yes**, it downloads and installs them for you. FFmpeg goes into VidEd's own
`bin` folder and is removed when you uninstall VidEd.

To build the installer yourself on Windows, install Python 3.12 and Inno Setup 6
(`winget install JRSoftware.InnoSetup`), then run
`powershell -File packaging\windows\build.ps1` from the repository root.
To publish a release, push a tag such as `v0.1.0`. GitHub Actions builds the
installer and attaches it to the release.

## Install and run from source

You need **Python 3.10+** and **FFmpeg** (both `ffmpeg` and `ffprobe`).

1. Install FFmpeg:
   - Windows: `winget install Gyan.FFmpeg`
   - macOS: `brew install ffmpeg`
   - Linux: `sudo apt install ffmpeg` (or your distribution's package)
2. Install and start VidEd:

   ```sh
   pip install .
   vided                # or: python -m vided [path/to/video]
   ```

VidEd looks for FFmpeg in the `VIDED_FFMPEG` / `VIDED_FFPROBE` environment
variables first, then in a `bin` folder next to the app, then on your PATH.


## How the frame-exact export works

Formats like AVI and MPEG can only be cut losslessly at keyframes, which are
often several seconds apart. To cut on any frame, VidEd re-encodes the clip:

1. FFmpeg seeks to a few seconds before the start (30 s for MPEG streams, whose
   seeking is imprecise), so a cut hours into a file still starts quickly.
2. It keeps the file's own timestamps and selects frames by timestamp from the
   exact start frame, so an imprecise seek can't shift the cut.
3. It writes exactly the selected number of frames (`-frames:v`) and trims the
   audio to the same span.

Frame *N* means the frame shown *N / fps* seconds after the first video frame.
The end of the selection is exclusive: a clip from frame 25 to frame 60 holds
frames 25 to 59 (35 frames). The window shows "first frame kept" and "last
frame kept" so there is no doubt.

## Development

```sh
pip install -e .[dev]
pytest
```

`tests/test_frame_exact_export.py` builds AVI, MPEG and MOV test videos with
long keyframe intervals, exports cuts near the start, deep into the file and to
the very end, and checks frame by frame that each clip starts and ends on the
right frame. `tests/test_gui_smoke.py` drives the real window off-screen.
