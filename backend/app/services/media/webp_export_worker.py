"""Encode a converter-produced PNG as WebP in a cancellable child process."""

import sys
from PIL import Image


def encode(source, output, quality, max_edge):
    if quality not in (60, 80, 95) or max_edge not in (0, 640, 1280, 1920, 2560, 3840):
        raise ValueError("Invalid WebP quality")
    with Image.open(source) as image:
        if image.format != "PNG" or image.width * image.height > 40_000_000:
            raise ValueError("Invalid WebP source")
        with image.convert("RGBA") as pixels:
            if max_edge:
                pixels.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            pixels.info.clear()
            pixels.save(output, format="WEBP", quality=quality, method=4)


if __name__ == "__main__":
    encode(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
