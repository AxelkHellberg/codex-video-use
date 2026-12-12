from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image
import pytest

from codex_video_use.timeline import render_timeline_image


@pytest.fixture(scope="module")
def clip_bytes(tmp_path_factory) -> bytes:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is required")
    clip = tmp_path_factory.mktemp("timeline-source") / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=c=red:s=64x64:r=10:d=2", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=2", "-c:v", "libx264",
            "-c:a", "aac", "-shortest", str(clip),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return clip.read_bytes()


def _inputs(tmp_path: Path, media: bytes) -> tuple[Path, Path]:
    video = tmp_path / "clip.mp4"
    video.write_bytes(media)
    transcript = tmp_path / "edit" / "transcripts" / "clip.json"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(
        json.dumps({"words": [{"type": "word", "text": "hello", "start": 0.2, "end": 0.5}]}),
        encoding="utf-8",
    )
    return video, transcript


def _cli(video: Path, output: Path, transcript: Path | None = None, **kwargs):
    command = [
        str(Path(sys.executable).with_name("codex-video-use-timeline-view")),
        str(video), "0.1", "1.0", "--frames", "1", "-o", str(output),
    ]
    if transcript is not None:
        command += ["--transcript", str(transcript)]
    return subprocess.run(command, capture_output=True, text=True, timeout=30, **kwargs)


@pytest.mark.parametrize("source", ["video", "explicit-transcript", "discovered-transcript"])
def test_timeline_cli_preserves_hardlinked_inputs(tmp_path: Path, clip_bytes: bytes, source: str) -> None:
    video, transcript = _inputs(tmp_path, clip_bytes)
    original_transcript = transcript.read_bytes()
    output = tmp_path / "decision.png"
    os.link(video if source == "video" else transcript, output)

    result = _cli(video, output, transcript if source == "explicit-transcript" else None)

    assert result.returncode != 0
    assert "timeline output must not overwrite" in result.stderr
    assert video.read_bytes() == clip_bytes
    assert transcript.read_bytes() == original_transcript
    assert output.samefile(video if source == "video" else transcript)


@pytest.mark.parametrize("source", ["video", "transcript"])
@pytest.mark.parametrize("alias", ["direct", "normalized", "symlink"])
def test_timeline_cli_rejects_aliases_before_media_work(tmp_path: Path, source: str, alias: str) -> None:
    video, transcript = _inputs(tmp_path, b"source video must remain untouched")
    original_transcript = transcript.read_bytes()
    target = video if source == "video" else transcript
    output = target
    if alias == "normalized":
        nested = target.parent / "nested"
        nested.mkdir()
        output = nested / ".." / target.name
    elif alias == "symlink":
        output = tmp_path / "decision.png"
        output.symlink_to(target)
    sentinel_dir = tmp_path / "bin"
    sentinel_dir.mkdir()
    marker = tmp_path / "media-started"
    for name in ("ffmpeg", "ffprobe"):
        sentinel = sentinel_dir / name
        sentinel.write_text("#!/bin/sh\nprintf called > \"$TIMELINE_MEDIA_MARKER\"\nexit 91\n", encoding="utf-8")
        sentinel.chmod(0o755)
    env = dict(os.environ, PATH=str(sentinel_dir), TIMELINE_MEDIA_MARKER=str(marker))

    result = _cli(video, output, transcript, env=env)

    assert result.returncode != 0
    assert "timeline output must not overwrite" in result.stderr
    assert not marker.exists()
    assert video.read_bytes() == b"source video must remain untouched"
    assert transcript.read_bytes() == original_transcript


@pytest.mark.parametrize("source", ["video", "transcript"])
def test_timeline_python_api_preserves_symlinked_inputs(tmp_path: Path, clip_bytes: bytes, source: str) -> None:
    video, transcript = _inputs(tmp_path, clip_bytes)
    original_transcript = transcript.read_bytes()
    output = tmp_path / "decision.png"
    output.symlink_to(video if source == "video" else transcript)

    with pytest.raises(ValueError, match="timeline output must not overwrite"):
        render_timeline_image(video, 0.1, 1.0, output_path=output, transcript_path=transcript, frame_count=1)

    assert video.read_bytes() == clip_bytes
    assert transcript.read_bytes() == original_transcript
    assert output.is_symlink()


@pytest.mark.parametrize("transcript_mode", ["explicit", "discovered", "absent"])
def test_timeline_cli_replaces_normal_images(tmp_path: Path, clip_bytes: bytes, transcript_mode: str) -> None:
    video, transcript = _inputs(tmp_path, clip_bytes)
    original_transcript = transcript.read_bytes()
    if transcript_mode == "absent":
        transcript.unlink()
    output = tmp_path / "verify" / "decision.png"
    if transcript_mode != "absent":
        output.parent.mkdir()
        output.write_bytes(b"old decision image")

    result = _cli(video, output, transcript if transcript_mode == "explicit" else None)

    assert result.returncode == 0, result.stderr
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.width >= 1600
        assert image.height == 520
    assert video.read_bytes() == clip_bytes
    if transcript_mode != "absent":
        assert transcript.read_bytes() == original_transcript
