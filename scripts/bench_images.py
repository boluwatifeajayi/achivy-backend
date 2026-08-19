"""Image pipeline benchmark.

    docker compose run --rm api python scripts/bench_images.py

Kept because the two things that make this fast are easy to undo by accident:
draft() decoding, and stripping EXIF with paste rather than
putdata(list(getdata())). Before those, a 12MP photo took 1.26s; after, 0.12s.
"""

import io
import time

from PIL import Image

from app.core.images import process_avatar, process_proof


def make(px):
    img = Image.new("RGB", px, (200, 60, 40))
    for x in range(0, px[0], 17):
        for y in range(0, px[1], 13):
            img.putpixel((x, y), ((x * 7) % 255, (y * 3) % 255, 200))
    b = io.BytesIO()
    img.save(b, format="JPEG", quality=95)
    return b.getvalue()


for label, px in [("phone 12MP", (4032, 3024)), ("phone 48MP", (8064, 6048))]:
    raw = make(px)
    t = time.perf_counter()
    out = process_proof(raw, 1440, 80)
    proof_ms = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    av = process_avatar(raw, 512, 128)
    avatar_ms = (time.perf_counter() - t) * 1000
    print(f"{label:12} {len(raw) / 1e6:.1f}MB in")
    print(
        f"  proof  {proof_ms:7.0f} ms -> {len(out.data) / 1024:6.0f} KB  {out.width}x{out.height}"
    )
    print(f"  avatar {avatar_ms:7.0f} ms -> {len(av.data) / 1024:6.0f} KB")
