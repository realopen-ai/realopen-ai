"""Frame previews for visually reviewing diagnostic runs."""

from PIL import Image, ImageDraw


def save_preview(frames, output, label):
    indices = sorted({0, 1, len(frames) // 3, 2 * len(frames) // 3, len(frames) - 1})
    sheet = Image.new("RGB", (320 * len(indices), 225), "#151515")
    draw = ImageDraw.Draw(sheet)
    for column, index in enumerate(indices):
        frame = Image.fromarray(frames[index])
        frame.thumbnail((320, 200))
        sheet.paste(frame, (320 * column, 25))
        draw.text((320 * column + 6, 7), f"{label}: frame {index}", fill="white")
    sheet.save(output / "preview.jpg", quality=90)


def combine_previews(output, arms):
    sheet = Image.new("RGB", (1600, 225 * len(arms)), "#151515")
    for row, arm in enumerate(arms):
        with Image.open(output / arm / "preview.jpg") as preview:
            sheet.paste(preview, (0, row * 225))
    sheet.save(output / "comparison.jpg", quality=90)
