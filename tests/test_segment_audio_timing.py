from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from codex_video_use import rendering


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe required",
)
SAMPLE_RATE = 48_000


def _command(args: list[str]) -> bytes:
    return subprocess.run(args, check=True, capture_output=True).stdout


def _make_source(path: Path, *, audio_start: float, audio_end: float, offset: float = 0) -> None:
    _command([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "color=c=black:s=96x64:r=25:d=2",
        "-itsoffset", str(audio_start),
        "-f", "lavfi", "-i",
        f"sine=frequency=600:sample_rate={SAMPLE_RATE}:duration={audio_end - audio_start}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-output_ts_offset", str(offset), str(path),
    ])


def _decode_audio(path: Path) -> np.ndarray:
    # Reconstruct timestamp gaps so this measures the media clock, not merely
    # the concatenation of whichever audio frames happen to be present.
    data = _command([
        "ffmpeg", "-v", "error", "-i", str(path), "-vn",
        "-af", "aresample=async=1:first_pts=0",
        "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-",
    ])
    return np.frombuffer(data, dtype="<f4")


def _assert_window(pcm: np.ndarray, start: float, end: float, *, audible: bool) -> None:
    window = pcm[round(start * SAMPLE_RATE):round(end * SAMPLE_RATE)]
    assert len(window) == round((end - start) * SAMPLE_RATE)
    rms = float(np.sqrt(np.mean(window ** 2)))
    if audible:
        assert rms > 0.02
    else:
        assert rms < 0.001


def _extract(source: Path, output: Path, monkeypatch, *, start: float = 0, end: float = 2) -> None:
    # Retain real decoding, filtering and encoding at a small test canvas.
    monkeypatch.setattr(rendering, "_target_canvas", lambda *_args, **_kwargs: (96, 64))
    rendering.extract_segment(
        source, start=start, end=end, grade=None, output_path=output,
        preview=True, output_fps="25",
    )


@pytest.mark.parametrize("preview", [True, False], ids=["preview", "final"])
def test_short_audio_keeps_next_segment_at_its_video_time(tmp_path: Path, monkeypatch, preview: bool) -> None:
    clips = []
    for index, audio_end in enumerate((0.4, 2.0)):
        source = tmp_path / f"source-{index}.mp4"
        _make_source(source, audio_start=0, audio_end=audio_end)
        original = source.read_bytes()
        clip = tmp_path / f"clip-{index}.mp4"
        _extract(source, clip, monkeypatch)
        assert source.read_bytes() == original
        clips.append(clip)
    joined = tmp_path / "joined.mp4"
    rendering.concat_segments(clips, joined, tmp_path)
    output = tmp_path / "normalized.mp4"
    rendering.normalize_audio(joined, output, preview=preview)

    info = json.loads(_command([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
        "-of", "json", str(output),
    ]))
    for stream in info["streams"]:
        # AAC framing and loudnorm's output tail can add a short padding budget.
        assert float(stream["duration"]) == pytest.approx(4, abs=0.15)
    pcm = _decode_audio(output)
    assert len(pcm) / SAMPLE_RATE == pytest.approx(4, abs=0.15)
    _assert_window(pcm, 0.15, 0.25, audible=True)
    _assert_window(pcm, 0.8, 1.0, audible=False)
    _assert_window(pcm, 2.4, 2.6, audible=True)
    _assert_window(pcm, 3.5, 3.7, audible=True)


@pytest.mark.parametrize("start,end,offset", [(0, 2, 0), (0.5, 1.5, 0), (0.5, 1.5, 5)])
def test_delayed_audio_retains_leading_and_trailing_silence(
    tmp_path: Path, monkeypatch, start: float, end: float, offset: float,
) -> None:
    source = tmp_path / "source.mp4"
    _make_source(source, audio_start=0.8, audio_end=1.2, offset=offset)
    clip = tmp_path / "clip.mp4"
    _extract(source, clip, monkeypatch, start=start, end=end)
    pcm = _decode_audio(clip)
    assert len(pcm) / SAMPLE_RATE == pytest.approx(end - start, abs=0.08)
    _assert_window(pcm, 0.1, 0.2, audible=False)
    _assert_window(pcm, 0.95 - start, 1.05 - start, audible=True)
    _assert_window(pcm, end - start - 0.2, end - start - 0.1, audible=False)


def test_cut_after_audio_ends_retains_a_full_silent_stream(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.mp4"
    _make_source(source, audio_start=0, audio_end=0.4)
    clip = tmp_path / "clip.mp4"
    _extract(source, clip, monkeypatch, start=0.8, end=1.8)
    pcm = _decode_audio(clip)
    assert len(pcm) / SAMPLE_RATE == pytest.approx(1, abs=0.08)
    _assert_window(pcm, 0.1, 0.9, audible=False)


def test_full_length_audio_remains_audible_throughout(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.mp4"
    _make_source(source, audio_start=0, audio_end=2)
    clip = tmp_path / "clip.mp4"
    _extract(source, clip, monkeypatch)
    pcm = _decode_audio(clip)
    assert len(pcm) / SAMPLE_RATE == pytest.approx(2, abs=0.08)
    _assert_window(pcm, 0.15, 0.25, audible=True)
    _assert_window(pcm, 1.7, 1.8, audible=True)
