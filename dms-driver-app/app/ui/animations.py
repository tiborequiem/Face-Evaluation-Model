"""Custom QPainter animated widgets & transitions for the Driver Cockpit UI."""

from __future__ import annotations

from collections import deque
import math
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Property,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

from app.styles import get_theme_tokens


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget with crisp fade + subtle slide transition between screens."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._anim_group: Optional[QParallelAnimationGroup] = None
        self._next_widget: Optional[QWidget] = None

    def setCurrentWidgetAnimated(self, widget: QWidget, duration_ms: int = 230) -> None:
        if widget is self.currentWidget():
            return
        if not self.isVisible() or duration_ms <= 0:
            self.setCurrentWidget(widget)
            return

        if self._anim_group is not None:
            self._anim_group.stop()
            self._anim_group = None

        self._next_widget = widget
        super().setCurrentWidget(widget)

        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        effect.setOpacity(0.0)

        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(duration_ms)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)

        def _cleanup() -> None:
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)
            self._anim_group = None

        group.finished.connect(_cleanup)
        self._anim_group = group
        group.start()


class EarWaveformWidget(QWidget):
    """Real-time scrolling Eye Aspect Ratio (EAR) oscilloscope trace with threshold line."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._samples: deque[Optional[float]] = deque([None] * 60, maxlen=60)
        self._threshold: float = 0.20
        self._theme: str = "light"
        self._pulse_phase: float = 0.0
        self.setMinimumHeight(54)
        self.setMaximumHeight(60)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def reset(self) -> None:
        self._samples = deque([None] * 60, maxlen=60)
        self._pulse_phase = 0.0
        self.update()

    def push_sample(self, ear: Optional[float], threshold: float) -> None:
        self._samples.append(None if ear is None else float(ear))
        self._threshold = float(threshold)
        self._pulse_phase = (self._pulse_phase + 0.35) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = get_theme_tokens(self._theme)

        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(t["border"]), 1.0))
        p.setBrush(QColor(t["bg_subtle"]))
        p.drawRoundedRect(rect, 7, 7)

        pad_x, pad_y = 8.0, 8.0
        plot = rect.adjusted(pad_x, pad_y, -pad_x, -pad_y)
        if plot.width() <= 10 or plot.height() <= 10:
            return

        y_min, y_max = 0.05, 0.45

        def to_y(val: float) -> float:
            clamped = max(y_min, min(y_max, val))
            frac = (clamped - y_min) / (y_max - y_min)
            return plot.bottom() - frac * plot.height()

        # Subtle reference band below threshold
        thresh_y = to_y(self._threshold)
        danger_rect = QRectF(plot.left(), thresh_y, plot.width(), max(0.0, plot.bottom() - thresh_y))
        danger_fill = QColor(t["alert"])
        danger_fill.setAlpha(24 if self._theme == "light" else 38)
        p.fillRect(danger_rect, danger_fill)

        # Threshold dashed line
        thresh_pen = QPen(QColor(t["alert"]), 1.2, Qt.PenStyle.DashLine)
        p.setPen(thresh_pen)
        p.drawLine(QPointF(plot.left(), thresh_y), QPointF(plot.right(), thresh_y))

        # Build path over valid samples
        samples = list(self._samples)
        n = len(samples)
        step_x = plot.width() / max(1, n - 1)
        path = QPainterPath()
        fill_path = QPainterPath()
        started = False
        last_pt: Optional[QPointF] = None
        last_val: Optional[float] = None
        segment_start_x = plot.left()

        for i, val in enumerate(samples):
            x = plot.left() + i * step_x
            if val is None:
                started = False
                continue
            y = to_y(val)
            pt = QPointF(x, y)
            if not started:
                path.moveTo(pt)
                fill_path.moveTo(QPointF(x, plot.bottom()))
                fill_path.lineTo(pt)
                segment_start_x = x
                started = True
            else:
                path.lineTo(pt)
                fill_path.lineTo(pt)
            last_pt = pt
            last_val = val

        if last_pt is not None and last_val is not None:
            is_low = last_val < self._threshold
            line_col = QColor(t["alert"] if is_low else t["accent"])
            grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
            c_top = QColor(line_col)
            c_top.setAlpha(55)
            c_bot = QColor(line_col)
            c_bot.setAlpha(4)
            grad.setColorAt(0.0, c_top)
            grad.setColorAt(1.0, c_bot)
            fill_path.lineTo(QPointF(last_pt.x(), plot.bottom()))
            fill_path.lineTo(QPointF(segment_start_x, plot.bottom()))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawPath(fill_path)

            p.setPen(QPen(line_col, 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

            # Pulsing live endpoint dot
            pulse_r = 3.2 + 1.1 * (0.5 + 0.5 * math.sin(self._pulse_phase))
            halo = QColor(line_col)
            halo.setAlpha(75)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            p.drawEllipse(last_pt, pulse_r + 2.5, pulse_r + 2.5)
            p.setBrush(line_col)
            p.drawEllipse(last_pt, 3.0, 3.0)
        else:
            p.setPen(QColor(t["ink_muted"]))
            p.setFont(QFont("IBM Plex Mono", 9))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "Waiting for EAR trace...")


class HeadPoseCompassWidget(QWidget):
    """Animated circular head orientation reticle showing smoothed Pitch & Yaw within safe corridor."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._target_pitch = 0.0
        self._target_yaw = 0.0
        self._curr_pitch = 0.0
        self._curr_yaw = 0.0
        self._has_pose = False
        self._distracted = False
        self._theme = "light"
        self.setFixedSize(70, 70)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_pose(self, angles: Optional[tuple[float, float, float]], distracted: bool = False) -> None:
        self._distracted = distracted
        if angles is None:
            self._has_pose = False
            self._target_pitch = 0.0
            self._target_yaw = 0.0
        else:
            self._has_pose = True
            self._target_pitch = max(-45.0, min(45.0, float(angles[0])))
            self._target_yaw = max(-45.0, min(45.0, float(angles[1])))
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        dp = self._target_pitch - self._curr_pitch
        dy = self._target_yaw - self._curr_yaw
        if abs(dp) < 0.15 and abs(dy) < 0.15:
            self._curr_pitch = self._target_pitch
            self._curr_yaw = self._target_yaw
            self._timer.stop()
        else:
            self._curr_pitch += dp * 0.28
            self._curr_yaw += dy * 0.28
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = get_theme_tokens(self._theme)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = min(cx, cy) - 4.0

        # Outer ring
        p.setPen(QPen(QColor(t["border"]), 1.5))
        p.setBrush(QColor(t["bg_subtle"]))
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Crosshair
        hair_col = QColor(t["border"])
        p.setPen(QPen(hair_col, 1.0))
        p.drawLine(QPointF(cx - r + 5, cy), QPointF(cx + r - 5, cy))
        p.drawLine(QPointF(cx, cy - r + 5), QPointF(cx, cy + r - 5))

        # Safe corridor inner box/circle (~25 deg)
        safe_r = r * (25.0 / 45.0)
        safe_pen = QPen(QColor(t["ok"] if not self._distracted else t["warn"]), 1.2, Qt.PenStyle.DotLine)
        p.setPen(safe_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), safe_r, safe_r)

        if self._has_pose:
            dx = (self._curr_yaw / 45.0) * (r - 6.0)
            dy = (self._curr_pitch / 45.0) * (r - 6.0)
            dot_pt = QPointF(cx + dx, cy + dy)
            dot_col = QColor(t["alert"] if self._distracted else t["ok"])
            halo = QColor(dot_col)
            halo.setAlpha(65)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            p.drawEllipse(dot_pt, 8.0, 8.0)
            p.setBrush(dot_col)
            p.drawEllipse(dot_pt, 4.2, 4.2)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["ink_muted"]))
            p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)


class VoiceWaveWidget(QWidget):
    """Animated 5-bar equalizer indicator active while spoken voice warnings play."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._active = False
        self._phase = 0.0
        self._color = QColor("#2563EB")
        self.setFixedSize(28, 18)
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._step)

    def set_active(self, active: bool, color: str = "#DC2626") -> None:
        self._active = bool(active)
        self._color = QColor(color)
        if self._active:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def stop(self) -> None:
        self._timer.stop()
        self._active = False

    def _step(self) -> None:
        self._phase += 0.42
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n_bars = 5
        bar_w = 3.0
        gap = 2.5
        total_w = n_bars * bar_w + (n_bars - 1) * gap
        start_x = (self.width() - total_w) / 2.0
        mid_y = self.height() / 2.0

        p.setPen(Qt.PenStyle.NoPen)
        col = QColor(self._color if self._active else "#94A3B8")
        p.setBrush(col)

        for i in range(n_bars):
            if self._active:
                amp = 0.25 + 0.75 * abs(math.sin(self._phase + i * 0.85))
                h = max(4.0, amp * (self.height() - 2.0))
            else:
                h = 4.0 if i in (0, 4) else (7.0 if i in (1, 3) else 10.0)
            x = start_x + i * (bar_w + gap)
            p.drawRoundedRect(QRectF(x, mid_y - h / 2.0, bar_w, h), 1.5, 1.5)


class BiometricScanOverlay(QWidget):
    """Animated corner reticle & horizontal sweep beam overlaid on camera previews during face scan."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._scanning = False
        self._status = "idle"  # idle | warn | ok | alert
        self._sweep = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_state(self, scanning: bool, status: str = "idle") -> None:
        self._scanning = bool(scanning)
        self._status = status
        if self._scanning:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def stop(self) -> None:
        self._timer.stop()
        self._scanning = False

    def _tick(self) -> None:
        self._sweep = (self._sweep + 0.025) % 1.0
        self._pulse = (self._pulse + 0.14) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._scanning and self._status == "idle":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        color_map = {
            "ok": QColor("#22C55E"),
            "warn": QColor("#F59E0B"),
            "alert": QColor("#EF4444"),
            "idle": QColor("#3B82F6"),
        }
        col = color_map.get(self._status, QColor("#3B82F6"))
        alpha = int(195 + 55 * math.sin(self._pulse)) if self._scanning else 220
        col.setAlpha(max(120, min(255, alpha)))

        w, h = self.width(), self.height()
        rx1, ry1 = w * 0.25, h * 0.14
        rx2, ry2 = w * 0.75, h * 0.86
        c_len = min(w, h) * 0.08

        pen = QPen(col, 2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)

        # 4 corner brackets
        # Top-left
        p.drawLine(QPointF(rx1, ry1), QPointF(rx1 + c_len, ry1))
        p.drawLine(QPointF(rx1, ry1), QPointF(rx1, ry1 + c_len))
        # Top-right
        p.drawLine(QPointF(rx2, ry1), QPointF(rx2 - c_len, ry1))
        p.drawLine(QPointF(rx2, ry1), QPointF(rx2, ry1 + c_len))
        # Bottom-left
        p.drawLine(QPointF(rx1, ry2), QPointF(rx1 + c_len, ry2))
        p.drawLine(QPointF(rx1, ry2), QPointF(rx1, ry2 - c_len))
        # Bottom-right
        p.drawLine(QPointF(rx2, ry2), QPointF(rx2 - c_len, ry2))
        p.drawLine(QPointF(rx2, ry2), QPointF(rx2, ry2 - c_len))

        if self._scanning:
            cx, cy = w * 0.5, h * 0.5
            max_r = min(w, h) * 0.34
            for ring_idx in range(2):
                phase = (self._sweep + ring_idx * 0.5) % 1.0
                r = max_r * (0.35 + 0.65 * phase)
                ring_col = QColor(col)
                ring_col.setAlpha(int(120 * (1.0 - phase)))
                p.setPen(QPen(ring_col, 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(cx, cy), r, r)

            y_beam = ry1 + (ry2 - ry1) * (0.5 - 0.5 * math.cos(self._sweep * 2.0 * math.pi))
            beam_grad = QLinearGradient(rx1 + 6, y_beam, rx2 - 6, y_beam)
            edge_col = QColor(col)
            edge_col.setAlpha(0)
            mid_col = QColor(col)
            mid_col.setAlpha(185)
            beam_grad.setColorAt(0.0, edge_col)
            beam_grad.setColorAt(0.5, mid_col)
            beam_grad.setColorAt(1.0, edge_col)
            p.setPen(QPen(beam_grad, 2.2))
            p.drawLine(QPointF(rx1 + 6, y_beam), QPointF(rx2 - 6, y_beam))


class SafetyScoreRingWidget(QWidget):
    """Animated circular Safety Score ring gauge (0 -> final score) for Post-Drive Receipt."""

    def __init__(
        self,
        score: Optional[float],
        grade: str = "--",
        theme: str = "light",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._target_score = 0.0 if score is None else max(0.0, min(100.0, float(score)))
        self._has_score = score is not None
        self._grade = grade or "--"
        self._theme = theme
        self._progress = 0.0
        self.setFixedSize(144, 144)

        self._anim = QPropertyAnimation(self, b"progress", self)
        self._anim.setDuration(680)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(self._target_score)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def start_animation(self) -> None:
        if not self._has_score:
            self._progress = 0.0
            self.update()
            return
        self._anim.stop()
        self._anim.start()

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, val: float) -> None:
        self._progress = float(val)
        self.update()

    progress = Property(float, get_progress, set_progress)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = get_theme_tokens(self._theme)

        rect = QRectF(12, 12, self.width() - 24, self.height() - 24)
        track_pen = QPen(QColor(t["border"]), 10.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawArc(rect, 0, 360 * 16)

        if self._has_score:
            if self._target_score >= 90:
                col = QColor(t["ok"])
            elif self._target_score >= 70:
                col = QColor(t["accent"])
            elif self._target_score >= 55:
                col = QColor(t["warn"])
            else:
                col = QColor(t["alert"])

            arc_pen = QPen(col, 10.0)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            span = int(round(-(self._progress / 100.0) * 360.0 * 16.0))
            p.drawArc(rect, 90 * 16, span)

        p.setPen(QColor(t["ink"]))
        p.setFont(QFont("IBM Plex Mono", 22, QFont.Weight.Bold))
        score_txt = f"{self._progress:.0f}" if self._has_score else "--"
        p.drawText(rect.adjusted(0, -10, 0, -10), Qt.AlignmentFlag.AlignCenter, score_txt)

        p.setPen(QColor(t["ink_sec"]))
        p.setFont(QFont("IBM Plex Sans", 10, QFont.Weight.DemiBold))
        p.drawText(rect.adjusted(0, 22, 0, 22), Qt.AlignmentFlag.AlignCenter, f"GRADE {self._grade}")


class EcgPulseWaveformWidget(QWidget):
    """Real-time phosphor ECG P-QRS-T trace synced to cabin sensor heart rate & clinical tier."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(46)
        self.setMaximumHeight(58)
        self._theme = "light"
        self._bpm = 72.0
        self._level = "normal"  # normal | caution | critical | off
        self._samples: deque[float] = deque([0.0] * 108, maxlen=108)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_vitals(self, bpm: float, level: str = "normal") -> None:
        self._bpm = max(38.0, min(195.0, float(bpm))) if level != "off" else 0.0
        self._level = str(level or "normal").lower()
        if self._level == "off":
            self._samples.append(0.0)
            self._timer.stop()
        elif not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self) -> None:
        self._timer.stop()

    @staticmethod
    def _pqrst(u: float) -> float:
        """Evaluate synthetic normalized P-QRS-T cardiac deflection for phase u in [0, 1)."""
        def _gauss(x: float, mu: float, sigma: float) -> float:
            d = (x - mu) / sigma
            return math.exp(-0.5 * d * d)

        p = 0.16 * _gauss(u, 0.16, 0.032)
        q = -0.18 * _gauss(u, 0.28, 0.012)
        r = 1.00 * _gauss(u, 0.31, 0.011)
        s = -0.32 * _gauss(u, 0.34, 0.013)
        t = 0.28 * _gauss(u, 0.56, 0.048)
        return p + q + r + s + t

    def _tick(self) -> None:
        if self._level == "off" or self._bpm <= 0:
            self._samples.append(0.0)
        else:
            beats_per_sec = self._bpm / 60.0
            self._phase = (self._phase + beats_per_sec * 0.033) % 1.0
            self._samples.append(self._pqrst(self._phase))
        self.update()

    def paintEvent(self, _event) -> None:
        t = get_theme_tokens(self._theme)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        bg = QColor(t["bg_subtle"])
        border = QColor(t["border"])
        p.setBrush(bg)
        p.setPen(QPen(border, 1))
        p.drawRoundedRect(rect, 8, 8)

        # Subtle clinical monitor baseline & dashed grid
        mid_y = rect.center().y() + 4
        grid_pen = QPen(border, 0.8, Qt.PenStyle.DotLine)
        p.setPen(grid_pen)
        p.drawLine(rect.left() + 6, int(mid_y), rect.right() - 6, int(mid_y))

        color_map = {
            "normal": QColor(t["ok"]),
            "caution": QColor(t["warn"]),
            "critical": QColor(t["alert"]),
            "off": QColor(t["ink_muted"]),
        }
        trace_col = color_map.get(self._level, QColor(t["ok"]))

        vals = list(self._samples)
        n = len(vals)
        if n < 2:
            return
        usable_w = max(10, rect.width() - 16)
        amp_up = max(8.0, (rect.height() - 14) * 0.62)
        x0 = rect.left() + 8

        path = QPainterPath()
        pts: list[QPointF] = []
        for idx, v in enumerate(vals):
            x = x0 + (idx / (n - 1)) * usable_w
            y = mid_y - v * amp_up
            y = max(rect.top() + 4.0, min(rect.bottom() - 4.0, y))
            pt = QPointF(x, y)
            pts.append(pt)
            if idx == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)

        # Soft glow under-stroke + phosphor fade-tail gradient
        grad = QLinearGradient(x0, mid_y, x0 + usable_w, mid_y)
        tail = QColor(trace_col)
        tail.setAlpha(45)
        head = QColor(trace_col)
        head.setAlpha(245)
        grad.setColorAt(0.0, tail)
        grad.setColorAt(0.65, trace_col)
        grad.setColorAt(1.0, head)

        glow = QColor(trace_col)
        glow.setAlpha(65)
        p.setPen(QPen(glow, 4.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)

        p.setPen(QPen(grad, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)

        # Leading active phosphor beam dot
        last_pt = pts[-1]
        p.setPen(Qt.PenStyle.NoPen)
        halo = QColor(trace_col)
        halo.setAlpha(110)
        p.setBrush(halo)
        p.drawEllipse(last_pt, 5.2, 5.2)
        p.setBrush(QColor(trace_col))
        p.drawEllipse(last_pt, 2.7, 2.7)


class SpeedometerArcGaugeWidget(QWidget):
    """240-degree automotive speed dial with eased needle and live km/h readout."""

    def __init__(self, parent: Optional[QWidget] = None, max_speed: float = 140.0) -> None:
        super().__init__(parent)
        self.setMinimumSize(102, 86)
        self.setMaximumSize(128, 98)
        self._theme = "light"
        self._max_speed = max(60.0, float(max_speed))
        self._target_speed = 0.0
        self._display_speed = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_speed(self, speed_kmh: float) -> None:
        self._target_speed = max(0.0, min(self._max_speed, float(speed_kmh or 0.0)))
        if abs(self._target_speed - self._display_speed) > 0.15 and not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        diff = self._target_speed - self._display_speed
        if abs(diff) > 0.15:
            self._display_speed += diff * 0.20
            self.update()
        elif self._display_speed != self._target_speed:
            self._display_speed = self._target_speed
            self.update()

    def paintEvent(self, _event) -> None:
        t = get_theme_tokens(self._theme)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        side = min(self.width(), self.height()) - 12
        if side < 40:
            return
        cx = self.width() * 0.5
        cy = self.height() * 0.56
        radius = side * 0.44
        arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

        # Qt drawArc uses counter-clockwise degrees starting at 3 o'clock:
        # 210 deg = bottom-left (~8 o'clock), sweeping -240 deg clockwise to -30 deg (~4 o'clock).
        start_deg = 210.0
        span_total = -240.0
        ratio = max(0.0, min(1.0, self._display_speed / self._max_speed))

        # Track
        track_pen = QPen(QColor(t["border"]), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawArc(arc_rect, int(start_deg * 16), int(span_total * 16))

        # Speed ticks
        for idx in range(9):
            frac = idx / 8.0
            deg = start_deg + span_total * frac
            rad = math.radians(deg)
            r_in = radius - 8.5 if idx % 2 == 0 else radius - 6.0
            r_out = radius - 2.0
            pt1 = QPointF(cx + r_in * math.cos(rad), cy - r_in * math.sin(rad))
            pt2 = QPointF(cx + r_out * math.cos(rad), cy - r_out * math.sin(rad))
            p.setPen(QPen(QColor(t["ink_muted"]), 1.4 if idx % 2 == 0 else 1.0))
            p.drawLine(pt1, pt2)

        # Active illuminated arc
        if ratio > 0.01:
            if self._display_speed >= 105:
                arc_col = QColor(t["alert"])
            elif self._display_speed >= 80:
                arc_col = QColor(t["warn"])
            else:
                arc_col = QColor(t["accent"])
            glow = QColor(arc_col)
            glow.setAlpha(60)
            p.setPen(QPen(glow, 9.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, int(start_deg * 16), int(span_total * ratio * 16))
            p.setPen(QPen(arc_col, 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, int(start_deg * 16), int(span_total * ratio * 16))

        # Needle tip marker
        needle_deg = start_deg + span_total * ratio
        n_rad = math.radians(needle_deg)
        p.setPen(QPen(QColor(t["ink"]), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(
            QPointF(cx + (radius - 13.0) * math.cos(n_rad), cy - (radius - 13.0) * math.sin(n_rad)),
            QPointF(cx + (radius + 1.0) * math.cos(n_rad), cy - (radius + 1.0) * math.sin(n_rad)),
        )

        # Digital tabular readout
        p.setPen(QColor(t["ink"]))
        p.setFont(QFont("IBM Plex Mono", 14, QFont.Weight.Bold))
        p.drawText(
            QRectF(cx - 34, cy - 12, 68, 22),
            Qt.AlignmentFlag.AlignCenter,
            f"{int(round(self._display_speed))}",
        )
        p.setPen(QColor(t["ink_muted"]))
        p.setFont(QFont("IBM Plex Sans", 7, QFont.Weight.DemiBold))
        p.drawText(QRectF(cx - 34, cy + 8, 68, 14), Qt.AlignmentFlag.AlignCenter, "KM/H")


class CockpitAlertAuraOverlay(QWidget):
    """Animated camera HUD overlay: orbital startup calibration halo + alert perimeter aura."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._theme = "dark"
        self._calibrating = False
        self._cal_progress = 0.0
        self._alert_level = "none"  # none | warn | critical
        self._angle = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_calibration(self, active: bool, progress: float = 0.0) -> None:
        self._calibrating = bool(active)
        self._cal_progress = max(0.0, min(1.0, float(progress)))
        self._sync_timer()

    def set_alert(self, level: str) -> None:
        self._alert_level = str(level or "none").lower()
        self._sync_timer()

    def _sync_timer(self) -> None:
        active = self._calibrating or self._alert_level in ("warn", "critical")
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()
        self.update()

    def stop(self) -> None:
        self._timer.stop()
        self._calibrating = False
        self._alert_level = "none"

    def _tick(self) -> None:
        self._angle = (self._angle + 3.2) % 360.0
        self._pulse = (self._pulse + 0.16) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._calibrating and self._alert_level == "none":
            return
        t = get_theme_tokens(self._theme)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if w < 40 or h < 40:
            return

        # 1. Breathing HUD perimeter aura during active driving alert or critical vitals
        if self._alert_level in ("warn", "critical"):
            base_col = QColor(t["alert"] if self._alert_level == "critical" else t["warn"])
            breath = 0.55 + 0.45 * math.sin(self._pulse)
            border_alpha = int((145 if self._alert_level == "critical" else 95) * breath + 45)
            frame_col = QColor(base_col)
            frame_col.setAlpha(max(50, min(230, border_alpha)))
            p.setPen(QPen(frame_col, 3.2 if self._alert_level == "critical" else 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(4.0, 4.0, w - 8.0, h - 8.0), 8.0, 8.0)

            # Subtle inner corner vignette glow
            rad_grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.62)
            clear = QColor(base_col)
            clear.setAlpha(0)
            edge = QColor(base_col)
            edge.setAlpha(int((55 if self._alert_level == "critical" else 30) * breath))
            rad_grad.setColorAt(0.68, clear)
            rad_grad.setColorAt(1.0, edge)
            p.fillRect(self.rect(), rad_grad)

        # 2. Orbital calibration radar halo centered over driver face zone
        if self._calibrating:
            accent = QColor(t["accent"])
            cx, cy = w * 0.5, h * 0.46
            r = min(w, h) * 0.24
            ring_rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)

            track = QColor(accent)
            track.setAlpha(60)
            p.setPen(QPen(track, 2.0, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(ring_rect)

            # Sweeping conical radar shimmer
            sweep_grad = QConicalGradient(QPointF(cx, cy), -self._angle)
            c_head = QColor(accent)
            c_head.setAlpha(155)
            c_tail = QColor(accent)
            c_tail.setAlpha(0)
            sweep_grad.setColorAt(0.0, c_head)
            sweep_grad.setColorAt(0.28, c_tail)
            sweep_grad.setColorAt(1.0, c_tail)
            p.setPen(QPen(sweep_grad, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring_rect, 0, 360 * 16)

            # Actual calibration progress outer arc
            prog_rect = ring_rect.adjusted(-7, -7, 7, 7)
            prog_col = QColor(t["ok"])
            prog_col.setAlpha(210)
            p.setPen(QPen(prog_col, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(prog_rect, 90 * 16, -int(self._cal_progress * 360 * 16))

