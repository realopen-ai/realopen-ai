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
        raise ValueError(
            "Conditioning video dimensions must match the generation canvas."
        )
    return video, count
