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
