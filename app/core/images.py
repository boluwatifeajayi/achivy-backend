"""Image ingest: validate, strip EXIF, downscale, re-encode, blurhash.

Two rules from the contract drive this module:
  * strip GPS — a photo taken at home must not publish a home address
  * always produce a blurhash — every avatar surface renders it while loading

Downscaling is also the main lever on the 5GB storage free tier: a 12MB iPhone
HEIC becomes roughly 200KB at 1440px/q80.
"""

import io
from dataclasses import dataclass

from PIL import Image, ImageOps

from app.core import blurhash

try:  # HEIC is what iOS hands back by default; rejecting it would fail most iPhones.
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIC_SUPPORTED = True
except Exception:  # pragma: no cover - depends on wheel availability
    HEIC_SUPPORTED = False

ALLOWED_FORMATS = {"JPEG", "PNG", "HEIF", "HEIC", "WEBP"}


@dataclass(slots=True)
class ProcessedImage:
    data: bytes
    content_type: str
    width: int
    height: int
    blurhash: str
    thumb: bytes | None = None


def _load(raw: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(raw))
    if (image.format or "").upper() not in ALLOWED_FORMATS:
        raise ValueError(f"unsupported format: {image.format}")
    # exif_transpose applies the orientation tag, then we drop the tag entirely.
    image = ImageOps.exif_transpose(image)
    return image.convert("RGB")


def _encode_jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    # A fresh image object with no `info` dict carries no EXIF, ICC or GPS.
    clean = Image.new("RGB", image.size)
    clean.putdata(list(image.getdata()))
    clean.save(buffer, format="JPEG", quality=quality, optimize=True, progressive=True)
    return buffer.getvalue()


def _blurhash_of(image: Image.Image) -> str:
    small = image.resize((32, 32), Image.Resampling.LANCZOS)
    return blurhash.encode(list(small.getdata()), 32, 32, 4, 3)


def process_avatar(raw: bytes, size: int, thumb_size: int) -> ProcessedImage:
    image = _load(raw)
    square = ImageOps.fit(image, (size, size), Image.Resampling.LANCZOS)
    thumb = ImageOps.fit(image, (thumb_size, thumb_size), Image.Resampling.LANCZOS)
    return ProcessedImage(
        data=_encode_jpeg(square, 88),
        content_type="image/jpeg",
        width=size,
        height=size,
        blurhash=_blurhash_of(square),
        thumb=_encode_jpeg(thumb, 82),
    )


def process_proof(raw: bytes, max_edge: int, quality: int) -> ProcessedImage:
    image = _load(raw)
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return ProcessedImage(
        data=_encode_jpeg(image, quality),
        content_type="image/jpeg",
        width=image.width,
        height=image.height,
        blurhash=_blurhash_of(image),
    )
