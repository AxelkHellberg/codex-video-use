from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sysconfig

import pytest


def word(**overrides: object) -> dict:
    return {"type": "word", "text": "hello", "start": 0, "end": 1, **overrides}


def run_pack(edit_dir: Path, cwd: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    entrypoint = shutil.which("codex-video-use-pack", path=sysconfig.get_path("scripts"))
    assert entrypoint is not None, "install the project to exercise its console entry point"
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [entrypoint, "--edit-dir", str(edit_dir), *extra],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


INVALID_PAYLOADS = [
    (None, "root"),
    ([], "root"),
    ({}, "words"),
    ({"words": None}, "words"),
    ({"words": {}}, "words"),
    ({"words": "hello"}, "words"),
    ({"words": [None]}, "words[0]"),
    ({"words": ["hello"]}, "words[0]"),
    ({"words": [{"start": 0, "end": 1}]}, "words[0].text"),
    ({"words": [word(text=None)]}, "words[0].text"),
    ({"words": [word(text=17)]}, "words[0].text"),
    ({"words": [word(type="spacing", text=None)]}, "words[0].text"),
    ({"words": [{"text": "hello", "end": 1}]}, "words[0].start"),
    ({"words": [{"text": "hello", "start": 0}]}, "words[0].end"),
    ({"words": [word(start="NaN")]}, "words[0].start"),
    ({"words": [word(start=float("nan"))]}, "words[0].start"),
    ({"words": [word(end=float("inf"))]}, "words[0].end"),
    ({"words": [word(start=-1)]}, "words[0].start"),
    ({"words": [word(end=-1)]}, "words[0].end"),
    ({"words": [word(start=True)]}, "words[0].start"),
    ({"words": [word(end=False)]}, "words[0].end"),
    ({"words": [word(start=2, end=1)]}, "words[0].end"),
    ({"words": [word(start=10**400)]}, "words[0].start"),
    ({"words": [word(end=10**400)]}, "words[0].end"),
    *[
        ({"words": [word()], "duration_seconds": value}, "duration_seconds")
        for value in (None, True, "1", -1, float("nan"), float("inf"), 10**400)
    ],
]


@pytest.mark.parametrize(("payload", "field"), INVALID_PAYLOADS)
def test_pack_cli_rejects_invalid_transcripts_without_replacing_output(
    tmp_path: Path, payload: object, field: str,
) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    # Reject a later invalid file even after a valid one has been processed.
    (transcripts / "a-valid.json").write_text(json.dumps({"words": [word()]}), encoding="utf-8")
    source = transcripts / "z-invalid.json"
    original = json.dumps(payload).encode("utf-8")
    source.write_bytes(original)
    destination = edit_dir / "takes_packed.md"
    destination.write_text("existing report", encoding="utf-8")

    result = run_pack(edit_dir, tmp_path)

    assert result.returncode != 0
    assert str(source) in result.stderr
    assert field in result.stderr
    assert "Traceback" not in result.stderr
    assert destination.read_text(encoding="utf-8") == "existing report"
    assert source.read_bytes() == original


@pytest.mark.parametrize("content", [
    pytest.param(b"{bad json", id="malformed-json"),
    pytest.param(b"\xff\xfe", id="invalid-utf8"),
    pytest.param(b'{"words": [], "duration_seconds": ' + b"1" * 5000 + b"}", id="oversized-integer"),
])
def test_pack_cli_reports_unreadable_json_without_creating_output(
    tmp_path: Path, content: bytes,
) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    source = transcripts / "clip.json"
    source.write_bytes(content)
    output = tmp_path / "report.md"

    result = run_pack(edit_dir, tmp_path, "--output", str(output))

    assert result.returncode != 0
    assert str(source) in result.stderr
    assert "JSON" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()
    assert source.read_bytes() == content


@pytest.mark.parametrize("field", ["text", "speaker_id"])
def test_pack_cli_rejects_surrogate_fields_before_replacing_output(
    tmp_path: Path, field: str,
) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    source = transcripts / "clip.json"
    source.write_text(json.dumps({"words": [word(**{field: "\ud800"})]}), encoding="utf-8")
    output = edit_dir / "takes_packed.md"
    output.write_text("existing report", encoding="utf-8")

    result = run_pack(edit_dir, tmp_path)

    assert result.returncode != 0
    assert str(source) in result.stderr
    assert field in result.stderr
    assert "UTF-8" in result.stderr
    assert "Traceback" not in result.stderr
    assert output.read_text(encoding="utf-8") == "existing report"


@pytest.mark.skipif(os.name != "posix", reason="requires a POSIX filename containing undecodable bytes")
def test_pack_cli_rejects_surrogate_filename_before_replacing_output(tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    source = transcripts / os.fsdecode(b"clip-\xff.json")
    source.write_text(json.dumps({"words": [word()]}), encoding="utf-8")
    output = edit_dir / "takes_packed.md"
    output.write_text("existing report", encoding="utf-8")

    result = run_pack(edit_dir, tmp_path)

    assert result.returncode != 0
    assert "clip-" in result.stderr
    assert "filename" in result.stderr
    assert "UTF-8" in result.stderr
    assert "Traceback" not in result.stderr
    assert output.read_text(encoding="utf-8") == "existing report"


def test_pack_cli_preserves_supplementary_unicode(tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    source = transcripts / "clip-\U0001f3ac.json"
    source.write_text(json.dumps({"words": [
        word(text="music \U0001f3b5", speaker_id="speaker_\U00010437"),
    ]}), encoding="utf-8")

    result = run_pack(edit_dir, tmp_path)

    assert result.returncode == 0, result.stderr
    report = (edit_dir / "takes_packed.md").read_text(encoding="utf-8")
    assert "clip-\U0001f3ac" in report
    assert "S\U00010437 music \U0001f3b5" in report


@pytest.mark.parametrize(("payload", "expected"), [
    ({"words": []}, "duration: 0.0s, 0 phrases"),
    ({"words": [], "duration_seconds": 0}, "duration: 0.0s, 0 phrases"),
    ({"words": [word()], "duration_seconds": 0}, "duration: 1.0s, 1 phrases"),
    ({"words": [word()], "duration_seconds": 4.5}, "duration: 4.5s, 1 phrases"),
    ({"words": [word(text="", start=0, end=0)]}, "duration: 0.0s, 0 phrases"),
    ({"words": [{"text": "manual", "start": 0, "end": 1}]}, "[000.00-001.00] manual"),
    ({"words": [word(type="audio_event", text="music")]}, "[000.00-001.00] (music)"),
    ({"words": [word(type="custom", text="custom")]}, "[000.00-001.00] custom"),
    ({"words": [
        word(text="later", start=0.5, end=1),
        word(text="first", start=0, end=2),
    ]}, "[000.00-002.00] first later"),
    ({"words": [
        word(text="before", start=0, end=0.2),
        {"type": "spacing", "start": 0.2, "end": 1},
        word(text="after", start=1, end=1.5),
    ]}, "duration: 1.5s, 2 phrases"),
])
def test_pack_cli_preserves_valid_manual_and_generated_transcripts(
    tmp_path: Path, payload: object, expected: str,
) -> None:
    edit_dir = tmp_path / "edit"
    transcripts = edit_dir / "transcripts"
    transcripts.mkdir(parents=True)
    source = transcripts / "clip.json"
    original = json.dumps(payload).encode("utf-8")
    source.write_bytes(original)
    output = tmp_path / "packed.md"

    result = run_pack(edit_dir, tmp_path, "--output", str(output))

    assert result.returncode == 0, result.stderr
    assert expected in output.read_text(encoding="utf-8")
    assert source.read_bytes() == original
