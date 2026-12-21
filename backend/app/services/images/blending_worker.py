"""Foreground-aware inpainting compositing; imported only by isolated CPU workers.

Normal Poisson background correction with generated foreground colour anchors.
No image/model libraries load in the application API process.
"""

import json
from pathlib import Path


def dst(values, axis):
    """Unnormalised DST-I through an odd FFT extension (no SciPy)."""
    import numpy as np

    n = values.shape[axis]
    shape = list(values.shape)
    shape[axis] = 2 * (n + 1)
    odd = np.zeros(shape, dtype=float)
    selection = [slice(None)] * values.ndim
    selection[axis] = slice(1, n + 1)
    odd[tuple(selection)] = values
    selection[axis] = slice(n + 2, None)
    odd[tuple(selection)] = -np.flip(values, axis=axis)
    spectrum = np.fft.fft(odd, axis=axis)
    selection[axis] = slice(1, n + 1)
    return -spectrum.imag[tuple(selection)] / 2


def rectangle_inverse(values, eigenvalues):
    h, w = values.shape[:2]
    transformed = dst(dst(values, 0), 1) / eigenvalues[:, :, None]
    return dst(dst(transformed, 0), 1) * (4 / ((h + 1) * (w + 1)))


def laplacian(values, mask):
    result = 4 * values.copy()
    result[1:] -= values[:-1]
    result[:-1] -= values[1:]
    result[:, 1:] -= values[:, :-1]
    result[:, :-1] -= values[:, 1:]
    result[~mask] = 0
    return result


def poisson_blend(source, prediction, mask, tolerance=1e-6, max_iterations=1000):
    """Normal source-gradient cloning with destination Dirichlet boundary values.

    Solve A*c = boundary(destination - prediction), then output prediction+c inside
    mask. No destination gradients are mixed in; old-object gradients aren't reused.
    Float results are clipped/rounded only after convergence. Outside pixels copied.
    """
    import numpy as np

    source = np.asarray(source)
    prediction = np.asarray(prediction)
    mask = np.asarray(mask, dtype=bool)
    if (
        source.shape != prediction.shape
        or source.ndim != 3
        or source.shape[2] != 3
        or mask.shape != source.shape[:2]
    ):
        raise ValueError("Use matching RGB arrays and a matching 2D mask.")
    if not np.isfinite(source).all() or not np.isfinite(prediction).all() or not mask.any():
        raise ValueError("Use finite images and a nonempty edit mask.")
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        raise ValueError("This experiment requires one protected pixel around the image border.")
    if tolerance <= 0 or max_iterations < 1:
        raise ValueError("Invalid solver tolerance or iteration limit.")
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    # One exterior pixel around the solve domain supplies exact boundary values.
    region = (slice(y0 - 1, y1 + 1), slice(x0 - 1, x1 + 1))
    selected = mask[region]
    difference = source[region].astype(float) - prediction[region].astype(float)
    boundary = np.where(selected[:, :, None], 0, difference)
    b = -laplacian(boundary, selected)
    h, w = selected.shape
    eigenvalues = (
        4
        - 2 * np.cos(np.pi * np.arange(1, h + 1) / (h + 1))[:, None]
        - 2 * np.cos(np.pi * np.arange(1, w + 1) / (w + 1))[None, :]
    )

    def precondition(values):
        result = rectangle_inverse(values, eigenvalues)
        result[~selected] = 0
        return result

    correction = np.zeros_like(b)
    residual = b.copy()
    norm = np.sqrt(np.sum(b * b, axis=(0, 1)))
    z = precondition(residual)
    direction = z.copy()
    rz = np.sum(residual * z, axis=(0, 1))
    iterations = 0
    relative = np.zeros(3)
    for iterations in range(max_iterations + 1):
        residual_norm = np.sqrt(np.sum(residual * residual, axis=(0, 1)))
        relative = residual_norm / np.maximum(norm, 1e-30)
        active = residual_norm > tolerance * np.maximum(norm, 1e-12)
        if not active.any():
            break
        if iterations == max_iterations:
            raise RuntimeError(f"Poisson solver did not converge: {relative.tolist()}")
        direction[:, :, ~active] = 0
        applied = laplacian(direction, selected)
        denom = np.sum(direction * applied, axis=(0, 1))
        if np.any(denom[active] <= 0):
            raise RuntimeError("Poisson solver lost positive definiteness.")
        alpha = np.zeros(3)
        np.divide(rz, denom, out=alpha, where=active)
        correction += direction * alpha
        residual -= applied * alpha
        z = precondition(residual)
        next_rz = np.sum(residual * z, axis=(0, 1))
        beta = np.zeros(3)
        np.divide(next_rz, rz, out=beta, where=active & (rz != 0))
        direction = z + direction * beta
        rz = next_rz
    # Recompute the true residual rather than relying only on CG recurrences.
    true_residual = b - laplacian(correction, selected)
    true_relative = np.sqrt(np.sum(true_residual**2, axis=(0, 1))) / np.maximum(norm, 1e-12)
    if np.any(true_relative > tolerance * 2):
        raise RuntimeError(f"Poisson residual check failed: {true_relative.tolist()}")
    floats = prediction[region].astype(float) + correction
    result = source.copy()
    patch = result[region].copy()
    patch[selected] = np.rint(floats[selected]).clip(0, 255).astype(np.uint8)
    result[region] = patch
    return result, {
        "iterations": iterations,
        "relative_residual_rgb": true_relative.tolist(),
        "clipped_channel_values": int(
            np.count_nonzero((floats[selected] < 0) | (floats[selected] > 255))
        ),
        "mean_absolute_rgb_correction": np.mean(np.abs(correction[selected]), axis=0).tolist(),
        "tolerance": tolerance,
        "domain_pixels": int(selected.sum()),
    }


def foreground_mask(prediction, allowed):
    """Estimate generated foreground with GrabCut; fill transparent object interiors."""
    import cv2
    import numpy as np

    allowed = np.asarray(allowed, dtype=bool)
    if min(int(allowed.sum()), int((~allowed).sum())) < 32:
        return allowed.copy()
    labels = np.where(allowed, cv2.GC_PR_BGD, cv2.GC_BGD).astype(np.uint8)
    radius = max(1, round(min(allowed.shape) / 32))
    core = (
        cv2.erode(allowed.astype(np.uint8), np.ones((radius * 2 + 1, radius * 2 + 1), np.uint8)) > 0
    )
    if not core.any():
        core = allowed
    labels[core] = cv2.GC_PR_FGD
    cv2.setRNGSeed(42)
    cv2.grabCut(
        cv2.cvtColor(prediction, cv2.COLOR_RGB2BGR),
        labels,
        None,
        np.zeros((1, 65)),
        np.zeros((1, 65)),
        8,
        cv2.GC_INIT_WITH_MASK,
    )
    foreground = ((labels == cv2.GC_FGD) | (labels == cv2.GC_PR_FGD)).astype(np.uint8)
    contours, _ = cv2.findContours(foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    foreground[:] = 0
    cv2.drawContours(foreground, contours, -1, 1, cv2.FILLED)
    # A dominant opaque body plus detached cap can leave the transparent neck
    # unlabelled. Protect their shared envelope; don't merge unrelated objects.
    contours = [c for c in contours if cv2.contourArea(c) >= 8]
    if contours:
        main = max(contours, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(main)
        area = sum(cv2.contourArea(c) for c in contours)
        if cv2.contourArea(main) >= 0.75 * max(area, 1):
            related = [
                c
                for c in contours
                if x - w * 0.1 <= cv2.boundingRect(c)[0]
                and cv2.boundingRect(c)[0] + cv2.boundingRect(c)[2] <= x + w * 1.1
                and abs(cv2.boundingRect(c)[1] - y) <= h * 0.5
            ]
            if related:
                cv2.drawContours(
                    foreground,
                    [cv2.convexHull(np.concatenate([main, *related]))],
                    -1,
                    1,
                    cv2.FILLED,
                )
    padding = max(1, min(allowed.shape) // 256)
    foreground = cv2.dilate(foreground, np.ones((2 * padding + 1, 2 * padding + 1), np.uint8)) > 0
    return foreground & allowed


def blend(source, prediction, allowed, *, foreground=None):
    import numpy as np

    source = np.asarray(source)
    prediction = np.asarray(prediction)
    allowed = np.asarray(allowed, dtype=bool)
    if (
        source.dtype != np.uint8
        or prediction.dtype != np.uint8
        or source.shape != prediction.shape
        or source.ndim != 3
        or source.shape[2] != 3
        or allowed.shape != source.shape[:2]
        or not allowed.any()
    ):
        raise ValueError("Use matching RGB byte images and a nonempty matching edit mask.")
    if allowed.all():
        return (
            prediction.copy(),
            {"mode": "full-image", "outside_changed_pixels": 0},
            allowed.copy(),
        )
    if foreground is None:
        foreground = foreground_mask(prediction, allowed)
    foreground = np.asarray(foreground, dtype=bool)
    if foreground.shape != allowed.shape:
        raise ValueError("Foreground mask dimensions differ.")
    foreground = foreground & allowed
    background = allowed & ~foreground
    target = source.copy()
    target[foreground] = prediction[foreground]
    if background.any():
        # Padding supports masks that meet the canvas edge while keeping the
        # solver's one-pixel exterior boundary. Real outside pixels stay exact.
        result, metrics = poisson_blend(
            np.pad(target, ((1, 1), (1, 1), (0, 0)), mode="edge"),
            np.pad(prediction, ((1, 1), (1, 1), (0, 0)), mode="edge"),
            np.pad(background, 1),
        )
        result = result[1:-1, 1:-1].copy()
    else:
        result, metrics = target, {"iterations": 0}
    import cv2

    distance = cv2.distanceTransform(allowed.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    alpha = np.clip((distance - 1) / 3, 0, 1)
    alpha[foreground] = 1
    result = (
        np.rint(result * alpha[:, :, None] + source * (1 - alpha[:, :, None]))
        .clip(0, 255)
        .astype(np.uint8)
    )
    result[~allowed] = source[~allowed]
    if np.any(result[~allowed] != source[~allowed]) or np.any(
        result[foreground] != prediction[foreground]
    ):
        raise RuntimeError("Inpainting preservation check failed.")
    metrics.update(
        mode="foreground-anchored-poisson",
        foreground_pixels=int(foreground.sum()),
        background_pixels=int(background.sum()),
        outside_changed_pixels=0,
        foreground_changed_pixels=0,
    )
    return result, metrics, foreground


def main(request):
    import numpy as np
    from PIL import Image

    with Image.open(request["source"]) as im:
        source = np.array(im.convert("RGB"))
    with Image.open(request["input"]) as im:
        prediction = np.array(im.convert("RGB"))
    with Image.open(request["mask"]) as im:
        allowed = np.array(im.convert("L")) >= 128
    foreground_input = None
    if request.get("foreground_mask"):
        with Image.open(request["foreground_mask"]) as im:
            if im.size != (source.shape[1], source.shape[0]):
                raise ValueError("Foreground mask dimensions differ.")
            foreground_input = np.array(im.convert("L")) >= 128
    result, metrics, foreground = blend(source, prediction, allowed, foreground=foreground_input)
    Image.fromarray(result).save(request["output"])
    if request.get("report"):
        Path(request["report"]).write_text(json.dumps(metrics, indent=2))
    if request.get("foreground"):
        Image.fromarray(foreground.astype(np.uint8) * 255).save(request["foreground"])
    return metrics
