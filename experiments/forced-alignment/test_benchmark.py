"""Offline checks for guard behavior and alignment result validation."""

import argparse
import unittest
from types import SimpleNamespace

from benchmark_qwen3 import GIB, language, normalize, stop_reason
from worker import timestamp, validate


class BenchmarkTests(unittest.TestCase):
    def test_memory_guard_boundaries(self):
        args = SimpleNamespace(min_available_gib=1, max_rss_gib=8, timeout=300)
        values = {
            "available": GIB,
            "rss": GIB,
            "swap_growth": 0,
            "elapsed": 1,
            "args": args,
        }
        self.assertIsNone(stop_reason(**values))
        for field, value in (
            ("available", GIB - 1),
            ("rss", 8 * GIB + 1),
            ("swap_growth", GIB + 1),
            ("elapsed", 301),
        ):
            with self.subTest(field=field):
                self.assertIsNotNone(stop_reason(**{**values, field: value}))

    def test_valid_alignment_preserves_transcript(self):
        words = [
            {"text": "Hello,", "start": 0.1, "end": 0.4},
            {"text": "world!", "start": 0.5, "end": 1.0},
        ]
        self.assertTrue(validate(words, "hello world", 1.1)["valid"])
        self.assertFalse(validate(words, "different text", 1.1)["valid"])

    def test_bad_boundaries_are_rejected(self):
        for start, end in (
            (-1, 1),
            (2, 1),
            (0, 3),
            (float("nan"), 1),
            (0, float("inf")),
        ):
            with self.subTest(start=start, end=end):
                self.assertFalse(
                    validate(
                        [{"text": "hello", "start": start, "end": end}], "hello", 2
                    )["valid"]
                )
        self.assertFalse(validate([], "", 2)["valid"])

    def test_language_validation(self):
        self.assertEqual(language("english"), "English")
        with self.assertRaises(argparse.ArgumentTypeError):
            language("Arabic")

    def test_nonexistent_audio_rejected_before_ffprobe(self):
        from pathlib import Path

        with self.assertRaisesRegex(ValueError, "existing local file"):
            normalize(Path("/nonexistent/benchmark-audio.wav"), Path("unused.wav"))

    def test_timestamp_rounding_carries(self):
        self.assertEqual(timestamp(59.9996, ","), "00:01:00,000")
        self.assertEqual(timestamp(3600.125, "."), "01:00:00.125")


if __name__ == "__main__":
    unittest.main()
