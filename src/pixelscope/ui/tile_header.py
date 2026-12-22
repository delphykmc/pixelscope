from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLayout,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from pixelscope.core.image_document import ImageDocument
from pixelscope.ui.design_tokens import TOKENS, tile_header_style
from pixelscope.ui.toolbar_icons import toolbar_icon


class TileHeader(QWidget):
    focus_requested = Signal()
    navigation_requested = Signal(str)
    pick_requested = Signal(bool)
    edit_tag_requested = Signal(object)
    COMPACT_WIDTH = 480
    COMPACT_EXIT_WIDTH = COMPACT_WIDTH + 32
    REVIEW_ROLE_WIDTH = 60

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tileHeader")
        self.setFixedHeight(32)
        self.setMinimumWidth(0)
        self.setStyleSheet(tile_header_style())
        self._compat_text = ""
        self._full_name = ""
        self._display_name = ""
        self._tag_folder: Path | None = None
        self._navigation_count = 0
        self._compact = False

        self.badge = QLabel("1")
        self.badge.setObjectName("slotBadge")
        self.name = QLabel()
        self.name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.name.setMinimumWidth(0)
        self.name.setToolTip("")

        self.difference_reference = QWidget()
        self.difference_reference.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.difference_reference.setMinimumWidth(0)
        difference_layout = QHBoxLayout(self.difference_reference)
        difference_layout.setContentsMargins(0, 0, 0, 0)
        difference_layout.setSpacing(TOKENS.spacing_xs)
        self.difference_prefix = QLabel()
        self.difference_a_badge = QLabel()
        self.difference_a_badge.setObjectName("slotBadge")
        self.difference_a_name = QLabel()
        self.difference_vs = QLabel("vs")
        self.difference_b_badge = QLabel()
        self.difference_b_badge.setObjectName("slotBadge")
        self.difference_b_name = QLabel()
        for name in (self.difference_a_name, self.difference_b_name):
            name.setMinimumWidth(0)
            name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        for widget in (
            self.difference_prefix,
            self.difference_a_badge,
            self.difference_a_name,
            self.difference_vs,
            self.difference_b_badge,
            self.difference_b_name,
        ):
            difference_layout.addWidget(widget)
        difference_layout.addStretch(1)
        self.difference_reference.hide()

        self.meta = QLabel()
        self.meta.setObjectName("tileMeta")
        self.meta.setMinimumWidth(0)
        self.meta.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.zoom = QLabel("—")
        self.zoom.setObjectName("tileMeta")
        self.navigation = QWidget()
        self.navigation_layout = QHBoxLayout(self.navigation)
        self.navigation_layout.setContentsMargins(0, 0, 0, 0)
        self.navigation_layout.setSpacing(TOKENS.spacing_xs)
        self.navigation.hide()
        self.pick = QToolButton()
        self.pick.setObjectName("reviewPick")
        self.pick.setAccessibleName("Pick image")
        self.pick.setCheckable(True)
        self.pick.setText("Pick")
        self.pick.setToolTip("Select this source image for Keep Selection")
        self.pick.setAutoRaise(True)
        self.pick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pick.setFixedHeight(TOKENS.control_height)
        self.pick.setFixedWidth(self.REVIEW_ROLE_WIDTH)
        self.pick.hide()
        self.pick.toggled.connect(self._review_pick_toggled)  # type: ignore[attr-defined]
        self.derived = QLabel("Derived")
        self.derived.setObjectName("reviewDerived")
        self.derived.setAccessibleName("Derived presentation")
        self.derived.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.derived.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.derived.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.derived.setFixedHeight(TOKENS.control_height)
        self.derived.setFixedWidth(self.REVIEW_ROLE_WIDTH)
        self.derived.setStyleSheet(
            f"QLabel {{ color: {TOKENS.text_secondary}; border: 1px solid {TOKENS.border}; "
            "border-radius: 2px; background: transparent; }"
        )
        self.derived.hide()
        self.edit_tag = QToolButton()
        self.edit_tag.setObjectName("tileEditDisplayTag")
        self.edit_tag.setAccessibleName("Edit source folder display tag")
        self.edit_tag.setText("Tag")
        self.edit_tag.setToolTip("Set or clear this source folder's display tag")
        self.edit_tag.setAutoRaise(True)
        self.edit_tag.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.edit_tag.setFixedHeight(TOKENS.control_height)
        self.edit_tag.hide()
        self.edit_tag.clicked.connect(self._request_tag_edit)  # type: ignore[attr-defined]
        self.focus = QToolButton()
        self.focus.setObjectName("primaryFlag")
        self.focus.setAccessibleName("Primary image")
        self.focus.setIcon(toolbar_icon("flag"))
        self.focus.setIconSize(QSize(TOKENS.icon_size, TOKENS.icon_size))
        self.focus.setCheckable(True)
        self.focus.setToolTip("Set as primary image")
        self.focus.setStatusTip("Set as primary image and move it to the first tile")
        self.focus.setAutoRaise(True)
        self.focus.setFixedSize(TOKENS.control_height, TOKENS.control_height)
        self.focus.hide()
        self.focus.clicked.connect(self.focus_requested)  # type: ignore[attr-defined]
        layout = QHBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(
            TOKENS.spacing_sm,
            TOKENS.spacing_xs,
            TOKENS.spacing_xs,
            TOKENS.spacing_xs,
        )
        layout.setSpacing(TOKENS.spacing_sm)
        layout.addWidget(self.badge)
        layout.addWidget(self.navigation)
        layout.addWidget(self.name, 1)
        layout.addWidget(self.difference_reference, 1)
        layout.addWidget(self.meta)
        layout.addWidget(self.zoom)
        layout.addWidget(self.edit_tag)
        layout.addWidget(self.pick)
        layout.addWidget(self.derived)
        layout.addWidget(self.focus)

    @property
    def compact(self) -> bool:
        return self._compact

    @classmethod
    def compact_for_width(cls, *, compact: bool, width: int) -> bool:
        """Return the stable responsive mode for a width using hysteresis."""

        if compact:
            return width < cls.COMPACT_EXIT_WIDTH
        return width < cls.COMPACT_WIDTH

    def set_document(
        self,
        document: ImageDocument | None,
        slot: int = 1,
        role: str = "",
        compat_text: str = "",
    ) -> None:
        self._compat_text = compat_text
        self.badge.setText(role or str(slot))
        self.badge.setVisible(self._navigation_count <= 1)
        if document is None:
            self._full_name = ""
            self._display_name = ""
            self._tag_folder = None
            self.edit_tag.hide()
            self.name.clear()
            self.name.setToolTip("")
            self.set_difference_reference(visible=False)
            self.meta.clear()
            self.zoom.setText("—")
            return
        failed = document.loading_state == "error"
        title = f"Load failed · {document.display_name}" if failed else document.display_name
        self._display_name = title
        # display_name is already resolved globally; prepending the immediate
        # parent would obscure the shortest unique suffix (and duplicate it).
        self._full_name = title
        self._tag_folder = document.source_path.parent if document.source_path is not None else None
        self.edit_tag.setVisible(self._tag_folder is not None)
        source_description = str(document.source_path or document.display_name)
        self.name.setToolTip(
            f"{document.display_name}\n{source_description}"
            if (
                document.source_path is not None
                and document.display_name != document.source_path.name
            )
            else source_description
        )
        if failed:
            self.name.setToolTip(
                f"Load failed: {document.display_name}\n{document.error_state or ''}"
            )
            self.meta.setText("Load failed")
            self.zoom.setText("—")
            self._update_responsive_mode()
            return
        shape = document.shape
        resolution = f"{shape[1]}×{shape[0]}" if len(shape) >= 2 else "—"
        file_format = (document.source_path or Path(document.display_name)).suffix.upper().lstrip(
            "."
        ) or document.channel_layout
        self.meta.setText(
            f"{resolution}  {file_format} · {document.channel_layout} · "
            f"{document.bit_depth}-bit"
        )
        self._update_responsive_mode()

    def set_zoom(self, percent: float | None) -> None:
        self.zoom.setText("—" if percent is None else f"{percent:.0f}%")

    def set_focus(self, focused: bool) -> None:
        self.focus.blockSignals(True)
        self.focus.setChecked(focused)
        self.focus.blockSignals(False)
        self.focus.setAutoRaise(not focused)
        self.focus.setToolTip("Primary image" if focused else "Set as primary image")

    def set_focus_control_visible(self, visible: bool) -> None:
        self.focus.setVisible(visible)
        self._elide_name()

    def set_review_pick(self, *, visible: bool, picked: bool = False) -> None:
        """Expose direct curation selection independently of Active/Primary."""

        self.pick.blockSignals(True)
        self.pick.setChecked(picked)
        self.pick.blockSignals(False)
        self._update_review_pick_state(picked)
        self.pick.setVisible(visible)
        if visible:
            self.derived.hide()
        self._elide_name()

    def set_review_derived(self, *, visible: bool, tooltip: str = "") -> None:
        """Show a non-interactive role badge for derived presentations."""

        self.derived.setToolTip(tooltip if visible else "")
        self.derived.setVisible(visible)
        if visible:
            self.pick.blockSignals(True)
            self.pick.setChecked(False)
            self.pick.blockSignals(False)
            self._update_review_pick_state(False)
            self.pick.hide()
        self._elide_name()

    def set_difference_reference(
        self,
        *,
        visible: bool,
        prefix: str = "",
        a_slot: int | None = None,
        a_name: str = "",
        b_slot: int | None = None,
        b_name: str = "",
        detailed: bool = False,
        tooltip: str = "",
    ) -> None:
        """Render Difference A/B using the same boxed local-slot language as source tiles."""

        valid = visible and a_slot is not None and b_slot is not None
        self.difference_reference.setVisible(valid)
        self.name.setVisible(not valid)
        if not valid:
            self.difference_reference.setToolTip("")
            self._elide_name()
            return
        self.difference_prefix.setText(prefix)
        self.difference_a_badge.setText(str(a_slot))
        self.difference_b_badge.setText(str(b_slot))
        self.difference_a_name.setText(a_name)
        self.difference_b_name.setText(b_name)
        self.difference_a_name.setVisible(detailed)
        self.difference_b_name.setVisible(detailed)
        self.difference_reference.setToolTip(tooltip)
        self._elide_name()

    def set_navigation_items(
        self,
        items: list[tuple[str, str, str]],
        current_key: str,
    ) -> None:
        while self.navigation_layout.count():
            item = self.navigation_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for key, label, tooltip in items:
            button = QToolButton()
            button.setText(label)
            button.setToolTip(tooltip)
            button.setCheckable(True)
            button.setChecked(key == current_key)
            button.setAutoRaise(key != current_key)
            button.clicked.connect(  # type: ignore[attr-defined]
                lambda _checked=False, selected_key=key: self.navigation_requested.emit(
                    selected_key
                )
            )
            self.navigation_layout.addWidget(button)
        self._navigation_count = len(items)
        self.badge.setVisible(len(items) <= 1)
        self.navigation.setVisible(len(items) > 1)
        self._elide_name()

    def text(self) -> str:
        """Compatibility accessor retained for clients that used the old QLabel."""

        return self._compat_text

    def setText(self, text: str) -> None:  # noqa: N802
        self._compat_text = text
        self._full_name = text
        self._display_name = text
        self._elide_name()

    def clear(self) -> None:
        self.set_document(None)

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        super().resizeEvent(event)  # type: ignore[arg-type]
        size = getattr(event, "size", None)
        event_width = size().width() if callable(size) else self.width()
        self._update_responsive_mode(event_width)

    def _request_tag_edit(self, _checked: bool = False) -> None:
        if self._tag_folder is not None:
            self.edit_tag_requested.emit(self._tag_folder)

    def _review_pick_toggled(self, checked: bool) -> None:
        self._update_review_pick_state(checked)
        self.pick_requested.emit(checked)

    def _update_review_pick_state(self, picked: bool) -> None:
        self.pick.setText("Pick")
        self.pick.setAutoRaise(not picked)
        self.pick.setToolTip(
            "Remove this image from the temporary selection"
            if picked
            else "Select this source image for Keep Selection"
        )

    def _update_responsive_mode(self, available_width: int | None = None) -> None:
        width = self.width() if available_width is None else available_width
        compact = self.compact_for_width(compact=self._compact, width=width)
        if compact != self._compact:
            self._compact = compact
            self.meta.setVisible(not compact)
        self._elide_name()

    def _elide_name(self) -> None:
        if self.difference_reference.isVisible():
            return
        width = max(40, self.name.width())
        source = self._display_name if self._compact else self._full_name
        self.name.setText(
            QFontMetrics(self.name.font()).elidedText(
                source,
                Qt.TextElideMode.ElideMiddle,
                width,
            )
        )
