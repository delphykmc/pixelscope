"""Synthetic W09 diagnostic summary never includes unapproved fields."""

from types import SimpleNamespace

from scripts.issue257_resident_benchmark import format_summary


def test_stage_metrics_and_image_count_have_scalar_only_summary():
    data = [
        {
            "bits": 16,
            "images": 6,
            "pivot": True,
            "timeout": False,
            "phases": {
                "layout": {
                    "expected": 2,
                    "settled": [5.0, 10.0],
                    "stats_transaction": [2.0, 4.0],
                    "histogram_render": [1.0, 2.0],
                    "pivot_render": [0.5, 1.0],
                    "unexpected": "SENSITIVE_PATH",
                }
            },
            "cache": SimpleNamespace(entries=2, used_bytes=20, hits=3, misses=2, evictions=0),
            "unexpected": "SENSITIVE_PATH",
        }
    ]
    summary = format_summary(data)
    assert "images=6 pivot=1" in summary
    for metric in ("stats_transaction", "histogram_render", "pivot_render"):
        assert f"{metric}: count=2" in summary
    assert "SENSITIVE_PATH" not in summary


def test_legacy_summary_group_without_new_fields_remains_supported():
    summary = format_summary([{"bits": 12, "timeout": False, "phases": {}, "cache": None}])
    assert "12-bit content in uint16 PNG" in summary
    assert "first: NOT_RUN" in summary
    assert "images=" not in summary
