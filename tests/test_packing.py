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


def _run_pack_cli(edit_dir: Path, output: Path | None, *, cwd: Path) -> subprocess.CompletedProcess[str]:
    command = [str(Path(sys.executable).with_name("codex-video-use-pack")), "--edit-dir", str(edit_dir)]
    if output is not None:
        command += ["--output", str(output)]
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize(
    "alias",
    [
        "direct", "relative", "normalized", "symlink", "symlink-parent", "source-symlink",
        "hardlink", "later-source", "default-hardlink", "default-symlink",
    ],
)
def test_pack_cli_preserves_transcripts_when_output_aliases_input(tmp_path: Path, alias: str) -> None:
    edit_dir = tmp_path / "edit"
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True)
    original = (FIXTURE_DIR / "transcript_sample.json").read_bytes()
    first = transcripts_dir / "first.json"
    second = transcripts_dir / "second.json"
    first.write_bytes(original)
    second.write_bytes(original)
    packed = edit_dir / "takes_packed.md"
    packed.write_text("previous packed output\n", encoding="utf-8")
    previous_packed = packed.read_bytes()
    selected_edit_dir = edit_dir

    if alias == "direct":
        output = first
    elif alias == "relative":
        selected_edit_dir = Path("edit")
        output = Path("edit/transcripts/first.json")
    elif alias == "normalized":
        output = transcripts_dir / ".." / "transcripts" / "first.json"
    elif alias == "symlink":
        output = tmp_path / "packed.md"
        output.symlink_to(first)
    elif alias == "symlink-parent":
        parent_alias = tmp_path / "transcript-alias"
        parent_alias.symlink_to(transcripts_dir, target_is_directory=True)
        output = parent_alias / "first.json"
    elif alias == "hardlink":
        output = tmp_path / "packed.md"
        output.hardlink_to(first)
    elif alias == "source-symlink":
        output = tmp_path / "source.json"
        output.write_bytes(original)
        first.unlink()
        first.symlink_to(output)
    elif alias == "later-source":
        output = second
    else:
        packed.unlink()
        if alias == "default-hardlink":
            packed.hardlink_to(first)
        else:
            packed.symlink_to(first)
        previous_packed = original
        output = None

    result = _run_pack_cli(selected_edit_dir, output, cwd=tmp_path)

    assert first.read_bytes() == original
    assert second.read_bytes() == original
    assert packed.read_bytes() == previous_packed
    assert result.returncode != 0
    assert "source transcript" in result.stderr


@pytest.mark.parametrize("output_kind", ["default", "custom", "separate-symlink"])
def test_pack_cli_still_replaces_regular_markdown_output(tmp_path: Path, output_kind: str) -> None:
    edit_dir = tmp_path / "edit"
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True)
    source = transcripts_dir / "take.json"
    original = (FIXTURE_DIR / "transcript_sample.json").read_bytes()
    source.write_bytes(original)
    destination = edit_dir / ("takes_packed.md" if output_kind == "default" else "custom.md")
    destination.write_text("previous packed output\n", encoding="utf-8")
    output = None if output_kind == "default" else destination
    if output_kind == "separate-symlink":
        output = tmp_path / "packed-alias.md"
        output.symlink_to(destination)

    result = _run_pack_cli(edit_dir, output, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert source.read_bytes() == original
    assert destination.read_text(encoding="utf-8").startswith("# Packed transcripts\n")
    assert "Hello world" in destination.read_text(encoding="utf-8")

