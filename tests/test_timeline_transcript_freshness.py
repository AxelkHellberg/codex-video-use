from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image
import pytest


pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")


@pytest.fixture(scope="module")
def media_bytes(tmp_path_factory) -> bytes:
    source = tmp_path_factory.mktemp("timeline-media") / "clip.mp4"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=5:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(source),
    ], check=True, capture_output=True)
    return source.read_bytes()


def fixture_files(tmp_path: Path, media_bytes: bytes, *, explicit: bool = True):
    source = tmp_path / "clip.mp4"
    source.write_bytes(media_bytes)
    transcript = tmp_path / "chosen.json" if explicit else tmp_path / "edit" / "transcripts" / "clip.json"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    stat = source.stat()
    payload = {
        "source_path": str(source),
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "words": [{"type": "word", "text": "original", "start": 0.1, "end": 0.3}],
    }
    return source, transcript, payload


def run_timeline(source: Path, transcript: Path | None, output: Path, *, env=None):
    installed = Path(sys.executable).with_name("codex-video-use-timeline-view")
    executable = str(installed) if installed.is_file() else shutil.which("codex-video-use-timeline-view")
    assert executable is not None, "Install the package to exercise its timeline CLI"
    command = [executable, str(source), "0", "0.8", "--frames", "1", "-o", str(output)]
    if transcript is not None:
        command.extend(["--transcript", str(transcript)])
    return subprocess.run(command, capture_output=True, text=True, timeout=30, env=env)


@pytest.mark.parametrize("explicit", [True, False], ids=["explicit", "discovered"])
@pytest.mark.parametrize("change", ["different-source", "size", "mtime", "invalid-path", "invalid-size", "invalid-mtime"])
def test_stale_timeline_transcript_preserves_output_before_media_work(
    tmp_path: Path, media_bytes: bytes, explicit: bool, change: str,
) -> None:
    source, transcript, payload = fixture_files(tmp_path, media_bytes, explicit=explicit)
    if change == "different-source":
        other = tmp_path / "other" / source.name
        other.parent.mkdir()
        other.write_bytes(source.read_bytes())
        os.utime(other, ns=(source.stat().st_atime_ns, source.stat().st_mtime_ns))
        payload["source_path"] = str(other)
    elif change == "size":
        source.write_bytes(source.read_bytes() + b"changed footage")
    elif change == "mtime":
        stat = source.stat()
        os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    else:
        payload[{"invalid-path": "source_path", "invalid-size": "source_size", "invalid-mtime": "source_mtime_ns"}[change]] = {
            "invalid-path": None, "invalid-size": True, "invalid-mtime": "not a timestamp",
        }[change]
    transcript.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "timeline.png"
    output.write_bytes(b"completed timeline")
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    commands = tmp_path / "commands"
    commands.mkdir()
    marker = tmp_path / "ffmpeg-invoked"
    ffmpeg = commands / "ffmpeg"
    ffmpeg.write_text('#!/bin/sh\nprintf invoked > "$TIMELINE_MEDIA_MARKER"\nexit 99\n', encoding="utf-8")
    ffmpeg.chmod(0o755)
    env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ["PATH"], TIMELINE_MEDIA_MARKER=str(marker))

    result = run_timeline(source, transcript if explicit else None, output, env=env)

    assert result.returncode != 0
    assert "stale or incompatible" in result.stderr
    assert str(transcript) in result.stderr
    assert "Transcribe" in result.stderr
    assert "Traceback" not in result.stderr
    assert not marker.exists()
    assert output.read_bytes() == b"completed timeline"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_digest


@pytest.mark.parametrize("metadata", ["all", "path-only", "size-only", "mtime-only", "none", "alias"])
def test_matching_and_manual_transcripts_still_render_words(
    tmp_path: Path, media_bytes: bytes, metadata: str,
) -> None:
    source, transcript, payload = fixture_files(tmp_path, media_bytes)
    if metadata in ("path-only", "size-only", "mtime-only", "none"):
        keep = {"path-only": "source_path", "size-only": "source_size", "mtime-only": "source_mtime_ns"}.get(metadata)
        for field in ("source_path", "source_size", "source_mtime_ns"):
            if field != keep:
                del payload[field]
    elif metadata == "alias":
        alias = tmp_path / "alias.mp4"
        alias.symlink_to(source)
        payload["source_path"] = str(alias)
    transcript.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "timeline.png"

    result = run_timeline(source, transcript, output)

    assert result.returncode == 0, result.stderr
    with Image.open(output) as image:
        assert image.width >= 1600
        word_region = image.convert("RGB").crop((0, 450, image.width, 490))
        colors = word_region.getcolors(word_region.width * word_region.height)
        assert any(red > 180 and 60 < green < 190 and blue < 100 for _, (red, green, blue) in colors)
