from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from codex_video_use.rendering import build_master_srt, composite_output


def write_transcript(edit_dir: Path, start: float, end: float) -> None:
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir()
    (transcripts / "clip.json").write_text(
        json.dumps(
            {"words": [{"text": "last", "type": "word", "start": start, "end": end}]}
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("word_start", "word_end", "segment_start", "segment_end", "expected"),
    [
        (0.95, 0.95, 0.0, 1.0, "00:00:00,950 --> 00:00:01,000"),
        (10.95, 10.95, 10.0, 11.0, "00:00:00,950 --> 00:00:01,000"),
        (0.25, 0.25, 0.0, 1.0, "00:00:00,250 --> 00:00:00,600"),
        (0.95, 0.98, 0.0, 1.0, "00:00:00,950 --> 00:00:00,980"),
    ],
    ids=["end-of-cut", "trimmed-source", "interior-fallback", "positive-duration"],
)
def test_caption_fallback_stays_inside_its_edit_segment(
    tmp_path: Path,
    word_start: float,
    word_end: float,
    segment_start: float,
    segment_end: float,
    expected: str,
) -> None:
    write_transcript(tmp_path, word_start, word_end)
    edl = {
        "sources": {"clip": "clip.mp4"},
        "segments": [{"source": "clip", "start": segment_start, "end": segment_end}],
    }

    output = build_master_srt(edl, tmp_path, tmp_path / "master.srt")

    assert output.read_text(encoding="utf-8").splitlines() == ["1", expected, "LAST"]


def test_caption_fallback_keeps_each_repeated_cut_boundary(tmp_path: Path) -> None:
    write_transcript(tmp_path, 0.95, 0.95)
    edl = {
        "sources": {"clip": "clip.mp4"},
        "segments": [
            {"source": "clip", "start": 0.0, "end": 1.0},
            {"source": "clip", "start": 0.0, "end": 1.0},
        ],
    }

    output = build_master_srt(edl, tmp_path, tmp_path / "master.srt")

    assert output.read_text(encoding="utf-8").splitlines() == [
        "1", "00:00:00,950 --> 00:00:01,000", "LAST", "",
        "2", "00:00:01,950 --> 00:00:02,000", "LAST",
    ]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
def test_rendered_caption_disappears_at_the_next_cut(tmp_path: Path) -> None:
    write_transcript(tmp_path, 0.95, 0.95)
    edl = {
        "sources": {"clip": "clip.mp4"},
        "segments": [
            {"source": "clip", "start": 0.0, "end": 1.0},
            {"source": "clip", "start": 0.0, "end": 1.0},
        ],
    }
    subtitles = build_master_srt(edl, tmp_path, tmp_path / "master.srt")
    base = tmp_path / "base.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=20:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(base),
        ],
        check=True, stdin=subprocess.DEVNULL, capture_output=True,
    )
    output = tmp_path / "captioned.mp4"
    composite_output(
        base, overlays=[], subtitles_path=subtitles, output_path=output, edit_dir=tmp_path,
    )
    decoded = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(output), "-map", "0:v:0",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        check=True, stdin=subprocess.DEVNULL, capture_output=True,
    ).stdout
    frames = np.frombuffer(decoded, dtype=np.uint8).reshape(-1, 360, 640, 3)

    assert len(frames) == 40
    assert np.count_nonzero(frames[19].max(axis=2) > 160) > 0  # 0.95s, before the cut
    assert np.count_nonzero(frames[39].max(axis=2) > 160) > 0  # 1.95s, second cue
    assert not np.any(frames[20:39] > 160)  # 1.00s through 1.90s, after the first cut
