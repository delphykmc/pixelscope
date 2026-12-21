"""Non-modal, layout-independent indicator for stale analysis previews."""

from __future__ import annotations

from typing import Any, cast

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QPen, QShowEvent
from PySide6.QtWidgets import QWidget


class AnalysisActivityOverlay(QWidget):
    """Show a small delayed spinner without intercepting input or resizing content."""

    def __init__(self, anchor: QWidget, *, header_slot: bool = False) -> None:
        super().__init__(anchor)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Updating analysis — previous result")
        self.setFixedSize(104, 26)
        self._header_slot = header_slot
        self._pending = False
        self._angle = 0
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(80)
        cast(Any, self._delay).timeout.connect(self._reveal)
        self._animation = QTimer(self)
        self._animation.setInterval(80)
        cast(Any, self._animation).timeout.connect(self._advance)
        anchor.installEventFilter(self)
        self.hide()

    @property
    def pending(self) -> bool:
        return self._pending

    def set_pending(self, pending: bool) -> None:
        if pending == self._pending:
            return
        self._pending = pending
        if pending:
            self._delay.start()
        else:
            self._delay.stop()
            self._animation.stop()
            self.hide()

    def _position(self) -> None:
        anchor = self.parentWidget()
        if anchor is not None:
            if self._header_slot:
                self.move(
                    max(0, anchor.width() - self.width()),
                    max(0, (anchor.height() - self.height()) // 2),
                )
            else:
                self.move(max(0, anchor.width() - self.width() - 10), 5)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._position()
        return super().eventFilter(watched, event)

    def _reveal(self) -> None:
        if self._pending:
            self._position()
            self.show()
            self.raise_()
            if self.isVisible():
                self._animation.start()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if self._pending:
            self.raise_()
            self._animation.start()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._animation.stop()
        super().hideEvent(event)

    def _advance(self) -> None:
        self._angle = (self._angle - 45) % 360
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(35, 39, 45, 225))
        painter.drawRoundedRect(QRectF(self.rect()), 5, 5)
        pen = QPen(QColor(230, 234, 238), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QRectF(8, 7, 12, 12), self._angle * 16, 250 * 16)
        painter.drawText(QRectF(26, 0, 76, 26), Qt.AlignmentFlag.AlignVCenter, "Updating…")
