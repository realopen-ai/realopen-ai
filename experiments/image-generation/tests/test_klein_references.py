"""Offline reference diagnostics and CLI behavior; never loads MLX or model weights."""

import argparse
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "compare_klein_references.py"
spec = importlib.util.spec_from_file_location("reference_experiment", SCRIPT)
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


class ReferenceTests(unittest.TestCase):
    def test_help_and_plan_work_without_packages_and_without_writes(self):
        with tempfile.TemporaryDirectory() as cwd:
            for arguments in (
                ["--help"],
                ["--dry-run"],
                ["--dry-run", "--only", "three-original", "three-native-loop"],
                ["--study", "order-prompt", "--dry-run"],
            ):
                result = subprocess.run(
                    [sys.executable, "-I", str(SCRIPT), *arguments],
                    check=False,
                    capture_output=True,
                    text=True,
                    cwd=cwd,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                if "--dry-run" in arguments:
                    plan = json.loads(result.stdout)
                    self.assertEqual(
                        (plan["size"], plan["steps"], plan["seed"]), (768, 4, 42)
                    )
                self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_reordered_and_cropped_cases_keep_the_intended_mapping(self):
        cases = {case["id"]: case for case in experiment.suite_cases()}
        self.assertEqual(
            cases["three-original"]["references"], ["scene", "woman", "bottle"]
        )
        self.assertEqual(
            cases["three-reordered"]["references"], ["bottle", "scene", "woman"]
        )
        self.assertIn("bottle from image 1", cases["three-reordered"]["prompt"])
        for name in ("three-native-loop", "three-cropped"):
            self.assertEqual(cases[name]["prompt"], cases["three-original"]["prompt"])
        with self.assertRaises(ValueError):
            experiment.suite_cases(["missing"])

    def test_order_prompt_study_pairs_all_four_conditions_at_each_seed(self):
        cases = experiment.suite_cases(study="order-prompt")
        self.assertEqual(len(cases), 12)
        self.assertEqual(len({case["id"] for case in cases}), 12)
        for seed in (42, 123, 2026):
            paired = [case for case in cases if case["seed"] == seed]
            self.assertEqual(len(paired), 4)
            self.assertEqual(
                {(case["order"], case["prompt_style"]) for case in paired},
                {
                    (order, style)
                    for order in ("scene-first", "bottle-first")
                    for style in ("original", "explicit-replacement")
                },
            )
            for order in ("scene-first", "bottle-first"):
                base = next(
                    case
                    for case in paired
                    if case["order"] == order and case["prompt_style"] == "original"
                )
                explicit = next(
                    case
                    for case in paired
                    if case["order"] == order
                    and case["prompt_style"] == "explicit-replacement"
                )
                self.assertEqual(base["references"], explicit["references"])
                self.assertTrue(explicit["prompt"].startswith(base["prompt"]))
                self.assertIn("Replace the yellow book", explicit["prompt"])
            bottle_first = next(
                case for case in paired if case["order"] == "bottle-first"
            )
            self.assertEqual(bottle_first["references"], ["bottle", "scene", "woman"])
            self.assertIn("bottle from image 1", bottle_first["prompt"])

    def test_study_selection_and_seed_validation(self):
        selected = experiment.suite_cases(
            ["bottle-first-explicit-replacement"], study="order-prompt", seeds=[7, 99]
        )
        self.assertEqual([case["seed"] for case in selected], [7, 99])
        matrix = experiment.seed_matrix(selected)
        self.assertIn("<th>7</th>", matrix)
        self.assertIn("<th>99</th>", matrix)
        for seeds in ([], [42, 42], [-1], [2**32], [True]):
            with self.assertRaises(ValueError):
                experiment.suite_cases(study="order-prompt", seeds=seeds)
        with self.assertRaises(ValueError):
            experiment.suite_cases(seeds=[1])

    def test_missing_duplicated_or_dropped_reference_tokens_fail(self):
        rows = [
            {
                "number": i + 1,
                "expected_t_coordinate": 10 + 10 * i,
                "expected_tokens": 16,
                "actual_tokens": 16,
                "latent_finite": True,
            }
            for i in range(3)
        ]
        counts = {"10": 16, "20": 16, "30": 16}
        good = {
            "reference_diagnostics": rows,
            "conditioning_t_counts": counts,
            "conditioning_shape": [1, 48, 128],
            "denoising": [
                {"step": i + 1, "reference_tokens": 48, "reference_t_counts": counts}
                for i in range(4)
            ],
        }
        self.assertTrue(experiment.conditioning_checks(good, 3, 4))
        mutations = [
            lambda report: report["reference_diagnostics"].pop(),
            lambda report: report["reference_diagnostics"][2].update(actual_tokens=0),
            lambda report: report["reference_diagnostics"][2].update(
                expected_t_coordinate=20
            ),
            lambda report: report["reference_diagnostics"][1].update(
                latent_finite=False
            ),
            lambda report: report["denoising"][2].update(
                reference_t_counts={"10": 32, "20": 16}
            ),
            lambda report: report["denoising"][2].update(reference_tokens=32),
            lambda report: report["denoising"].pop(),
            lambda report: report.update(conditioning_shape=[1, 32, 128]),
        ]
        for mutation in mutations:
            bad = copy.deepcopy(good)
            mutation(bad)
            self.assertFalse(experiment.conditioning_checks(bad, 3, 4))

    def test_low_shell_file_limit_is_raised_only_within_worker(self):
        import resource

        with (
            patch.object(
                resource, "getrlimit", side_effect=[(256, 8192), (4096, 8192)]
            ),
            patch.object(resource, "setrlimit") as change,
        ):
            limits = experiment.ensure_file_limit()
            change.assert_called_once_with(resource.RLIMIT_NOFILE, (4096, 8192))
            self.assertEqual(limits["inherited_soft"], 256)
            self.assertEqual(limits["worker_soft"], 4096)
        with (
            patch.object(resource, "getrlimit", return_value=(256, 1024)),
            patch.object(resource, "setrlimit") as change,
        ):
            with self.assertRaisesRegex(RuntimeError, "hard limit"):
                experiment.ensure_file_limit()
            change.assert_not_called()
        with (
            patch.object(resource, "getrlimit", return_value=(8192, 8192)),
            patch.object(resource, "setrlimit") as change,
        ):
            experiment.ensure_file_limit()
            change.assert_not_called()

    def test_crop_bounds_reject_invalid_or_inverted_coordinates(self):
        self.assertEqual(
            experiment.reference_box("0.2,0.1,0.8,0.9"), [0.2, 0.1, 0.8, 0.9]
        )
        for value in ("0,0,0,1", "0.8,0,0.2,1", "0,0,2,1", "nan,0,1,1", "0,0,1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                experiment.reference_box(value)


if __name__ == "__main__":
    unittest.main()
