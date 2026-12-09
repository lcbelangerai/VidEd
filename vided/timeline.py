"""The trim timeline: a track with start/end handles and a playhead.

Drag the handles inward to choose the part to keep. Scroll the mouse wheel to
zoom in around the pointer (down to single frames, so long videos can still be
trimmed precisely), and drag with the middle button or Shift+drag to pan.
"""

from __future__ import annotations

from fractions import Fraction

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from vided.timecode import format_frame_time

HANDLE_W = 12
RULER_H = 18
MARGIN = HANDLE_W


class TrimTimeline(QWidget):
    startChanged = Signal(int)
    endChanged = Signal(int)
    seekRequested = Signal(int)
    handleDragged = Signal(str, int)  # "start"/"end", frame (for live preview)
    dragFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(84)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self._fps = Fraction(25)
        self._frames = 0          # total frame count
        self._start = 0           # first kept frame
        self._end = 0             # exclusive end frame
        self._playhead = 0
        self._view0 = 0.0         # visible range in frames [view0, view1]
        self._view1 = 1.0
        self._drag = None         # "start" | "end" | "playhead" | "pan"
        self._pan_origin = None
        self._hover = None

    # ---- data -----------------------------------------------------------
    def set_media(self, frame_count: int, fps: Fraction):
        self._frames = max(1, frame_count)
        self._fps = fps
        self._start, self._end, self._playhead = 0, self._frames, 0
        self.zoom_fit()

    def has_media(self) -> bool:
        return self._frames > 0

    def start(self) -> int:
        return self._start

    def end(self) -> int:
        return self._end

    def set_start(self, frame: int, emit=True):
        frame = max(0, min(int(frame), self._end - 1))
        if frame != self._start:
            self._start = frame
            self.update()
            if emit:
                self.startChanged.emit(frame)
        return self._start

    def set_end(self, frame: int, emit=True):
        frame = max(self._start + 1, min(int(frame), self._frames))
        if frame != self._end:
            self._end = frame
            self.update()
            if emit:
                self.endChanged.emit(frame)
        return self._end

    def set_playhead(self, frame: int):
        frame = max(0, min(int(frame), self._frames - 1))
        if frame != self._playhead:
            self._playhead = frame
            # Keep the playhead in view while playing when zoomed in.
            span = self._view1 - self._view0
            if self._drag is None and not (self._view0 <= frame <= self._view1):
                self._set_view(frame - span * 0.1, span)
            self.update()

    # ---- zoom / view ----------------------------------------------------
    def zoom_fit(self):
        self._view0, self._view1 = 0.0, float(self._frames)
        self.update()

    def zoom_to_selection(self):
        pad = max(5, (self._end - self._start) * 0.05)
        self._set_view(self._start - pad, (self._end - self._start) + 2 * pad)

    def zoom(self, factor: float, anchor_frame: float | None = None):
        if anchor_frame is None:
            anchor_frame = self._playhead
        span = self._view1 - self._view0
        new_span = span * factor
        rel = (anchor_frame - self._view0) / span if span else 0.5
        self._set_view(anchor_frame - rel * new_span, new_span)

    def _set_view(self, v0: float, span: float):
        min_span = max(10.0, self._track_width() / 40.0)  # ~40 px per frame max
        span = max(min_span, min(span, float(self._frames)))
        v0 = max(0.0, min(v0, self._frames - span))
        self._view0, self._view1 = v0, v0 + span
        self.update()

    # ---- geometry -------------------------------------------------------
    def _track_width(self) -> float:
        return max(1.0, self.width() - 2 * MARGIN)

    def _track_rect(self) -> QRectF:
        return QRectF(MARGIN, RULER_H + 4, self._track_width(),
                      self.height() - RULER_H - 10)

    def _x(self, frame: float) -> float:
        span = self._view1 - self._view0
        return MARGIN + (frame - self._view0) / span * self._track_width()

    def _frame(self, x: float) -> float:
        span = self._view1 - self._view0
        return self._view0 + (x - MARGIN) / self._track_width() * span

    def _hit(self, pos: QPointF) -> str | None:
        r = self._track_rect()
        xs, xe = self._x(self._start), self._x(self._end)
        if r.top() - 4 <= pos.y() <= r.bottom() + 4:
            # The end handle sits outside the range, the start handle inside,
            # so they stay grabbable even when they touch.
            if xe <= pos.x() <= xe + HANDLE_W:
                return "end"
            if xs - HANDLE_W <= pos.x() <= xs:
                return "start"
        return None

    # ---- painting -------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        p.fillRect(self.rect(), pal.window())
        if not self._frames:
            return
        r = self._track_rect()

        self._paint_ruler(p)

        # Whole track (discarded parts are dimmed).
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 60, 66))
        p.drawRoundedRect(r, 4, 4)

        xs = max(r.left(), self._x(self._start))
        xe = min(r.right(), self._x(self._end))
        if xe > xs:
            keep = QRectF(xs, r.top(), xe - xs, r.height())
            p.setBrush(QColor(52, 120, 210))
            p.drawRect(keep)

        # Handles.
        for which, x in (("start", self._x(self._start)), ("end", self._x(self._end))):
            if x < r.left() - HANDLE_W or x > r.right() + HANDLE_W:
                continue
            hot = self._drag == which or self._hover == which
            color = QColor(255, 196, 0) if hot else QColor(245, 175, 30)
            hx = x - HANDLE_W if which == "start" else x
            hr = QRectF(hx, r.top() - 3, HANDLE_W, r.height() + 6)
            p.setBrush(color)
            p.setPen(QPen(QColor(30, 30, 30), 1))
            path = QPainterPath()
            path.addRoundedRect(hr, 3, 3)
            p.drawPath(path)
            p.setPen(QPen(QColor(40, 40, 40), 1.5))
            cx = hr.center().x()
            p.drawLine(QPointF(cx - 2, hr.center().y() - 6), QPointF(cx - 2, hr.center().y() + 6))
            p.drawLine(QPointF(cx + 2, hr.center().y() - 6), QPointF(cx + 2, hr.center().y() + 6))

        # Playhead.
        xp = self._x(self._playhead)
        if r.left() - 1 <= xp <= r.right() + 1:
            p.setPen(QPen(QColor(235, 64, 52), 2))
            p.drawLine(QPointF(xp, 2), QPointF(xp, self.height() - 2))
            p.setBrush(QColor(235, 64, 52))
            p.setPen(Qt.NoPen)
            tri = QPainterPath()
            tri.moveTo(xp - 5, 2)
            tri.lineTo(xp + 5, 2)
            tri.lineTo(xp, 9)
            tri.closeSubpath()
            p.drawPath(tri)

    def _paint_ruler(self, p: QPainter):
        span_frames = self._view1 - self._view0
        span_s = span_frames / float(self._fps)
        px_per_s = self._track_width() / span_s if span_s else 1
        steps = [1 / float(self._fps), 0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120,
                 300, 600, 900, 1800, 3600, 7200]
        step = next((s for s in steps if s * px_per_s >= 90), steps[-1])
        font = QFont(self.font())
        font.setPointSizeF(max(7.0, font.pointSizeF() - 1.5))
        p.setFont(font)
        p.setPen(self.palette().color(self.foregroundRole()))
        t0 = self._view0 / float(self._fps)
        t = (int(t0 / step)) * step
        t1 = self._view1 / float(self._fps)
        while t <= t1 + 1e-9:
            frame = round(t * float(self._fps))
            x = self._x(frame)
            if x >= MARGIN - 1:
                p.drawLine(QPointF(x, RULER_H - 4), QPointF(x, RULER_H + 2))
                label = format_frame_time(frame, self._fps)
                if step >= 1:
                    label = label[:-4]  # drop milliseconds on coarse scales
                if self._frames / float(self._fps) < 3600:
                    label = label[3:]  # drop the hours field for short videos
                if x + 3 + p.fontMetrics().horizontalAdvance(label) <= self.width():
                    p.drawText(QPointF(x + 3, RULER_H - 5), label)
            t += step

    # ---- mouse ----------------------------------------------------------
    def mousePressEvent(self, e):
        if not self._frames:
            return
        pos = e.position()
        if e.button() == Qt.MiddleButton or (
                e.button() == Qt.LeftButton and e.modifiers() & Qt.ShiftModifier):
            self._drag = "pan"
            self._pan_origin = (pos.x(), self._view0)
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        hit = self._hit(pos)
        if hit:
            self._drag = hit
        else:
            self._drag = "playhead"
            self._seek_to_x(pos.x())
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag == "pan":
            x0, v0 = self._pan_origin
            frames_per_px = (self._view1 - self._view0) / self._track_width()
            self._set_view(v0 - (pos.x() - x0) * frames_per_px, self._view1 - self._view0)
        elif self._drag == "start":
            f = self.set_start(round(self._frame(pos.x())))
            self.handleDragged.emit("start", f)
        elif self._drag == "end":
            f = self.set_end(round(self._frame(pos.x())))
            self.handleDragged.emit("end", f)
        elif self._drag == "playhead":
            self._seek_to_x(pos.x())
        else:
            hit = self._hit(pos)
            if hit != self._hover:
                self._hover = hit
                self.setCursor(Qt.SizeHorCursor if hit else Qt.ArrowCursor)
                self.update()

    def mouseReleaseEvent(self, e):
        was = self._drag
        self._drag = None
        self.setCursor(Qt.SizeHorCursor if self._hit(e.position()) else Qt.ArrowCursor)
        if was in ("start", "end"):
            self.dragFinished.emit()
        self.update()

    def wheelEvent(self, e):
        if not self._frames:
            return
        delta = e.angleDelta().y() or e.angleDelta().x()
        if not delta:
            return
        factor = 0.8 ** (delta / 120)
        self.zoom(factor, self._frame(e.position().x()))
        e.accept()

    def _seek_to_x(self, x: float):
        f = max(0, min(int(self._frame(x)), self._frames - 1))
        self._playhead = f
        self.update()
        self.seekRequested.emit(f)
