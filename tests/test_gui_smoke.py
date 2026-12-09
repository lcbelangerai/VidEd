"""Opens the real window off-screen, trims with the handle API and exports."""

import os
import shutil
import subprocess

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    import PySide6.QtMultimedia  # noqa: F401  (needs system GL/EGL libraries)
except ImportError as e:  # pragma: no cover
    pytest.skip(f"Qt Multimedia unavailable: {e}", allow_module_level=True)
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def test_open_trim_export(tmp_path, monkeypatch):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

    from vided.app import MainWindow
    from vided.probe import probe

    src = tmp_path / "in.avi"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x120:rate=25:duration=6", "-c:v", "mpeg4",
                    str(src)], check=True)
    out = tmp_path / "clip.mp4"

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.show()
    win.load(str(src))
    assert win.info.frame_count == 150

    # Typed timestamps and handle moves both land on frames.
    win.start_edit.setText("00:00:01.000")
    win._apply_edit("start")
    win.end_edit.setText("00:00:02:10")  # 2 s + 10 frames -> end frame 60
    win._apply_edit("end")
    assert (win.timeline.start(), win.timeline.end()) == (25, 60)
    win._nudge("start", 1)
    assert win.timeline.start() == 26
    win.timeline.set_end(win.timeline.end() - 1)
    assert win.end_edit.text() == "00:00:02.360"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    win.export()
    loop = QEventLoop()
    win.export_proc.finished.connect(lambda *_: QTimer.singleShot(50, loop.quit))
    QTimer.singleShot(60_000, loop.quit)
    loop.exec()
    assert win.export_proc is None
    assert probe(str(out)).frame_count == 59 - 26
    win.close()
