"""Subtitle timing estimates, edit validation, and portable text exports."""

import math
import numpy as np
import pytest
from app.services.media import subtitles as service


def cue(start=0.0, end=1.0, text="Hello", ident="one"):
    return dict(id=ident, start=start, end=end, text=text)


def test_speech_regions_skip_silence_and_preserve_offsets():
    data = (
        np.concatenate(
            [
                np.zeros(8000),
                np.full(16000, 2000),
                np.zeros(16000),
                np.full(16000, 2000),
                np.zeros(8000),
            ]
        )
        .astype("<i2")
        .tobytes()
    )
    regions = service.speech_regions(data)
    assert len(regions) == 2
    assert 0 < regions[0][0] / 32000 < 0.6
    assert 1.4 < regions[0][1] / 32000 < 2
    assert 2 < regions[1][0] / 32000 < 2.6
    assert regions[0][1] <= regions[1][0]
    assert not service.speech_regions(bytes(32000))


def test_segmentation_is_bounded_and_does_not_drop_quiet_audio():
    data = np.full(30 * 16000, 2000, dtype="<i2").tobytes()
    regions = service.speech_regions(data)
    assert regions[0][0] == 0 and regions[-1][1] == len(data)
    assert all(end - start <= 12.2 * 32000 for start, end in regions)
    assert all(a[1] == b[0] for a, b in zip(regions, regions[1:]))
    quiet = np.full(16000, 5, dtype="<i2").tobytes()
    assert service.speech_regions(quiet) == [(0, len(quiet))]
    with pytest.raises(ValueError):
        service.speech_regions(data + b"\x00\x00")


def test_estimates_wrap_unicode_and_preserve_global_offsets():
    text = "مرحبا بالعالم. " * 20
    cues = service.estimate_cues(text, 30.5, 42)
    assert len(cues) > 1
    assert cues[0]["start"] == 30.5 and cues[-1]["end"] == 42
    assert len({c["id"] for c in cues}) == len(cues)
    assert all(len(c["text"].splitlines()) <= 2 for c in cues)
    assert " ".join(" ".join(c["text"].split()) for c in cues) == " ".join(text.split())
    assert service.validate_cues(cues, 42) == cues


@pytest.mark.parametrize(
    "patch",
    [
        dict(start=-1),
        dict(start=math.nan),
        dict(end=math.inf),
        dict(end=0),
        dict(end=3),
        dict(text=" "),
        dict(id=""),
        dict(start=True),
    ],
)
def test_invalid_cues_rejected(patch):
    item = cue()
    item.update(patch)
    with pytest.raises(ValueError):
        service.validate_cues([item], 2)


def test_overlapping_duplicates_and_sub_millisecond_cues_rejected():
    for cues in [[cue(0, 1), cue(0.9, 2, ident="two")], [cue(), cue(1, 2)], [cue(0, 0.0001)]]:
        with pytest.raises(ValueError):
            service.validate_cues(cues, 2)
    assert service.validate_cues([cue(0, 1), cue(1, 2, ident="two")], 2)


def test_fractional_clip_duration_is_clamped_to_millisecond_precision():
    result = service.validate_cues([cue(0, 3.367)], 3.366667)
    assert result[0]["end"] == 3.366


def test_srt_and_webvtt_escape_markup_and_use_correct_timestamps():
    cues = [cue(59.999, 61.125, "مرحبا <b>world</b> & friends\n\nsecond line")]
    srt = service.export(cues, 62, "srt")
    vtt = service.export(cues, 62, "vtt")
    assert srt.startswith("1\n00:00:59,999 --> 00:01:01,125\n")
    assert vtt.startswith("WEBVTT\n\n1\n00:00:59.999 --> 00:01:01.125\n")
    assert "&lt;b&gt;world&lt;/b&gt; &amp; friends\nsecond line" in vtt
    assert "<b>" not in srt and "مرحبا" in srt
    with pytest.raises(ValueError):
        service.export([], 5, "srt")
    assert service.timestamp(3600.001, ",") == "01:00:00,001"


def test_srt_keeps_the_text_as_it_is_and_can_be_imported_again():
    from app.services.video import captions

    text = "Q&A: 3 < 4, 5 > 2, <b> & </b>"
    srt = service.export([cue(0, 2, text)], 2, "srt")
    assert "Q&A: 3 < 4, 5 > 2," in srt and "&amp;" not in srt
    # Players would hide "<b>" as a style.
    assert "<b>" not in srt and "</b>" not in srt
    assert captions.import_cues(srt.encode())[0]["text"] == text
    vtt = service.export([cue(0, 2, text)], 2, "vtt")
    assert captions.import_cues(vtt.encode())[0]["text"] == text


def test_an_arabic_question_ends_a_subtitle():
    words = [
        {"start": 0, "end": 0.4, "text": "كيف"},
        {"start": 0.4, "end": 0.8, "text": "الحال"},
        {"start": 0.9, "end": 1.4, "text": "بخير"},
    ]
    cues = service.aligned_cues(words, "كيف الحال؟ بخير", 0, 2)
    assert [item["text"] for item in cues] == ["كيف الحال؟", "بخير"]
