from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)


@pytest.fixture
def edit(tmp_path: Path) -> tuple[Path, Path, bytes]:
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10:d=0.8",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.8",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
        ],
        check=True, capture_output=True, timeout=60,
    )
    edl = tmp_path / "edl.json"
    edl.write_text(json.dumps({
        "sources": {"source": str(source)},
        "segments": [{"source": "source", "start": 0, "end": 0.6}],
    }), encoding="utf-8")
    return edl, source, hashlib.sha256(source.read_bytes()).digest()


def _render(edl: Path, *options: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    command = shutil.which("codex-video-use-render")
    assert command is not None, "install the package to test its console entry point"
    output = edl.parent / "preview.mp4"
    result = subprocess.run(
        [command, str(edl), "-o", str(output), "--preview", *options],
        capture_output=True, text=True, timeout=60,
    )
    return result, output


def _frame(output: Path) -> np.ndarray:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    streams = json.loads(probe.stdout)["streams"]
    video = next(stream for stream in streams if stream["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1280, 720)
    assert float(video["duration"]) == pytest.approx(0.6, abs=0.06)
    assert any(stream["codec_type"] == "audio" for stream in streams)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"],
        check=True, capture_output=True, timeout=60,
    )
    decoded = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "0.3", "-i", str(output),
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True, timeout=60,
    )
    return np.frombuffer(decoded.stdout, dtype=np.uint8).reshape(720, 1280, 3)


@pytest.mark.parametrize("words", [
    None,
    [],
    [{"type": "audio_event", "text": "music", "start": 0.1, "end": 0.5}],
    [{"type": "word", "text": "later", "start": 0.65, "end": 0.75}],
    [{"type": "word", "text": " ", "start": 0.1, "end": 0.5}],
], ids=["missing-transcript", "empty-transcript", "audio-event", "outside-edit", "blank-word"])
def test_generated_subtitles_with_no_cues_render_normally(edit, words) -> None:
    edl, source, original_hash = edit
    if words is not None:
        transcripts = edl.parent / "transcripts"
        transcripts.mkdir()
        (transcripts / "source.json").write_text(json.dumps({"words": words}), encoding="utf-8")
    # Exercise normalization as well as the direct composition path.
    options = [] if words is None else ["--no-normalize"]
    result, output = _render(edl, "--build-subtitles", *options)
    assert result.returncode == 0, result.stderr
    assert (edl.parent / "master.srt").read_bytes() == b""
    assert _frame(output).max() < 16
    assert hashlib.sha256(source.read_bytes()).digest() == original_hash


def test_generated_nonempty_subtitles_still_burn_visible_captions(edit) -> None:
    edl, source, original_hash = edit
    transcripts = edl.parent / "transcripts"
    transcripts.mkdir()
    (transcripts / "source.json").write_text(json.dumps({"words": [
        {"type": "word", "text": "hello", "start": 0.1, "end": 0.5},
    ]}), encoding="utf-8")
    result, output = _render(edl, "--build-subtitles", "--no-normalize")
    assert result.returncode == 0, result.stderr
    assert "HELLO" in (edl.parent / "master.srt").read_text(encoding="utf-8")
    assert np.count_nonzero(_frame(output)[360:] > 128) > 100
    assert hashlib.sha256(source.read_bytes()).digest() == original_hash


def test_explicit_empty_subtitles_still_report_invalid_input(edit) -> None:
    edl, source, original_hash = edit
    subtitles = edl.parent / "explicit.srt"
    subtitles.write_bytes(b"")
    payload = json.loads(edl.read_text(encoding="utf-8"))
    payload["subtitles"] = subtitles.name
    edl.write_text(json.dumps(payload), encoding="utf-8")
    result, _ = _render(edl, "--no-normalize")
    assert result.returncode != 0
    assert "subtitles" in result.stderr
    assert subtitles.read_bytes() == b""
    assert hashlib.sha256(source.read_bytes()).digest() == original_hash
