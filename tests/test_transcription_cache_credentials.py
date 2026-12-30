from __future__ import annotations

import json
import shutil
import sys
import wave
from pathlib import Path

import pytest

from codex_video_use import cli, transcription, utils


pytestmark = pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe is required")


def _source_and_cache(tmp_path: Path, *, cached: bool) -> tuple[Path, Path, Path]:
    source = tmp_path / "clip.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * 1600)
    edit_dir = tmp_path / "edit"
    output = edit_dir / "transcripts" / "clip.json"
    if cached:
        output.parent.mkdir(parents=True)
        output.write_text(json.dumps({
            "source_path": str(source.resolve()),
            "source_size": source.stat().st_size,
            "source_mtime_ns": source.stat().st_mtime_ns,
            "source_audio_track": 0,
            "text": "",
            "words": [],
        }), encoding="utf-8")
    return source, edit_dir, output


def _without_credentials_or_uploads(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(utils, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)

    def forbidden(*_args, **_kwargs):
        pytest.fail("cached transcription must not extract or upload audio")

    monkeypatch.setattr(transcription, "extract_audio_track", forbidden)
    monkeypatch.setattr(transcription, "request_transcript", forbidden)


@pytest.mark.parametrize("batch", [False, True], ids=["single-cli", "batch-cli"])
def test_transcription_cli_reuses_current_cache_without_credentials(tmp_path: Path, monkeypatch, batch: bool) -> None:
    source, edit_dir, output = _source_and_cache(tmp_path, cached=True)
    before = output.read_bytes()
    _without_credentials_or_uploads(tmp_path, monkeypatch)
    command = "codex-video-use-transcribe-batch" if batch else "codex-video-use-transcribe"
    target = tmp_path if batch else source
    monkeypatch.setattr(sys, "argv", [command, str(target), "--edit-dir", str(edit_dir)])

    assert (cli.transcribe_batch_main() if batch else cli.transcribe_main()) == 0

    assert output.read_bytes() == before


@pytest.mark.parametrize("batch", [False, True], ids=["single-cli", "batch-cli"])
@pytest.mark.parametrize("cached", [False, True], ids=["missing-cache", "stale-cache"])
def test_transcription_cli_requires_credentials_for_uncached_audio(
    tmp_path: Path, monkeypatch, batch: bool, cached: bool
) -> None:
    source, edit_dir, output = _source_and_cache(tmp_path, cached=cached)
    if cached:
        # A changed source must still invalidate a previously current cache.
        with source.open("ab") as media:
            media.write(b"changed")
    before = output.read_bytes() if output.exists() else None
    _without_credentials_or_uploads(tmp_path, monkeypatch)
    command = "codex-video-use-transcribe-batch" if batch else "codex-video-use-transcribe"
    target = tmp_path if batch else source
    monkeypatch.setattr(sys, "argv", [command, str(target), "--edit-dir", str(edit_dir)])

    with pytest.raises(SystemExit, match="ELEVENLABS_API_KEY not found"):
        (cli.transcribe_batch_main() if batch else cli.transcribe_main())

    assert (output.read_bytes() if output.exists() else None) == before
