"""Tiny CPU-only tensor check for rectangular production ControlNet conditioning."""

import importlib.util
import unittest
from pathlib import Path


@unittest.skipUnless(importlib.util.find_spec("mlx"), "Run with the pinned MLX Python")
class ContextTests(unittest.TestCase):
    def test_rectangular_33_channel_context_uses_inverse_mask_and_midgrey_holes(self):
        import mlx.core as mx
        from PIL import Image, ImageDraw

        path = Path(__file__).resolve().parents[1] / "app/services/images/apple_inpaint_worker.py"
        spec = importlib.util.spec_from_file_location("inpaint", path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)

        class VAE:
            def encode(self, image):
                self.received = image
                return mx.full((1, 16, 2, 4), 2, dtype=mx.bfloat16)

        with mx.stream(mx.cpu):
            source = Image.new("RGB", (32, 16), "white")
            mask = Image.new("L", source.size)
            ImageDraw.Draw(mask).rectangle((16, 0, 31, 15), fill=255)
            vae = VAE()
            context = worker.conditioning(vae, source, mask)
            mx.eval(context, vae.received)
            self.assertEqual(context.shape, (33, 1, 2, 4))
            self.assertTrue(bool(mx.all(context[:16] == 0).item()))
            self.assertTrue(bool(mx.all(context[16, :, :, :2] == 1).item()))
            self.assertTrue(bool(mx.all(context[16, :, :, 2:] == 0).item()))
            self.assertTrue(bool(mx.all(context[17:] == 2).item()))
            self.assertTrue(bool(mx.all(vae.received[:, :, :, :16] == 1).item()))
            self.assertTrue(bool(mx.all(vae.received[:, :, :, 16:] == 0).item()))

    def test_small_painted_region_is_present_in_latent_conditioning(self):
        from PIL import Image

        path = Path(__file__).resolve().parents[1] / "app/services/images/apple_inpaint_worker.py"
        spec = importlib.util.spec_from_file_location("inpaint", path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        mask = Image.new("L", (32, 16))
        mask.putpixel((7, 7), 255)
        pooled = worker.latent_edit_mask(mask)
        self.assertEqual(pooled.shape, (2, 4))
        self.assertEqual(pooled.sum(), 1)
        self.assertEqual(pooled[0, 0], 1)


if __name__ == "__main__":
    unittest.main()
