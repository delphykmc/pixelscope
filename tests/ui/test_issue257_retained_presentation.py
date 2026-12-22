"""W09 retained chart and Pivot objects preserve exact current-result authority."""

import numpy as np
import pytest

from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiBounds
from pixelscope.ui.comparison_analysis_panel import ComparisonAnalysisPanel


@pytest.mark.parametrize(("count", "bits"), [(2, 8), (4, 12), (6, 16)])
def test_equal_histograms_and_pointer_pivot_reuse_only_current_values(qtbot, count, bits):
    panel = ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    qtbot.addWidget(panel.histogram_panel)
    panel.show()
    panel.histogram_panel.show()
    docs = []
    dtype = np.uint8 if bits == 8 else np.uint16
    for index in range(count):
        source = np.full((64, 64, 3), 2**bits - index - 1, dtype=dtype)
        source[32:, 32:] = index + 1
        docs.append(ImageDocument.from_array(source, f"synthetic-{index}.png"))
    first = RoiBounds(0, 0, 16, 16)
    equal = RoiBounds(8, 8, 16, 16)
    changed = RoiBounds(40, 40, 16, 16)

    def ready():
        token = panel.get_current_analysis_token()
        histogram = panel.get_current_histogram_token()
        return (
            panel._worker is None
            and panel._pending_histogram is None
            and token is not None
            and token == panel.get_presented_analysis_token()
            and histogram is not None
            and histogram == panel.get_presented_histogram_token()
            and panel.get_current_statistics_pivot() is not None
        )

    def commit(bounds):
        panel.set_roi_input_active(True)
        panel.set_documents(docs, bounds)
        panel.set_roi_input_active(False)
        assert panel.get_current_analysis_token() is None
        assert panel.get_current_histogram_token() is None
        assert not panel.pivot_export_button.isEnabled()
        qtbot.waitUntil(ready, timeout=5000)

    try:
        panel.set_documents(docs, first)
        qtbot.waitUntil(ready, timeout=5000)
        panel.statistics_view.setCurrentText("Pivot")
        table = panel.pivot_table
        item = table.item(0, 2)
        width = 247
        table.horizontalHeader().resizeSection(2, width)
        old_curves = [tuple(curves) for curves in panel._histogram_curves]
        original_token = panel.get_current_analysis_token()
        old_text = item.text()

        commit(equal)
        assert panel.get_current_analysis_token() != original_token
        assert panel.get_current_analysis_token().roi_ref == (8, 8, 16, 16)
        assert table.item(0, 2) is item
        assert item.text() == old_text
        assert "(8, 8, 16, 16)" in item.toolTip()
        assert table.horizontalHeader().sectionSize(2) == width
        for new_states, old_states in zip(panel._histogram_curves, old_curves, strict=True):
            for new, old in zip(new_states, old_states, strict=True):
                assert new.item is old.item
                assert new.y is old.y
                np.testing.assert_array_equal(new.source.counts, old.source.counts)

        commit(changed)
        assert panel.get_current_analysis_token().roi_ref == (40, 40, 16, 16)
        assert table.item(0, 2) is item
        assert item.text() != old_text
        assert "(40, 40, 16, 16)" in item.toolTip()
        assert panel.pivot_export_button.isEnabled()
        for new_states, old_states in zip(panel._histogram_curves, old_curves, strict=True):
            for new, old in zip(new_states, old_states, strict=True):
                assert new.item is old.item
                assert new.y is not old.y
                np.testing.assert_array_equal(new.item.getData()[1], new.source.counts)

        panel.clear()
        assert table.rowCount() == 0
        assert panel.get_current_statistics_pivot() is None
        assert panel.get_current_histogram_token() is None
    finally:
        panel.shutdown()
