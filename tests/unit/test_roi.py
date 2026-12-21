from __future__ import annotations

import numpy as np
import pytest

from pixelscope.core.roi import RoiBounds, analyze_roi, clamp_roi, extract_roi, roi_fits_shape


def test_clamp_roi_uses_half_open_image_bounds() -> None:
    assert clamp_roi((10, 20), -2, 3, 8, 20) == RoiBounds(0, 3, 6, 7)
    with pytest.raises(ValueError, match="does not intersect"):
        clamp_roi((10, 20), 20, 0, 3, 3)


def test_roi_fit_predicate_preserves_exact_bounds_without_clipping() -> None:
    bounds = RoiBounds(4, 3, 4, 3)

    assert roi_fits_shape((6, 8), bounds)
    assert roi_fits_shape((6, 8, 3), bounds)
    assert not roi_fits_shape((6, 7), bounds)
    assert not roi_fits_shape((5, 8), bounds)
    assert bounds == RoiBounds(4, 3, 4, 3)

    with pytest.raises(ValueError, match="HxW"):
        roi_fits_shape((8,), bounds)


def test_extract_roi_returns_expected_view() -> None:
    image = np.arange(30, dtype=np.uint16).reshape(5, 6)
    region = extract_roi(image, RoiBounds(2, 1, 3, 2))
    assert region.tolist() == [[8, 9, 10], [14, 15, 16]]
    assert np.shares_memory(image, region)


def test_roi_analysis_grayscale() -> None:
    image = np.arange(16, dtype=np.uint8).reshape(4, 4)
    result = analyze_roi(image, RoiBounds(1, 1, 2, 2), bins=16)
    assert result.pixel_count == 4
    assert result.overall.minimum == 5.0
    assert result.overall.maximum == 10.0
    assert result.overall.mean == 7.5
    assert int(result.histogram.counts[0].sum()) == 4


def test_roi_analysis_rgb_has_per_channel_statistics() -> None:
    image = np.zeros((3, 4, 3), dtype=np.uint8)
    image[..., 0] = 10
    image[..., 1] = 20
    image[..., 2] = 30
    result = analyze_roi(image, RoiBounds(1, 1, 2, 2), bins=32)
    assert result.channel_names == ("R", "G", "B")
    assert [statistics.mean for statistics in result.channel_statistics] == [
        10.0,
        20.0,
        30.0,
    ]
    assert result.overall.mean == 20.0


@pytest.mark.parametrize("upper", [4096, 65536])
@pytest.mark.parametrize("bins", [256, 1024, 4096])
@pytest.mark.parametrize("channels", [1, 3, 4])
def test_uint16_exact_stats_and_display_histogram(upper, bins, channels):
    from pixelscope.core.statistics import image_statistics

    rng = np.random.default_rng(255)
    shape = (17, 23) if channels == 1 else (17, 23, channels)
    image = rng.integers(0, upper, shape, dtype=np.uint16)
    image[3, 5] = upper - 1
    bounds = RoiBounds(3, 2, 15, 11)
    region = extract_roi(image, bounds)
    result = analyze_roi(image, bounds, bins, (0.0, float(upper)))
    channel_images = (region,) if channels == 1 else tuple(np.moveaxis(region, -1, 0))
    for actual, samples in zip(
        (*result.channel_statistics, result.overall), (*channel_images, region), strict=True
    ):
        expected = image_statistics(samples)
        assert actual.minimum == expected.minimum
        assert actual.maximum == expected.maximum
        assert actual.mean == pytest.approx(expected.mean, rel=1e-12)
        assert actual.standard_deviation == pytest.approx(expected.standard_deviation, rel=1e-12)
        assert actual.percentiles == pytest.approx(expected.percentiles, abs=1e-10)
    for samples, counts in zip(channel_images, result.histogram.counts, strict=True):
        reference, edges = np.histogram(samples, bins=bins, range=(0, upper))
        np.testing.assert_array_equal(counts, reference)
        np.testing.assert_array_equal(result.histogram.edges, edges)


def test_uint16_constant_high_code():
    image = np.full((3, 7, 3), 65535, dtype=np.uint16)
    result = analyze_roi(image, RoiBounds(0, 0, 7, 3), 4096)
    assert result.overall.standard_deviation == 0
    assert result.overall.percentiles == {1.0: 65535.0, 50.0: 65535.0, 99.0: 65535.0}
    assert result.histogram.counts[0][-1] == 21


@pytest.mark.parametrize("upper", [4096, 65536])
def test_native_moments_preserve_tiny_variance_at_high_dc(upper):
    from pixelscope.core.statistics import image_statistics

    image = np.full((220, 220, 3), upper - 1, dtype=np.uint16)
    image[50, 50, 1] -= 1
    bounds = RoiBounds(10, 10, 200, 200)
    result = analyze_roi(image, bounds, 256, (0.0, float(upper)))
    region = extract_roi(image, bounds)
    for actual, samples in zip(
        (*result.channel_statistics, result.overall),
        (*np.moveaxis(region, -1, 0), region),
        strict=True,
    ):
        expected = image_statistics(samples)
        assert actual.mean == pytest.approx(expected.mean, rel=1e-12)
        assert actual.standard_deviation == pytest.approx(expected.standard_deviation, rel=1e-12)
        assert actual.percentiles == pytest.approx(expected.percentiles, abs=1e-10)


def test_native_moment_reduction_falls_back_before_int64_overflow():
    from pixelscope.core.roi import _native_count_statistics
    from pixelscope.core.statistics import statistics_from_histogram

    counts = np.zeros(65536, dtype=np.int64)
    counts[-1] = 3_000_000_000
    counts[-2] = 1
    expected = statistics_from_histogram(counts, np.arange(65537, dtype=np.float64))
    assert _native_count_statistics(counts) == expected
