from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from codex_video_use.packing import group_words, pack_edit_dir
from codex_video_use.utils import load_json


FIXTURE_DIR = Path(__file__).parent / "fixtures"


def test_group_words_breaks_on_silence_and_speaker_change() -> None:
    payload = load_json(FIXTURE_DIR / "transcript_sample.json")
    phrases = group_words(payload["words"], silence_threshold=0.5)
    assert len(phrases) == 2
    assert phrases[0]["text"] == "Hello world"
    assert phrases[0]["speaker"] == "0"
    assert phrases[1]["text"] == "Next line"
    assert phrases[1]["speaker"] == "1"


def test_pack_edit_dir_writes_markdown(tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True)
    fixture = FIXTURE_DIR / "transcript_sample.json"
    (transcripts_dir / "clip_001.json").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")
    output = pack_edit_dir(edit_dir)
    text = output.read_text(encoding="utf-8")
    assert "clip_001" in text
    assert "Hello world" in text


@pytest.mark.parametrize("relative", [False, True])
def test_pack_cli_creates_custom_output_parent_directories(tmp_path: Path, relative: bool) -> None:
    edit_dir = tmp_path / "edit"
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True)
    original = (FIXTURE_DIR / "transcript_sample.json").read_bytes()
    source = transcripts_dir / "clip.json"
    source.write_bytes(original)
    output = Path("reports/nested/takes.md")
    if not relative:
        output = tmp_path / output
    command = Path(sys.executable).with_name("codex-video-use-pack")

    result = subprocess.run(
        [str(command), "--edit-dir", str(edit_dir), "--output", str(output)],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )

    assert result.returncode == 0, result.stderr
    destination = tmp_path / output
    text = destination.read_text(encoding="utf-8")
    assert text.startswith("# Packed transcripts\n")
    assert "Hello world" in text
    assert source.read_bytes() == original

