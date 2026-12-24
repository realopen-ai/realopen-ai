"""The hidden information a file carries, shown before conversion removes it."""

import math
import re

from PIL import Image

KINDS = ("location", "device", "author", "date", "title", "software", "comment")
MAX_VALUE = 200
_IMAGES = ("JPEG", "PNG", "WEBP", "TIFF")
# Tag names of audio, video and PNG files, in lower case.
_NAMES = {
    "location": ("com.apple.quicktime.location.iso6709", "location", "location-eng"),
    "make": ("com.apple.quicktime.make", "make", "com.android.manufacturer"),
    "model": ("com.apple.quicktime.model", "model", "com.android.model"),
    "author": ("com.apple.quicktime.author", "artist", "author", "copyright"),
    "date": ("com.apple.quicktime.creationdate", "creation_time", "date", "creation time"),
    "title": ("title",),
    "software": ("com.apple.quicktime.software", "software"),
    # Image generators keep their prompt in "parameters" or "prompt".
    "comment": ("comment", "description", "parameters", "prompt"),
}


def _clean(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return " ".join(text.split())[:MAX_VALUE]


def _date(value):
    """A date and time without its time zone; missing dates are often all zeros."""
    found = re.search(r"([12]\d{3})\D?([01]\d)\D?([0-3]\d)(?:\D{0,2}([0-2]\d)\D?([0-5]\d))?", value)
    if not found:
        return value if re.fullmatch(r"[12]\d{3}", value) else ""
    year, month, day, hour, minute = found.groups()
    if "00" in (month, day) or (year in ("1904", "1970") and (month, day) == ("01", "01")):
        return ""
    return f"{year}-{month}-{day}" + (f" {hour}:{minute}" if hour else "")


def _place(latitude, longitude):
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        return ""
    if abs(latitude) > 90 or abs(longitude) > 180 or latitude == longitude == 0:
        return ""
    return f"{latitude:.5f}, {longitude:.5f}"


def _summary(found):
    make, model = _clean(found.get("make")), _clean(found.get("model"))
    device = model if model.casefold().startswith(make.casefold()) else f"{make} {model}"
    values = {kind: _clean(found.get(kind)) for kind in KINDS}
    values["device"] = device.strip()
    values["date"] = _date(values["date"])
    return [{"kind": kind, "value": values[kind]} for kind in KINDS if values[kind]]


def from_tags(tags):
    """Tags of an audio or video file, or the texts of a PNG file."""
    tags = {str(name).lower(): value for name, value in tags.items()}
    found = {
        kind: next((tags[name] for name in names if tags.get(name)), "")
        for kind, names in _NAMES.items()
    }
    place = re.match(r"\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", str(found["location"]))
    if place:
        found["location"] = _place(*map(float, place.groups()))
    return _summary(found)


def _coordinate(values, reference):
    degrees, minutes, seconds = (float(value) for value in values)
    result = degrees + minutes / 60 + seconds / 3600
    return -result if _clean(reference).upper() in ("S", "W") else result


def from_image(source):
    with Image.open(source, formats=_IMAGES) as image:
        exif, texts = image.getexif(), dict(image.info)
    details, place = exif.get_ifd(0x8769), exif.get_ifd(0x8825)
    found = {
        "make": exif.get(0x010F),
        "model": exif.get(0x0110),
        "author": exif.get(0x013B) or exif.get(0x8298),
        "date": details.get(0x9003) or exif.get(0x0132),
        "title": exif.get(0x010E),
        "software": exif.get(0x0131),
    }
    try:
        found["location"] = _place(
            _coordinate(place[2], place.get(1)), _coordinate(place[4], place.get(3))
        )
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    known = _summary(found)
    kinds = {item["kind"] for item in known}
    named = {name for names in _NAMES.values() for name in names}
    texts = {k: v for k, v in texts.items() if str(k).lower() in named and isinstance(v, str)}
    known += [item for item in from_tags(texts) if item["kind"] not in kinds]
    return sorted(known, key=lambda item: KINDS.index(item["kind"]))


def from_pdf(metadata):
    return _summary(
        {
            "author": metadata.get("author"),
            "date": metadata.get("creationDate"),
            "title": metadata.get("title"),
            "software": metadata.get("creator") or metadata.get("producer"),
            "comment": metadata.get("subject") or metadata.get("keywords"),
        }
    )
