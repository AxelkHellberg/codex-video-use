from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)


def _cli(video: Path, output: Path, transcript: Path | None, *, env: dict[str, str] | None = None):
    command = [
        str(Path(sys.executable).with_name("codex-video-use-timeline-view")),
        str(video), "0", "1", "--frames", "1", "-o", str(output),
    ]
    if transcript is not None:
        command += ["--transcript", str(transcript)]
    return subprocess.run(command, text=True, capture_output=True, env=env, timeout=30)


@pytest.fixture(scope="module", params=[0, 1])
def media(request, tmp_path_factory):
    root = tmp_path_factory.mktemp(f"audio-track-{request.param}")
    source = root / "source.mp4"
    signals = ["anullsrc=r=48000:cl=mono", "sine=frequency=880:sample_rate=48000"]
    if request.param == 0:
        signals.reverse()
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10:d=2",
        "-f", "lavfi", "-i", signals[0],
        "-f", "lavfi", "-i", signals[1],
        "-map", "0:v", "-map", "1:a", "-map", "2:a",
        "-t", "2", "-ac:a:1", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-disposition:a:0", "0", "-disposition:a:1", "default", str(source),
    ], check=True, capture_output=True, timeout=30)
    return source, request.param


def _wave_pixels(path: Path) -> int:
    with Image.open(path) as image:
        pixels = np.asarray(image)[281:400, 40:361]
        return int(np.count_nonzero(np.all(pixels == (119, 181, 255), axis=2)))


@pytest.mark.parametrize("track", [0, 1])
def test_cli_waveform_uses_transcript_audio_track(media, tmp_path: Path, track: int):
    source, tonal_track = media
    transcript = tmp_path / "selected.json"
    transcript.write_text(json.dumps({"source_audio_track": track, "words": []}), encoding="utf-8")
    output = tmp_path / "timeline.png"

    result = _cli(source, output, transcript)

    assert result.returncode == 0, result.stderr
    pixels = _wave_pixels(output)
    assert pixels > 5_000 if track == tonal_track else pixels < 500


@pytest.mark.parametrize("transcript_kind", ["manual", "absent", "discovered"])
def test_cli_uses_track_zero_without_metadata_and_discovers_recorded_tracks(media, tmp_path: Path, transcript_kind: str):
    source, tonal_track = media
    local_source = tmp_path / "local.mp4"
    shutil.copyfile(source, local_source)
    transcript = None
    expected_track = 0
    if transcript_kind == "manual":
        transcript = tmp_path / "manual.json"
        transcript.write_text('{"words": []}', encoding="utf-8")
    elif transcript_kind == "discovered":
        expected_track = 1
        discovered = tmp_path / "edit" / "transcripts" / "local.json"
        discovered.parent.mkdir(parents=True)
        discovered.write_text('{"source_audio_track": 1, "words": []}', encoding="utf-8")
    output = tmp_path / "timeline.png"

    result = _cli(local_source, output, transcript)

    assert result.returncode == 0, result.stderr
    pixels = _wave_pixels(output)
    assert pixels > 5_000 if expected_track == tonal_track else pixels < 500


@pytest.mark.parametrize("track", [None, True, False, -1, 0.5, "1", [], {}])
def test_cli_rejects_invalid_recorded_track_before_media_processing(tmp_path: Path, track):
    transcript = tmp_path / "transcript.json"
    transcript.write_text(json.dumps({"source_audio_track": track, "words": []}), encoding="utf-8")
    output = tmp_path / "timeline.png"
    output.write_bytes(b"previous timeline")
    marker = tmp_path / "media-was-run"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        sentinel = bin_dir / name
        sentinel.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 91\n", encoding="utf-8")
        sentinel.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    result = _cli(tmp_path / "not-opened.mp4", output, transcript, env=env)

    assert result.returncode != 0
    assert "source_audio_track" in result.stderr
    assert "nonnegative integer" in result.stderr
    assert not marker.exists()
    assert output.read_bytes() == b"previous timeline"


@pytest.mark.parametrize("track", [2, 99])
def test_cli_reports_unavailable_recorded_track_without_replacing_output(media, tmp_path: Path, track: int):
    source, _ = media
    transcript = tmp_path / "transcript.json"
    transcript.write_text(json.dumps({"source_audio_track": track, "words": []}), encoding="utf-8")
    output = tmp_path / "timeline.png"
    output.write_bytes(b"previous timeline")

    result = _cli(source, output, transcript)

    assert result.returncode != 0
    assert f"audio track {track}" in result.stderr
    assert "2 audio track(s)" in result.stderr
    assert output.read_bytes() == b"previous timeline"
