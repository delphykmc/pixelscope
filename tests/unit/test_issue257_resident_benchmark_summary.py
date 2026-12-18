from types import SimpleNamespace

from scripts.issue257_resident_benchmark import format_summary


def test_resident_summary_excludes_paths_and_reports_timeout():
    row = {
        "expected": 2,
        "handler": [1.0, 2.0],
        "settled": [9.0],
        "event_gap": [5.0],
        "decode": [],
        "stat": [3.0],
        "path": "PRIVATE",
    }
    result = {
        "bits": 12,
        "timeout": True,
        "phases": {"first": row, "PRIVATE_PHASE": row},
        "cache": SimpleNamespace(
            entries=2, used_bytes=1024, hits=0, misses=2, evictions=0, path="PRIVATE"
        ),
        "system": "PRIVATE",
    }
    output = format_summary([result])
    assert "12-bit content in uint16 PNG; timeout=1" in output
    assert "first: TIMEOUT completed=1/2" in output
    assert "warm_roi: NOT_RUN" in output
    assert "decode: count=0" in output
    assert "cache: entries=2 used_bytes=1024 hits=0 misses=2 evictions=0" in output
    assert "PRIVATE" not in output


def test_burst_summary_counts_committed_distinct_and_input_lateness():
    group = {
        "bits": 16,
        "timeout": False,
        "phases": {
            "burst_roi": {
                "expected": 20,
                "committed": 19,
                "distinct": 19,
                "handler": [1.0, 2.0],
                "settled": [50.0],
                "input_late": [1.0, 3.0],
                "decode": [],
                "stat": [4.0, 5.0],
                "path": "PRIVATE_PATH",
            }
        },
        "cache": None,
    }
    output = format_summary([group])
    assert "burst_roi: INCOMPLETE committed=19/20 distinct=19" in output
    assert "input_late: count=2 p50_ms=2.000 p95_ms=2.900 max_ms=3.000" in output
    assert "PRIVATE" not in output
