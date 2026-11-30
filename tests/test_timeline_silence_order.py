from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from codex_video_use import timeline


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (
            [
                {"start": 1.0, "end": 2.0},
                {"start": 0.0, "end": 1.5},
            ],
            [(2.0, 3.0)],
        ),
        (
            [
                {"start": 2.0, "end": 2.5},
                {"start": 0.0, "end": 0.5},
                {"start": 1.0, "end": 1.5},
            ],
            [(0.5, 1.0), (1.5, 2.0), (2.5, 3.0)],
        ),
        (
            [
                {"start": 1.0, "end": 1.5},
                {"start": 0.0, "end": 2.5, "type": "audio_event"},
            ],
            [(2.5, 3.0)],
        ),
        (
            [
                {"start": 0.0, "end": 2.0},
                {"start": 0.5, "end": 1.0},
            ],
            [(2.0, 3.0)],
        ),
        (
            [
                {"start": 0.0, "end": 3.0, "type": "spacing"},
                {"start": 1.0, "end": 2.0},
            ],
            [(0.0, 1.0), (2.0, 3.0)],
        ),
    ],
    ids=["overlapping", "separate", "audio-event", "ordered-nested", "spacing"],
)
def test_silence_windows_follow_covered_time(words: list[dict], expected: list[tuple]) -> None:
    original = list(words)

    assert timeline._silence_windows(words, 0.0, 3.0) == expected
    assert words == original


@pytest.mark.parametrize("reverse", [False, True], ids=["ordered", "reversed"])
def test_timeline_does_not_shade_speech_from_reordered_words(
    tmp_path: Path, monkeypatch, reverse: bool
) -> None:
    # Keep media decoding independent from the saved image's transcript shading.
    frame = tmp_path / "frame.png"
    Image.new("RGB", (300, 180), "black").save(frame)
    monkeypatch.setattr(timeline, "_extract_frames", lambda *_args: [frame])
    monkeypatch.setattr(timeline, "_extract_waveform", lambda *_args: np.zeros(1400))
    words = [
        {"type": "word", "text": "first", "start": 0.0, "end": 1.5},
        {"type": "word", "text": "second", "start": 1.0, "end": 2.0},
    ]
    transcript = tmp_path / "transcript.json"
    transcript.write_text(json.dumps({"words": words[::-1] if reverse else words}), encoding="utf-8")
    output = tmp_path / "timeline.png"

    timeline.render_timeline_image(
        tmp_path / "video.mp4", 0.0, 3.0,
        output_path=output, transcript_path=transcript, frame_count=1,
    )

    with Image.open(output) as image:
        # The ribbon spans x=40..340. Sample speech at 0.5s and a true gap at 2.5s.
        assert image.getpixel((90, 285)) == timeline.BG
        assert image.getpixel((290, 285)) != timeline.BG
