from __future__ import annotations

from pathlib import Path

import numpy as np

from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiBounds, analyze_roi
from pixelscope.core.roi_result_cache import RoiResultCache, verified_roi_cache_key
from pixelscope.io.image_reader import read_image


def test_verified_redecode_key_survives_eviction_but_not_content_or_generation(
    tmp_path: Path,
) -> None:
    import cv2

    path = tmp_path / "frame.png"
    assert cv2.imwrite(str(path), np.full((8, 10, 3), 300, dtype=np.uint16))
    document = read_image(path)
    bounds = RoiBounds(0, 0, 10, 8)
    params = (bounds, 4096, (0.0, 65536.0))
    key = verified_roi_cache_key(document, params)
    assert key is not None
    assert document.source is not None
    result = analyze_roi(document.source, bounds, 4096)
    cache = RoiResultCache()
    cache.put(key, result)
    document.source = None
    document.statistics_cache.clear()
    reloaded = read_image(path)
    reloaded.document_id = document.document_id
    assert verified_roi_cache_key(reloaded, params) == key
    assert cache.get(key) is result
    assert verified_roi_cache_key(reloaded, (bounds, 256)) != key
    reloaded.generation += 1
    assert verified_roi_cache_key(reloaded, params) != key
    reloaded.generation -= 1
    assert cv2.imwrite(str(path), np.full((8, 10, 3), 301, dtype=np.uint16))
    changed = read_image(path)
    changed.document_id = document.document_id
    assert verified_roi_cache_key(changed, params) != key
    changed.replace_source(np.zeros((8, 10, 3), dtype=np.uint16))
    assert verified_roi_cache_key(changed, params) is None


def test_cache_bounds_lru_and_oversize() -> None:
    image = np.zeros((4, 4), dtype=np.uint16)
    bounds = RoiBounds(0, 0, 4, 4)
    document = ImageDocument.from_array(
        image, "a.png", Path("a.png"), encoded_source_sha256="a" * 64
    )
    result = analyze_roi(image, bounds, 256)
    keys = [verified_roi_cache_key(document, (bounds, index)) for index in range(4)]
    a, b, c, d = keys
    assert a is not None and b is not None and c is not None and d is not None
    cache = RoiResultCache(budget_bytes=100_000, max_entries=2)
    cache.put(a, result)
    cache.put(b, result)
    assert cache.get(a) is result
    cache.put(c, result)
    assert cache.get(b) is None
    assert cache.get(a) is result
    assert cache.diagnostics.entries == 2
    assert cache.diagnostics.evictions == 1
    assert cache.diagnostics.used_bytes <= cache.budget_bytes
    small = RoiResultCache(budget_bytes=1)
    small.put(d, result)
    assert small.diagnostics.entries == 0
    bytes_per_entry = cache.diagnostics.used_bytes // 2
    byte_limited = RoiResultCache(budget_bytes=bytes_per_entry * 2, max_entries=10)
    for key in (a, b, c):
        byte_limited.put(key, result)
    assert byte_limited.diagnostics.entries == 2
    assert byte_limited.get(a) is None
    byte_limited.clear()
    assert byte_limited.diagnostics.used_bytes == 0
