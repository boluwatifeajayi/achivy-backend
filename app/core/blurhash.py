"""Pure-Python BlurHash encoder.

The contract makes a blurhash mandatory on every avatar and proof photo, so
this cannot be an optional dependency. The published Python bindings need a C
toolchain (which would bloat the runtime image past the Artifact Registry free
tier), and the algorithm is small, so it lives here.

Reference: woltapp/blurhash — encode side only.
"""

import math

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~"


def _b83(value: int, length: int) -> str:
    out = ""
    for i in range(1, length + 1):
        digit = (value // (83 ** (length - i))) % 83
        out += _ALPHABET[digit]
    return out


def _srgb_to_linear(value: int) -> float:
    v = value / 255.0
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(value: float) -> int:
    v = max(0.0, min(1.0, value))
    if v <= 0.0031308:
        return int(v * 12.92 * 255 + 0.5)
    return int((1.055 * (v ** (1 / 2.4)) - 0.055) * 255 + 0.5)


def _sign_pow(value: float, exp: float) -> float:
    return math.copysign(abs(value) ** exp, value)


def encode(
    pixels: list[tuple[int, int, int]],
    width: int,
    height: int,
    components_x: int = 4,
    components_y: int = 3,
) -> str:
    """`pixels` is a flat row-major list of (r, g, b) tuples, 0-255."""
    if not 1 <= components_x <= 9 or not 1 <= components_y <= 9:
        raise ValueError("components must be between 1 and 9")

    linear = [(_srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b)) for r, g, b in pixels]

    factors: list[tuple[float, float, float]] = []
    for j in range(components_y):
        for i in range(components_x):
            norm = 1.0 if (i == 0 and j == 0) else 2.0
            r = g = b = 0.0
            for y in range(height):
                cos_y = math.cos(math.pi * j * y / height)
                row = y * width
                for x in range(width):
                    basis = norm * math.cos(math.pi * i * x / width) * cos_y
                    pr, pg, pb = linear[row + x]
                    r += basis * pr
                    g += basis * pg
                    b += basis * pb
            scale = 1.0 / (width * height)
            factors.append((r * scale, g * scale, b * scale))

    dc, ac = factors[0], factors[1:]

    size_flag = (components_x - 1) + (components_y - 1) * 9
    out = _b83(size_flag, 1)

    if ac:
        actual_max = max(max(abs(c) for c in f) for f in ac)
        quantised_max = max(0, min(82, int(math.floor(actual_max * 166 - 0.5))))
        maximum = (quantised_max + 1) / 166
        out += _b83(quantised_max, 1)
    else:
        maximum = 1.0
        out += _b83(0, 1)

    dc_value = (
        (_linear_to_srgb(dc[0]) << 16) + (_linear_to_srgb(dc[1]) << 8) + _linear_to_srgb(dc[2])
    )
    out += _b83(dc_value, 4)

    for r, g, b in ac:

        def q(v: float) -> int:
            return int(max(0, min(18, math.floor(_sign_pow(v / maximum, 0.5) * 9 + 9.5))))

        out += _b83(q(r) * 19 * 19 + q(g) * 19 + q(b), 2)

    return out
