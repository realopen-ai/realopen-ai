"""Pinned CPU-only SAM2 foreground protection for inpainting compositing."""

import hashlib
from pathlib import Path
import shutil

REPO = "facebook/sam2.1-hiera-tiny"
REVISION = "de431c4043854a71d8101e17995dfe596bf101a5"
FILES = {
    "model.safetensors": "48c14467e5cf9e51870511feb72c89688e82dd74523142c0538b663e193ac2a7",
    "config.json": "860aff9751b139d83a4ad7df1e5535416fded533e0ead02625edbefcb9953cce",
    "processor_config.json": "f8a68e865cfad115c1c2763f3d93eca7b1c622da06da2a9273eb437fb2389b6d",
    "preprocessor_config.json": "6ebf229ee259368ce4a8d4f2fe893a72b053023710853e257253939e601f583d",
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(4 * 1024**2):
            h.update(chunk)
    return h.hexdigest()


def ready(folder):
    return all(
        (folder / name).is_file() and digest(folder / name) == expected
        for name, expected in FILES.items()
    )


def prepare(root, emit):
    folder = root / "segmenter"
    if ready(folder):
        emit("done")
        return
    from huggingface_hub import hf_hub_download

    folder.mkdir(parents=True, exist_ok=True)
    emit("status", message="Preparing accurate object boundaries for image editing")
    for name, expected in FILES.items():
        path = Path(hf_hub_download(REPO, name, revision=REVISION, token=False))
        if digest(path) != expected:
            raise RuntimeError("Object boundary model failed its integrity check. Retry setup.")
        staging = (folder / name).with_suffix(".part")
        shutil.copyfile(path, staging)
        staging.replace(folder / name)
    emit("done")


def model_inputs(image, box):
    """Pinned SAM2 processor recipe: square bilinear resize, ImageNet normalize.

    Matches preprocessor_config.json without requiring Torchvision in the worker.
    SAM2 scales x/y box coordinates independently to its 1024x1024 image.
    """
    import numpy as np
    import torch
    from PIL import Image

    pixels = (
        np.array(image.resize((1024, 1024), Image.Resampling.BILINEAR)).astype(np.float32) / 255
    )
    pixels = (pixels - np.array([0.485, 0.456, 0.406], np.float32)) / np.array(
        [0.229, 0.224, 0.225], np.float32
    )
    box = np.array(box, dtype=np.float32) * np.array(
        [1024 / image.width, 1024 / image.height] * 2, np.float32
    )
    return {
        "pixel_values": torch.from_numpy(pixels.transpose(2, 0, 1).copy()).unsqueeze(0),
        "input_boxes": torch.from_numpy(box.copy()).reshape(1, 1, 4),
    }



def bounded_foreground(mask, selection, quality):
    """Reject uncertain masks or a box-shaped background mistaken for an object.

    A segment occupying substantial lengths of three selection-box edges has no
    isolated object boundary. Leave it to background harmonization instead.
    Objects resting on a surface may legitimately meet one edge.
    """
    import numpy as np

    selected = np.asarray(selection, dtype=bool)
    result = np.asarray(mask, dtype=bool) & selected
    if quality < 0.7 or not selected.any():
        return np.zeros(selected.shape, dtype=bool)
    ys, xs = np.where(selected)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    band = max(1, min(y1 - y0, x1 - x0) // 64)
    sides = (
        result[y0 : y0 + band, x0:x1],
        result[y1 - band : y1, x0:x1],
        result[y0:y1, x0 : x0 + band],
        result[y0:y1, x1 - band : x1],
    )
    if sum(float(side.mean()) >= 0.25 for side in sides) >= 3:
        return np.zeros(selected.shape, dtype=bool)
    return result


def segment(root, request, emit):
    import numpy as np
    import torch
    from PIL import Image, ImageFilter
    from transformers import Sam2Model

    folder = root / "segmenter"
    if not ready(folder):
        raise RuntimeError(
            "The object boundary model is incomplete. Repair Image Generation setup."
        )
    torch.set_num_threads(4)
    with Image.open(request["input"]) as im:
        image = im.convert("RGB")
    with Image.open(request["mask"]) as im:
        if im.size != image.size:
            raise ValueError("Object boundary mask dimensions differ.")
        selection = im.convert("L").point(lambda v: 255 if v >= 128 else 0)
    bbox = selection.getbbox()
    if bbox is None:
        raise ValueError("Paint an edit area first.")
    emit("status", message="Finding the new object boundaries")
    model, info = Sam2Model.from_pretrained(folder, local_files_only=True, output_loading_info=True)
    if info.get("missing_keys") or info.get("mismatched_keys") or info.get("error_msgs"):
        raise RuntimeError("The object boundary model could not load completely. Repair setup.")
    model.eval()
    with torch.inference_mode():
        outputs = model(**model_inputs(image, bbox))
    scores = outputs.iou_scores[0, 0].cpu()
    best = int(scores.argmax().item())
    mask = (
        torch.nn.functional.interpolate(
            outputs.pred_masks.cpu()[0],
            size=(image.height, image.width),
            mode="bilinear",
            align_corners=False,
        )[0, best]
        > 0
    )
    pixels = mask.numpy().astype(np.uint8) * 255
    protected = np.array(Image.fromarray(pixels).filter(ImageFilter.MaxFilter(5))) > 0
    protected = bounded_foreground(protected, np.array(selection) >= 128, float(scores[best]))
    Image.fromarray(protected.astype(np.uint8) * 255).save(request["output"])
    emit(
        "done",
        segmentation={
            "quality_score": float(scores[best]),
            "foreground_pixels": int(protected.sum()),
        },
    )
