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
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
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
            y_beam = ry1 + (ry2 - ry1) * (0.5 - 0.5 * math.cos(self._sweep * 2.0 * math.pi))
            beam_col = QColor(col)
            beam_col.setAlpha(150)
            p.setPen(QPen(beam_col, 2.0))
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
