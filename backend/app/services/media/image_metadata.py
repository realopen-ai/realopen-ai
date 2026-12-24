"""Remove hidden information from a finished image without touching its pixels.

FFmpeg 8 and later copy the EXIF data of a photo, with its GPS position, into
PNG files even when metadata is disabled.
"""

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# EXIF, texts, modification time and content credentials. Color profiles are kept.
PNG_HIDDEN = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME", b"caBX"}
WEBP_HIDDEN = {b"EXIF", b"XMP "}
WEBP_HIDDEN_FLAGS = 0x08 | 0x04


def _copy(source, output, size):
    while size:
        data = source.read(min(size, 1024**2))
        if not data:
            raise ValueError("Incomplete image")
        output.write(data)
        size -= len(data)


def _strip_png(source, output):
    output.write(source.read(len(PNG_SIGNATURE)))
    while header := source.read(8):
        size = int.from_bytes(header[:4], "big") + 4  # with its checksum
        if len(header) != 8:
            raise ValueError("Incomplete image")
        if header[4:] in PNG_HIDDEN:
            source.seek(size, 1)
        else:
            output.write(header)
            _copy(source, output, size)


def _strip_webp(source, output):
    output.write(source.read(12))
    while header := source.read(8):
        size = int.from_bytes(header[4:], "little")
        size += size % 2
        if len(header) != 8:
            raise ValueError("Incomplete image")
        if header[:4] in WEBP_HIDDEN:
            source.seek(size, 1)
            continue
        output.write(header)
        if header[:4] == b"VP8X":
            flags = source.read(1)[0] & ~WEBP_HIDDEN_FLAGS
            output.write(bytes([flags]))
            size -= 1
        _copy(source, output, size)
    length = output.tell()
    output.seek(4)
    output.write((length - 8).to_bytes(4, "little"))


def strip(path):
    """Rewrite a PNG or WebP file without its hidden information; leave others as they are."""
    with path.open("rb") as source:
        start = source.read(12)
    if start.startswith(PNG_SIGNATURE):
        rewrite = _strip_png
    elif start.startswith(b"RIFF") and start.endswith(b"WEBP"):
        rewrite = _strip_webp
    else:
        return
    staged = path.with_name(path.name + ".clean")
    try:
        with path.open("rb") as source, staged.open("wb") as output:
            rewrite(source, output)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
