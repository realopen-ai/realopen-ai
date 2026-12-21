"""Small CPU tensor tests; no model weights or downloads. Run with the installed MLX Python."""

import importlib.util
from pathlib import Path
import unittest


@unittest.skipUnless(importlib.util.find_spec("mlx"), "Run with installed apple/mlx/bin/python")
class ContextTests(unittest.TestCase):
    def test_control_context_contains_inverse_mask_and_masked_source_latents(self):
        import mlx.core as mx
        from PIL import Image, ImageDraw

        path = Path(__file__).resolve().parents[1] / "_inpainting_worker.py"
        spec = importlib.util.spec_from_file_location("inpainting_context_worker", path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)

        class VAE:
            def encode(self, image):
                self.received = image
                return mx.full((1, 16, 2, 2), 2, dtype=mx.bfloat16)

        with mx.stream(mx.cpu):
            source = Image.new("RGB", (16, 16), "white")
            mask = Image.new("L", source.size)
            ImageDraw.Draw(mask).rectangle((8, 0, 15, 15), fill=255)
            vae = VAE()
            latent, keep, context = worker.prepare_conditioning(vae, source, mask, True)
            mx.eval(latent, keep, context, vae.received)
            self.assertEqual(context.shape, (33, 1, 2, 2))
            self.assertTrue(bool(mx.all(context[:16] == 0).item()))
            self.assertTrue(bool(mx.all(context[16:17] == keep).item()))
            self.assertTrue(bool(mx.all(context[17:] == latent).item()))
            self.assertTrue(bool(mx.all(keep[:, :, :, :1] == 1).item()))
            self.assertTrue(bool(mx.all(keep[:, :, :, 1:] == 0).item()))
            self.assertTrue(bool(mx.all(vae.received[:, :, :, :8] == 1).item()))
            self.assertTrue(bool(mx.all(vae.received[:, :, :, 8:] == 0).item()))
            _, _, plain = worker.prepare_conditioning(vae, source, mask, False)
            self.assertIsNone(plain)
            self.assertTrue(bool(mx.all(vae.received == 1).item()))


if __name__ == "__main__":
    unittest.main()
