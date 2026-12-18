"""Scalar-only output contract; no Qt application or real input files required."""

from scripts.issue255_benchmark import format_summary, summary


def test_numeric_summary_uses_bit_depth_and_excludes_metadata():
    row = {**summary([1.0, 3.0]), "tracemalloc_peak_bytes": 42, "mean": 150}
    result = {
        "numeric": {"4096": row, "65536": row},
        "revision": "PRIVATE_REVISION",
        "python": "PRIVATE_RUNTIME",
        "path": "PRIVATE_PATH",
    }
    output = format_summary(result)
    assert "numeric 12-bit: count=2 p50_ms=2.0000 p95_ms=2.9000 max_ms=3.0000" in output
    assert "numeric 16-bit:" in output
    assert "tracemalloc_peak_bytes=42" in output
    assert "PRIVATE" not in output
    assert "mean" not in output


def gui_result(complete):
    row = {
        "handler_ms": 1.0,
        "settled_ms": 10.0,
        "decode_worker_ms": 5.0,
        "stat_worker_ms": 2.0,
        "decode_ms": [2.0, 3.0],
        "stat_ms": [2.0],
        "gui_phase_ms": {"PRIVATE_PHASE": 5},
    }
    return {
        "gui": {
            "complete": complete,
            "pairs": 2,
            "switches": 1,
            "source_budget_mib": 32,
            "preload_enabled": False,
            "evicted_first_12_before_revisit": 0 if complete else None,
            "first": [row, row] if complete else [row],
            "revisit": [row, row] if complete else [],
            "layout": [row] if complete else [],
            "summary": {
                group: {"decode_calls": 2, "stat_calls": 1}
                for group in ("first", "revisit", "layout")
            },
            "failure": None
            if complete
            else {
                "phase": "first",
                "message": "PRIVATE_PATH",
                "state": {
                    "workers": 0,
                    "ready_count": 1,
                    "missing_without_worker": 1,
                    "selected_match": True,
                    "loads": ["PRIVATE_PATH"],
                    "stale_drops": "PRIVATE_VALUE",
                },
            },
            "cache": {
                "entries": 1,
                "used_bytes": 128,
                "hits": 0,
                "misses": 1,
                "evictions": 0,
                "path": "PRIVATE_PATH",
            }
            if not complete
            else None,
        }
    }


def test_timeout_summary_distinguishes_unrun_and_completed_samples():
    output = format_summary(gui_result(False))
    assert "GUI completion: FAIL" in output
    assert "first: TIMEOUT completed=1/2" in output
    assert "revisit: NOT_RUN completed=0/2" in output
    assert "layout: NOT_RUN completed=0/1" in output
    assert "decode_call: count=2 p50_ms=2.5000 p95_ms=2.9500 max_ms=3.0000" in output
    assert "handler: count=0 p50_ms=NA p95_ms=NA max_ms=NA" in output
    assert "timeout=yes phase=first" in output
    assert "missing_without_worker=1" in output
    assert "evicted_first_12_before_revisit=NA" in output
    assert "stale_drops=NA" in output
    assert "PRIVATE" not in output


def test_success_summary_handles_baseline_without_cache():
    output = format_summary(gui_result(True))
    assert "GUI completion: PASS" in output
    assert "first: PASS completed=2/2" in output
    assert "revisit: PASS completed=2/2" in output
    assert "layout: PASS completed=1/1" in output
    assert "cache: NA" in output
    assert "timeout=no" in output
    assert "PRIVATE" not in output
