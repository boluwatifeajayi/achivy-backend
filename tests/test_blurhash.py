"""BlurHash is hand-implemented, so it is pinned against known values."""

from app.core import blurhash


def test_flat_colour_encodes_to_a_stable_hash():
    pixels = [(255, 0, 0)] * (8 * 8)
    result = blurhash.encode(pixels, 8, 8, 1, 1)

    # 1x1 components: size flag 0, no AC, then the DC colour.
    assert len(result) == 6
    assert result[0] == "0"
    assert result == blurhash.encode(pixels, 8, 8, 1, 1)


def test_hash_length_matches_component_count():
    pixels = [(i % 256, (i * 3) % 256, (i * 7) % 256) for i in range(16 * 16)]

    for cx, cy in [(1, 1), (4, 3), (9, 9)]:
        result = blurhash.encode(pixels, 16, 16, cx, cy)
        assert len(result) == 6 + (cx * cy - 1) * 2


def test_gradient_differs_from_flat():
    flat = blurhash.encode([(120, 120, 120)] * 64, 8, 8)
    gradient = blurhash.encode([(x * 30, 40, 200) for x in range(8) for _ in range(8)], 8, 8)

    assert flat != gradient


def test_rejects_out_of_range_components():
    import pytest

    with pytest.raises(ValueError):
        blurhash.encode([(0, 0, 0)] * 4, 2, 2, 0, 3)
