"""Optional human review sheets for multi-seed comparisons."""

import csv


def score_templates(output, expanded, base_cases, seeds, image_prefix=""):
    # Preserve any scores entered before an interrupted run is resumed.
    ratings = output / "ratings.csv"
    if not ratings.exists():
        with ratings.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "image",
                    "seed",
                    "anatomy_1_to_5",
                    "prompt_adherence_1_to_5",
                    "framing_1_to_5",
                    "visual_quality_1_to_5",
                    "usable_yes_no",
                    "notes",
                ]
            )
            for case_id, title, prompt, check in expanded:
                writer.writerow(
                    [
                        f"{image_prefix}{case_id}/image.png",
                        int(case_id.rsplit("-seed-", 1)[1]),
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                    ]
                )
    consistency = output / "consistency.csv"
    if not consistency.exists():
        with consistency.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["case", "seeds", "usable_images", "consistency_1_to_5", "recurring_failures"]
            )
            for case_id, title, prompt, check in base_cases:
                writer.writerow([case_id, " ".join(map(str, seeds)), "", "", ""])
    (output / "REVIEW.md").write_text(
        "# Review this evaluation\n\nOpen index.html and inspect each image at full size. "
        "Enter your scores in ratings.csv; use consistency.csv to summarize each prompt across seeds.\n\n"
        "Score guide: 1 = unusable, 2 = major defects, 3 = noticeable defects, "
        "4 = minor defects, 5 = clean result at this resolution.\n\n"
        "Check anatomy and proportions, prompt adherence, complete framing, skin/material detail, "
        "and whether you would keep the image. Record specific defects, rather than only a score.\n\n"
        "Compare the same prompt across seeds; record recurring failures separately from individual images. "
        "Matching seeds do not guarantee the same identity or pose across prompts, sizes or runtimes. "
        "This evaluation does not measure quantization loss without a higher-precision comparison.\n"
    )
