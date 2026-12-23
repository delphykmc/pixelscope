"""Explicit indexed pairing without timing or nominal header assumptions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IndexedVideoPair:
    reference_index: int
    target_index: int


def plan_indexed_pair(
    reference_index: int,
    *,
    target_offset: int,
    verified_reference_count: int | None = None,
    verified_target_count: int | None = None,
) -> IndexedVideoPair | None:
    """Plan B = A + offset, returning None for known unmatched positions.

    Counts, when supplied, must be independently verified, not container
    estimates. With unknown counts this is only a candidate pair; both decoders
    must deliver the requested indices before it becomes eligible for analysis.
    The controller requires user-confirmed corresponding sequences.
    """

    if reference_index < 0:
        raise ValueError("Reference index must be non-negative")
    for count in (verified_reference_count, verified_target_count):
        if count is not None and count < 0:
            raise ValueError("Verified frame counts must be non-negative")
    target_index = reference_index + target_offset
    if target_index < 0:
        return None
    if verified_reference_count is not None and reference_index >= verified_reference_count:
        return None
    if verified_target_count is not None and target_index >= verified_target_count:
        return None
    return IndexedVideoPair(reference_index=reference_index, target_index=target_index)
