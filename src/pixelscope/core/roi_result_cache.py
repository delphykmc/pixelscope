"""Session-scoped bounded ROI result cache for verified ordinary file decodes."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from sys import getsizeof

from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiAnalysisResult

CacheKey = tuple[object, ...]


def verified_roi_cache_key(document: ImageDocument, parameters: CacheKey) -> CacheKey | None:
    """No filesystem access: the decoder already hashes the actual encoded bytes.

    Catalog identity + generation isolate explicit reopen; a changed file read
    following eviction also misses, even if size and mtime are unchanged.
    Unverified, synthetic, RAW and native YUV sources retain their local cache.
    """
    if (
        document.source is None
        or document.source_path is None
        or document.source_path.suffix.lower() not in (".png", ".bmp", ".jpg", ".jpeg")
        or document.encoded_source_sha256 is None
        or len(document.encoded_source_sha256) != 64
        or document.raw_profile is not None
        or document.yuv_frame is not None
        or document.channel_layout not in ("GRAY", "RGB", "RGBA")
        or document.sample_channel is not None
    ):
        return None
    return (
        document.document_id,
        str(document.source_path),
        document.encoded_source_sha256,
        document.generation,
        document.source.dtype.str,
        document.source.shape,
        document.channel_layout,
        document.bit_depth,
        parameters,
    )


@dataclass(frozen=True)
class RoiCacheDiagnostics:
    entries: int
    used_bytes: int
    hits: int
    misses: int
    evictions: int


class RoiResultCache:
    """GUI-owner LRU; no document, source array, worker or Qt ownership.

    Account retained histogram payloads and a conservative per-entry metadata
    allowance; independently cap entry count to bound Python object overhead.
    """

    def __init__(self, budget_bytes: int = 32 * 1024**2, max_entries: int = 512) -> None:
        if budget_bytes <= 0 or max_entries <= 0:
            raise ValueError("ROI cache limits must be positive")
        self.budget_bytes = budget_bytes
        self.max_entries = max_entries
        self._entries: OrderedDict[CacheKey, tuple[RoiAnalysisResult, int]] = OrderedDict()
        self._used = self._hits = self._misses = self._evictions = 0

    @property
    def diagnostics(self) -> RoiCacheDiagnostics:
        return RoiCacheDiagnostics(
            len(self._entries), self._used, self._hits, self._misses, self._evictions
        )

    def get(self, key: CacheKey) -> RoiAnalysisResult | None:
        entry = self._entries.get(key)
        if entry is None:
            self._misses += 1
            return None
        self._hits += 1
        self._entries.move_to_end(key)
        return entry[0]

    def put(self, key: CacheKey, result: RoiAnalysisResult) -> None:
        cost = (
            4096
            + getsizeof(key)
            + getsizeof(key[1])
            + result.histogram.edges.nbytes
            + sum(counts.nbytes for counts in result.histogram.counts)
        )
        old = self._entries.pop(key, None)
        if old is not None:
            self._used -= old[1]
        if cost > self.budget_bytes:
            return
        while self._entries and (
            self._used + cost > self.budget_bytes or len(self._entries) >= self.max_entries
        ):
            _, (_, removed_cost) = self._entries.popitem(last=False)
            self._used -= removed_cost
            self._evictions += 1
        self._entries[key] = (result, cost)
        self._used += cost

    def clear(self) -> None:
        self._entries.clear()
        self._used = 0
