"""Offline checks for benchmark failure reporting; no model inference."""

import json
import tempfile
import unittest
from pathlib import Path

from benchmark_ltx import failure_message


class FailureReportingTests(unittest.TestCase):
    def test_memory_stop_explains_reason_and_log(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            (output / "monitor.json").write_text(
                json.dumps(
                    {
                        "exit_code": -15,
                        "stop_reason": "system available memory below 2 GiB",
                    }
                )
            )
            (output / "run.log").write_text("Loading encoder...\n")
            message = failure_message(output, 1)
            self.assertIn("system available memory below 2 GiB", message)
            self.assertIn("unload other AI models", message)
            self.assertIn("streamed runtime needs further investigation", message)
            self.assertIn("Loading encoder...", message)
            self.assertIn(str(output / "run.log"), message)

    def test_worker_exception_includes_bounded_log_tail(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            (output / "run.log").write_text(
                "old line\n" * 25 + "ValueError: bad input\n"
            )
            message = failure_message(output, 2)
            self.assertIn("exit code 2", message)
            self.assertIn("ValueError: bad input", message)
            self.assertEqual(message.count("old line"), 19)
            self.assertNotIn("unload other AI models", message)

    def test_missing_or_malformed_monitor_does_not_hide_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            for contents in [None, "{", "null"]:
                if contents is not None:
                    (output / "monitor.json").write_text(contents)
                self.assertIn("exit code 1", failure_message(output, 1))


if __name__ == "__main__":
    unittest.main()
