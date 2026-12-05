"""Pinned SAM2 preprocessing checks without downloading or loading a model."""

import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "segment", Path(__file__).resolve().parents[1] / "app/services/images/segmentation_worker.py"
)
segment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(segment)


@unittest.skipUnless(importlib.util.find_spec("torch"), "Run with installed MLX Python")
class ProcessorTests(unittest.TestCase):
    def test_square_resize_and_box_scaling_for_rectangular_images(self):
        import torch
        from PIL import Image

        values = segment.model_inputs(Image.new("RGB", (32, 16), "white"), [4, 2, 28, 14])
        self.assertEqual(tuple(values["pixel_values"].shape), (1, 3, 1024, 1024))
        torch.testing.assert_close(
            values["input_boxes"], torch.tensor([[[128.0, 128.0, 896.0, 896.0]]])
        )
        self.assertEqual(values["pixel_values"].dtype, torch.float32)
        expected = torch.tensor([(1 - 0.485) / 0.229, (1 - 0.456) / 0.224, (1 - 0.406) / 0.225])
        torch.testing.assert_close(values["pixel_values"][0, :, 0, 0], expected)


    def test_background_box_is_not_protected_as_an_object(self):
        import numpy as np

        selection = np.zeros((64, 64), bool)
        selection[8:56, 8:56] = True
        background = selection.copy()
        self.assertFalse(segment.bounded_foreground(background, selection, 0.95).any())
        object_mask = np.zeros_like(selection)
        object_mask[16:56, 20:44] = True  # Object meets the ground, only one box edge.
        np.testing.assert_array_equal(
            segment.bounded_foreground(object_mask, selection, 0.95), object_mask
        )
        self.assertFalse(segment.bounded_foreground(object_mask, selection, 0.5).any())


if __name__ == "__main__":
    unittest.main()
