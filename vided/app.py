"""VidEd main window."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from vided import __version__
from vided.export import DEFAULT_QUALITY, QUALITY_PRESETS, TrimRange, build_ffmpeg_args
from vided.probe import MediaInfo, ProbeError, probe
from vided.timecode import (
    TimecodeError, format_frame_time, frame_at, frame_to_ms, ms_to_frame, parse_to_frame,
)
from vided.timeline import TrimTimeline
from vided.tools import ToolMissingError, find_tool

VIDEO_FILTER = ("Videos (*.mpg *.mpeg *.m2v *.vob *.ts *.m2ts *.mts *.avi *.mov "
                "*.mp4 *.m4v *.mkv *.wmv);;All files (*)")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VidEd")
        self.resize(1100, 760)
        self.setAcceptDrops(True)
        self.settings = QSettings("VidEd", "VidEd")

        self.info: MediaInfo | None = None
        self.current_frame = 0
        self.export_proc: QProcess | None = None
        self.export_path: str | None = None
        self.export_log: list[str] = []
        self._pending_seek: int | None = None

        # Player.
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.video = QVideoWidget()
        self.video.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.video.setStyleSheet("background: black;")
        self.player.setVideoOutput(self.video)
        self.player.positionChanged.connect(self._on_position)
        self.player.playbackStateChanged.connect(self._on_play_state)
        self.player.errorOccurred.connect(self._on_player_error)

        # Seeks during handle drags are coalesced so the decoder keeps up.
        self.seek_timer = QTimer(self, singleShot=True, interval=40)
        self.seek_timer.timeout.connect(self._flush_seek)

        self._build_ui()
        self._build_menu()
        self._set_enabled(False)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)

        self.placeholder = QLabel("Open a video (Ctrl+O) or drop one here.\n"
                                  "MPEG, AVI and MOV files are supported.")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setStyleSheet("color: #888; font-size: 15px;")
        root.addWidget(self.video, 1)
        root.addWidget(self.placeholder, 1)
        self.video.hide()

        # Transport.
        tr = QHBoxLayout()
        self.btn_back_s = self._tool("−1s", "Back one second (Shift+Left)", lambda: self.step(-self._one_second()))
        self.btn_back_f = self._tool("◀|", "Back one frame (Left)", lambda: self.step(-1))
        self.btn_play = self._tool("▶", "Play / pause (Space)", self.toggle_play)
        self.btn_fwd_f = self._tool("|▶", "Forward one frame (Right)", lambda: self.step(1))
        self.btn_fwd_s = self._tool("+1s", "Forward one second (Shift+Right)", lambda: self.step(self._one_second()))
        self.btn_play_sel = self._tool("▶ Clip", "Play the selected clip", self.play_selection)
        for b in (self.btn_back_s, self.btn_back_f, self.btn_play, self.btn_fwd_f,
                  self.btn_fwd_s, self.btn_play_sel):
            tr.addWidget(b)
        tr.addSpacing(12)
        self.pos_label = QLabel("--:--:--.---")
        self.pos_label.setStyleSheet("font-family: monospace; font-size: 14px;")
        self.pos_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        tr.addWidget(self.pos_label)
        tr.addStretch(1)
        tr.addWidget(QLabel("Zoom:"))
        tr.addWidget(self._tool("−", "Zoom out (or scroll on the timeline)", lambda: self.timeline.zoom(1.5)))
        tr.addWidget(self._tool("+", "Zoom in (or scroll on the timeline)", lambda: self.timeline.zoom(1 / 1.5)))
        tr.addWidget(self._tool("Clip", "Zoom to the selected clip", lambda: self.timeline.zoom_to_selection()))
        tr.addWidget(self._tool("Fit", "Show the whole video", lambda: self.timeline.zoom_fit()))
        root.addLayout(tr)

        # Timeline.
        self.timeline = TrimTimeline()
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.startChanged.connect(lambda _: self._refresh_trim_fields())
        self.timeline.endChanged.connect(lambda _: self._refresh_trim_fields())
        self.timeline.handleDragged.connect(self._on_handle_drag)
        root.addWidget(self.timeline)
        hint = QLabel("Drag the yellow handles inward to choose what to keep. "
                      "Scroll to zoom, Shift+drag to pan. I / O set start / end at the playhead.")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        root.addWidget(hint)

        # Trim fields.
        grid = QGridLayout()
        self.start_edit = QLineEdit()
        self.end_edit = QLineEdit()
        for edit in (self.start_edit, self.end_edit):
            edit.setPlaceholderText("HH:MM:SS.mmm")
            edit.setToolTip("Type HH:MM:SS.mmm, HH:MM:SS:FF (frames) or #frame, then press Enter.")
            edit.setMaximumWidth(150)
        self.start_edit.returnPressed.connect(lambda: self._apply_edit("start"))
        self.end_edit.returnPressed.connect(lambda: self._apply_edit("end"))
        self.start_edit.editingFinished.connect(lambda: self._apply_edit("start", quiet=True))
        self.end_edit.editingFinished.connect(lambda: self._apply_edit("end", quiet=True))

        self.start_frame_lbl = QLabel()
        self.end_frame_lbl = QLabel()
        grid.addWidget(QLabel("<b>Start</b>"), 0, 0)
        grid.addWidget(self.start_edit, 0, 1)
        grid.addWidget(self._tool("◀", "Move start back one frame", lambda: self._nudge("start", -1)), 0, 2)
        grid.addWidget(self._tool("▶", "Move start forward one frame", lambda: self._nudge("start", 1)), 0, 3)
        grid.addWidget(self._button("Set to playhead (I)", lambda: self.set_start_here()), 0, 4)
        grid.addWidget(self._button("Go to", lambda: self.seek(self.timeline.start())), 0, 5)
        grid.addWidget(self.start_frame_lbl, 0, 6)

        grid.addWidget(QLabel("<b>End</b>"), 1, 0)
        grid.addWidget(self.end_edit, 1, 1)
        grid.addWidget(self._tool("◀", "Move end back one frame", lambda: self._nudge("end", -1)), 1, 2)
        grid.addWidget(self._tool("▶", "Move end forward one frame", lambda: self._nudge("end", 1)), 1, 3)
        grid.addWidget(self._button("Set to playhead (O)", lambda: self.set_end_here()), 1, 4)
        grid.addWidget(self._button("Go to", lambda: self.seek(self.timeline.end() - 1)), 1, 5)
        grid.addWidget(self.end_frame_lbl, 1, 6)
        grid.setColumnStretch(7, 1)

        self.duration_lbl = QLabel()
        grid.addWidget(self.duration_lbl, 0, 8, 2, 1, Qt.AlignRight | Qt.AlignVCenter)
        root.addLayout(grid)

        # Export row.
        ex = QHBoxLayout()
        ex.addWidget(QLabel("Quality:"))
        self.quality = QComboBox()
        self.quality.addItems(list(QUALITY_PRESETS))
        self.quality.setCurrentText(self.settings.value("quality", DEFAULT_QUALITY))
        ex.addWidget(self.quality)
        ex.addStretch(1)
        self.progress = QProgressBar()
        self.progress.setMinimumWidth(260)
        self.progress.hide()
        ex.addWidget(self.progress)
        self.btn_cancel = self._button("Cancel", self.cancel_export)
        self.btn_cancel.hide()
        ex.addWidget(self.btn_cancel)
        self.btn_export = self._button("Export clip as MP4…", self.export)
        self.btn_export.setDefault(True)
        self.btn_export.setStyleSheet("font-weight: bold; padding: 6px 14px;")
        ex.addWidget(self.btn_export)
        root.addLayout(ex)

        self.setCentralWidget(central)
        self.status = self.statusBar()

        # Keyboard shortcuts (they work unless you are typing in a text box).
        for seq, fn in (
            ("Space", self.toggle_play),
            ("Left", lambda: self.step(-1)),
            ("Right", lambda: self.step(1)),
            ("Shift+Left", lambda: self.step(-self._one_second())),
            ("Shift+Right", lambda: self.step(self._one_second())),
            ("I", self.set_start_here),
            ("O", self.set_end_here),
            ("Home", lambda: self.seek(0)),
            ("End", lambda: self.seek(self.info.frame_count - 1 if self.info else 0)),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda fn=fn: self._shortcut(fn))

    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        a_open = QAction("&Open video…", self, shortcut=QKeySequence.Open, triggered=self.open_dialog)
        self.a_export = QAction("&Export clip as MP4…", self, shortcut="Ctrl+E", triggered=self.export)
        a_quit = QAction("&Quit", self, shortcut=QKeySequence.Quit, triggered=self.close)
        m.addAction(a_open)
        m.addAction(self.a_export)
        m.addSeparator()
        m.addAction(a_quit)
        h = self.menuBar().addMenu("&Help")
        h.addAction(QAction("&About VidEd", self, triggered=self._about))

    def _tool(self, text, tip, fn):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(fn)
        b.setMinimumWidth(34)
        return b

    def _button(self, text, fn):
        b = QPushButton(text)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(fn)
        return b

    def _set_enabled(self, on: bool):
        for cls in (QToolButton, QPushButton, QLineEdit, QComboBox):
            for w in self.centralWidget().findChildren(cls):
                w.setEnabled(on)
        self.timeline.setEnabled(on)
        self.a_export.setEnabled(on)

    def _shortcut(self, fn):
        if self.info and not isinstance(QApplication.focusWidget(), QLineEdit):
            fn()

    # ------------------------------------------------------------ loading
    def open_dialog(self):
        start_dir = self.settings.value("last_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Open video", start_dir, VIDEO_FILTER)
        if path:
            self.load(path)

    def load(self, path: str):
        if self.export_proc:
            QMessageBox.information(self, "VidEd", "Please wait for the export to finish.")
            return
        try:
            info = probe(path)
        except (ProbeError, ToolMissingError) as e:
            QMessageBox.critical(self, "Could not open video", str(e))
            return
        self.settings.setValue("last_dir", str(Path(path).parent))
        self.info = info
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        self.timeline.set_media(info.frame_count, info.fps)
        self.current_frame = 0
        self.placeholder.hide()
        self.video.show()
        self._set_enabled(True)
        self._refresh_trim_fields()
        self._update_position_label()
        self.setWindowTitle(f"{Path(path).name} – VidEd")
        self.status.showMessage(
            f"{info.width}×{info.height}  ·  {info.video_codec}  ·  "
            f"{float(info.fps):.3f} fps  ·  {info.frame_count:,} frames  ·  "
            f"{format_frame_time(info.frame_count, info.fps)}"
            f"{'' if info.has_audio else '  ·  no audio'}")
        # Show the first frame.
        QTimer.singleShot(150, lambda: self.seek(0))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.load(urls[0].toLocalFile())

    # ----------------------------------------------------------- playback
    def _one_second(self) -> int:
        return max(1, round(float(self.info.fps))) if self.info else 1

    def toggle_play(self):
        if not self.info:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self._stop_at = None
            self.player.play()

    def play_selection(self):
        if not self.info:
            return
        self.seek(self.timeline.start())
        self._stop_at = self.timeline.end()
        self.player.play()

    _stop_at: int | None = None
    _skip_snap = False

    def seek(self, frame: int):
        if not self.info:
            return
        frame = max(0, min(int(frame), self.info.frame_count - 1))
        self.current_frame = frame
        self.player.setPosition(frame_to_ms(frame, self.info.fps))
        self.timeline.set_playhead(frame)
        self._update_position_label()

    def step(self, frames: int):
        if not self.info:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self._skip_snap = True
            self.player.pause()
        self.seek(self.current_frame + frames)

    def _on_position(self, ms: int):
        if not self.info or self.player.playbackState() != QMediaPlayer.PlayingState:
            return
        frame = ms_to_frame(ms, self.info.fps)
        if self._stop_at is not None and frame >= self._stop_at:
            self.player.pause()
            self._stop_at = None
            self.seek(self.timeline.end() - 1)
            return
        self.current_frame = min(frame, self.info.frame_count - 1)
        self.timeline.set_playhead(self.current_frame)
        self._update_position_label()

    def _on_play_state(self, state):
        self.btn_play.setText("❚❚" if state == QMediaPlayer.PlayingState else "▶")
        if self._skip_snap:
            self._skip_snap = False
        elif state != QMediaPlayer.PlayingState and self.info:
            # Snap the internal position to the frame actually shown.
            self.current_frame = min(ms_to_frame(self.player.position(), self.info.fps),
                                     self.info.frame_count - 1)
            self.timeline.set_playhead(self.current_frame)
            self._update_position_label()

    def _on_player_error(self, _err, msg):
        if msg:
            self.status.showMessage(f"Preview problem: {msg} (export can still work)")

    def _on_handle_drag(self, which: str, frame: int):
        # Show the exact frame under the handle: the first kept frame for the
        # start, the last kept frame for the end.
        self._pending_seek = frame if which == "start" else frame - 1
        if not self.seek_timer.isActive():
            self.seek_timer.start()

    def _flush_seek(self):
        if self._pending_seek is not None:
            self.seek(self._pending_seek)
            self._pending_seek = None

    def _update_position_label(self):
        if not self.info:
            return
        f = self.current_frame
        self.pos_label.setText(
            f"{format_frame_time(f, self.info.fps)}   frame {f:,} / {self.info.frame_count - 1:,}")

    # --------------------------------------------------------------- trim
    def set_start_here(self):
        if self.info:
            if self.current_frame >= self.timeline.end():
                self.timeline.set_end(self.info.frame_count)
            self.timeline.set_start(self.current_frame)

    def set_end_here(self):
        # The frame under the playhead is the last frame kept.
        if self.info:
            if self.current_frame < self.timeline.start():
                self.timeline.set_start(0)
            self.timeline.set_end(self.current_frame + 1)

    def _nudge(self, which: str, delta: int):
        if which == "start":
            f = self.timeline.set_start(self.timeline.start() + delta)
            self.seek(f)
        else:
            f = self.timeline.set_end(self.timeline.end() + delta)
            self.seek(f - 1)

    def _apply_edit(self, which: str, quiet: bool = False):
        if not self.info:
            return
        edit = self.start_edit if which == "start" else self.end_edit
        try:
            frame = parse_to_frame(edit.text(), self.info.fps)
        except TimecodeError as e:
            if not quiet:
                QMessageBox.warning(self, "Invalid timestamp", str(e))
            self._refresh_trim_fields()
            return
        if which == "start":
            if frame >= self.info.frame_count:
                frame = self.info.frame_count - 1
            if frame >= self.timeline.end():
                self.timeline.set_end(self.info.frame_count)
            self.timeline.set_start(frame)
            if not quiet:
                self.seek(self.timeline.start())
        else:
            frame = min(frame, self.info.frame_count)
            if frame <= self.timeline.start():
                if not quiet:
                    QMessageBox.warning(self, "Invalid end", "The end must come after the start.")
                self._refresh_trim_fields()
                return
            self.timeline.set_end(frame)
            if not quiet:
                self.seek(self.timeline.end() - 1)
        self._refresh_trim_fields()

    def _refresh_trim_fields(self):
        if not self.info:
            return
        fps = self.info.fps
        s, e = self.timeline.start(), self.timeline.end()
        self.start_edit.setText(format_frame_time(s, fps))
        self.end_edit.setText(format_frame_time(e, fps))
        self.start_frame_lbl.setText(f"first frame kept: #{s:,}")
        self.end_frame_lbl.setText(f"last frame kept: #{e - 1:,}")
        self.duration_lbl.setText(
            f"<b>Clip length</b><br>{format_frame_time(e - s, fps)}<br>{e - s:,} frames")

    # ------------------------------------------------------------- export
    def export(self):
        if not self.info or self.export_proc:
            return
        try:
            ffmpeg = find_tool("ffmpeg")
        except ToolMissingError as e:
            QMessageBox.critical(self, "FFmpeg not found", str(e))
            return
        trim = TrimRange(self.timeline.start(), self.timeline.end())
        src = Path(self.info.path)
        tag = lambda f: format_frame_time(f, self.info.fps).replace(":", "").replace(".", "_")
        suggested = src.with_name(f"{src.stem}_trim_{tag(trim.start_frame)}-{tag(trim.end_frame)}.mp4")
        out_dir = self.settings.value("export_dir", str(src.parent))
        path, _ = QFileDialog.getSaveFileName(
            self, "Export clip as MP4", str(Path(out_dir) / suggested.name), "MP4 video (*.mp4)")
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        if os.path.abspath(path) == os.path.abspath(self.info.path):
            QMessageBox.warning(self, "VidEd", "Please choose a different file than the source video.")
            return
        self.settings.setValue("export_dir", str(Path(path).parent))
        self.settings.setValue("quality", self.quality.currentText())

        args = build_ffmpeg_args(self.info, trim, path, self.quality.currentText())
        self.player.pause()
        self.export_trim = trim
        self.export_path = path
        self.export_log = []
        proc = QProcess(self)
        proc.setProgram(ffmpeg)
        proc.setArguments(args)
        proc.readyReadStandardOutput.connect(self._on_export_stdout)
        proc.readyReadStandardError.connect(self._on_export_stderr)
        proc.finished.connect(self._on_export_finished)
        proc.errorOccurred.connect(self._on_export_error)
        self.export_proc = proc
        self.progress.setRange(0, trim.frame_count)
        self.progress.setValue(0)
        self.progress.setFormat("Exporting… %p%")
        self.progress.show()
        self.btn_cancel.show()
        self.btn_export.setEnabled(False)
        self.a_export.setEnabled(False)
        self.status.showMessage(f"Exporting to {path}")
        proc.start()

    def _on_export_stdout(self):
        data = bytes(self.export_proc.readAllStandardOutput()).decode(errors="replace")
        for line in data.splitlines():
            if line.startswith("frame="):
                try:
                    self.progress.setValue(min(int(line[6:]), self.export_trim.frame_count))
                except ValueError:
                    pass

    def _on_export_stderr(self):
        data = bytes(self.export_proc.readAllStandardError()).decode(errors="replace")
        self.export_log.extend(data.splitlines())
        self.export_log = self.export_log[-40:]

    def _on_export_error(self, err):
        if err == QProcess.FailedToStart:
            self._finish_export(False, "FFmpeg could not be started.")

    def _on_export_finished(self, code, status):
        if self.export_proc is None:
            return
        ok = status == QProcess.NormalExit and code == 0
        self._finish_export(ok, "\n".join(self.export_log[-12:]))

    def cancel_export(self):
        if self.export_proc:
            proc = self.export_proc
            self.export_proc = None
            proc.kill()
            proc.waitForFinished(3000)
            self._cleanup_partial()
            self._reset_export_ui()
            self.status.showMessage("Export cancelled.", 5000)

    def _finish_export(self, ok: bool, detail: str):
        path = self.export_path
        self.export_proc = None
        self._reset_export_ui()
        if ok:
            self.status.showMessage(f"Exported {path}", 10000)
            box = QMessageBox(self)
            box.setWindowTitle("Export finished")
            box.setText(f"Saved the clip to:\n{path}")
            show = box.addButton("Show in folder", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Ok)
            box.exec()
            if box.clickedButton() is show:
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        else:
            self._cleanup_partial()
            QMessageBox.critical(self, "Export failed", f"FFmpeg reported an error:\n\n{detail}")

    def _cleanup_partial(self):
        if self.export_path and os.path.exists(self.export_path):
            try:
                os.remove(self.export_path)
            except OSError:
                pass

    def _reset_export_ui(self):
        self.progress.hide()
        self.btn_cancel.hide()
        self.btn_export.setEnabled(True)
        self.a_export.setEnabled(True)

    # -------------------------------------------------------------- misc
    def _about(self):
        QMessageBox.about(self, "About VidEd",
                          f"<b>VidEd {__version__}</b><br>A simple video trimmer with "
                          "frame-exact MP4 export.<br>Powered by FFmpeg and Qt.")

    def closeEvent(self, e):
        if self.export_proc:
            if QMessageBox.question(self, "VidEd", "An export is running. Cancel it and quit?") \
                    != QMessageBox.Yes:
                e.ignore()
                return
            self.cancel_export()
        self.player.stop()
        e.accept()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName("VidEd")
    win = MainWindow()
    if "--self-test" in argv[1:]:
        # Used by the Windows build to check the packaged app starts and its
        # Qt Multimedia plugins load. Exits 0 on success.
        win.show()
        QTimer.singleShot(500, app.quit)
        return app.exec()
    win.show()
    if len(argv) > 1 and Path(argv[1]).is_file():
        QTimer.singleShot(0, lambda: win.load(argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
