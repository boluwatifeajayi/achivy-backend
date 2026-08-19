"""Image ingest: validate, strip EXIF, downscale, re-encode, blurhash.

Two rules from the contract drive this module:
  * strip GPS — a photo taken at home must not publish a home address
  * always produce a blurhash — every avatar surface renders it while loading

Downscaling is also the main lever on the 5GB storage free tier: a 12MB iPhone
photo becomes roughly 25KB at 1440px/q80.

Speed matters here because the user is waiting on it. The two things that make
it fast are both non-obvious:

  * `draft()` lets libjpeg decode straight to a reduced size, so a 12MP photo
    is never fully materialised when the output is 1440px.
  * stripping EXIF by pasting into a fresh image is a C-level copy. Doing the
    same thing with putdata(list(getdata())) builds a Python list of a million
    tuples and costs 25x more than the entire rest of the pipeline.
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
BLURHASH_SIZE = 32


@dataclass(slots=True)
class ProcessedImage:
    data: bytes
    content_type: str
    width: int
    height: int
    blurhash: str
    thumb: bytes | None = None


def _load(raw: bytes, target: int) -> Image.Image:
    """Decode, honouring orientation, at no more than roughly what we need.

    draft() only ever picks a scale that stays at or above the requested size,
    so the later resize is still a downscale and quality is unaffected.
    """
    image = Image.open(io.BytesIO(raw))
    if (image.format or "").upper() not in ALLOWED_FORMATS:
        raise ValueError(f"unsupported format: {image.format}")

    image.draft("RGB", (target, target))
    image = image.convert("RGB")
    # Apply the orientation tag, then drop the tag entirely.
    return ImageOps.exif_transpose(image)


def _strip_and_encode(image: Image.Image, quality: int) -> bytes:
    """Re-encode with no EXIF, ICC or GPS of any kind.

    A fresh canvas carries no `info` dict, and paste is a C-level blit.
    """
    clean = Image.new("RGB", image.size)
    clean.paste(image)
    buffer = io.BytesIO()
    clean.save(buffer, format="JPEG", quality=quality, optimize=True, progressive=True)
    return buffer.getvalue()


def _blurhash_of(image: Image.Image) -> str:
    small = image.resize((BLURHASH_SIZE, BLURHASH_SIZE), Image.Resampling.BILINEAR)
    raw = small.tobytes()  # getdata() is deprecated in Pillow 14
    pixels = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
    return blurhash.encode(pixels, BLURHASH_SIZE, BLURHASH_SIZE, 4, 3)


def process_avatar(raw: bytes, size: int, thumb_size: int) -> ProcessedImage:
    image = _load(raw, size)
    square = ImageOps.fit(image, (size, size), Image.Resampling.LANCZOS)
    thumb = square.resize((thumb_size, thumb_size), Image.Resampling.LANCZOS)
    return ProcessedImage(
        data=_strip_and_encode(square, 88),
        content_type="image/jpeg",
        width=size,
        height=size,
        blurhash=_blurhash_of(square),
        thumb=_strip_and_encode(thumb, 82),
    )


def process_proof(raw: bytes, max_edge: int, quality: int) -> ProcessedImage:
    image = _load(raw, max_edge)
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return ProcessedImage(
        data=_strip_and_encode(image, quality),
        content_type="image/jpeg",
        width=image.width,
        height=image.height,
        blurhash=_blurhash_of(image),
    )
