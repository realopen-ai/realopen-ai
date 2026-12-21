"""Bounded decoding of an ordered video tail; no model imports."""

from collections import deque


def validate_overlap(frames):
    if frames < 1 or (frames - 1) % 8:
        raise ValueError("Conditioning frames must be 8k+1: 1, 9, 17, 25, ...")


def read_video_tail(path, frames, width, height):
    import imageio.v2 as imageio
    import numpy as np

    validate_overlap(frames)
    reader = imageio.get_reader(path)
    tail = deque(maxlen=frames)
    count = 0
    try:
        fps = reader.get_meta_data().get("fps", 0)
        if abs(fps - 24) > 0.01:
            raise ValueError(
                "Conditioning video must be 24 fps; no implicit resampling is performed."
            )
        for frame in reader:
            tail.append(frame)
            count += 1
    finally:
        reader.close()
    if len(tail) != frames:
        raise ValueError("Conditioning video is shorter than the requested overlap.")
    video = np.stack(tail)
    if video.shape != (frames, height, width, 3):
        raise ValueError("Conditioning video dimensions must match the generation canvas.")
    return video, count


def decode_prefix(encoded):
    """Decode only the fixed, bounded Studio continuation context."""
    import base64
    from pathlib import Path
    import tempfile
    import imageio.v2 as imageio
    import numpy as np

    data = base64.b64decode(encoded, validate=True)
    if not data or len(data) > 8 * 1024**2:
        raise ValueError("Invalid continuation context size.")
    with tempfile.TemporaryDirectory(prefix="ltx-prefix-") as folder:
        path = Path(folder) / "prefix.mp4"
        path.write_bytes(data)
        reader = imageio.get_reader(
            str(path),
            format="ffmpeg",
            input_params=["-protocol_whitelist", "file,pipe", "-f", "mov"],
        )
        try:
            meta = reader.get_meta_data()
            if tuple(meta.get("size", ())) != (768, 480) or abs(meta.get("fps", 0) - 24) > 0.01:
                raise ValueError("Continuation context must be 768×480 at 24 fps.")
            frames = []
            for frame in reader:
                if len(frames) >= 17 or frame.shape != (480, 768, 3) or frame.dtype != np.uint8:
                    raise ValueError("Continuation context must contain exactly 17 RGB frames.")
                frames.append(frame)
            if len(frames) != 17:
                raise ValueError("Continuation context must contain exactly 17 RGB frames.")
            return np.stack(frames)
        finally:
            reader.close()
