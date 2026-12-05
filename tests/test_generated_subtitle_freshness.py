from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from codex_video_use import rendering


def _fixture(edit_dir: Path) -> tuple[dict, Path, Path, dict]:
    source = edit_dir / "footage" / "clip.mp4"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"original media")
    stat = source.stat()
    payload = {
        "source_path": str(source.resolve()),
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "words": [{"text": "original", "type": "word", "start": 0.0, "end": 0.5}],
    }
    transcript = edit_dir / "transcripts" / "clip.json"
    transcript.parent.mkdir()
    transcript.write_text(json.dumps(payload), encoding="utf-8")
    edl = {
        "sources": {"selected": "footage/clip.mp4"},
        "segments": [{"source": "selected", "start": 0.0, "end": 1.0}],
    }
    return edl, source, transcript, payload


@pytest.mark.parametrize("change", ["different-source", "size", "mtime", "removed"])
def test_stale_transcript_does_not_replace_completed_subtitles(tmp_path: Path, change: str) -> None:
    edl, source, transcript, payload = _fixture(tmp_path)
    if change == "different-source":
        replacement = tmp_path / "other" / source.name
        replacement.parent.mkdir()
        replacement.write_bytes(source.read_bytes())
        os.utime(replacement, ns=(source.stat().st_atime_ns, source.stat().st_mtime_ns))
        edl["sources"]["selected"] = str(replacement)
    elif change == "size":
        source.write_bytes(b"changed and longer media")
    elif change == "mtime":
        stat = source.stat()
        os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    else:
        source.unlink()
    output = tmp_path / "master.srt"
    output.write_text("completed subtitles", encoding="utf-8")

    with pytest.raises(SystemExit, match="transcript for source 'selected'") as error:
        rendering.build_master_srt(edl, tmp_path, output)

    assert str(transcript) in str(error.value)
    assert "Transcribe" in str(error.value)
    assert "--no-subtitles" in str(error.value)
    assert output.read_text(encoding="utf-8") == "completed subtitles"


@pytest.mark.parametrize("field,value", [
    ("source_path", None), ("source_path", 42), ("source_path", ""),
    ("source_size", True), ("source_size", "14"), ("source_size", None),
    ("source_mtime_ns", False), ("source_mtime_ns", "not a timestamp"),
])
def test_malformed_source_metadata_does_not_create_subtitles(
    tmp_path: Path, field: str, value: object,
) -> None:
    edl, source, transcript, payload = _fixture(tmp_path)
    payload[field] = value
    transcript.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "master.srt"

    with pytest.raises(SystemExit, match="transcript for source 'selected'"):
        rendering.build_master_srt(edl, tmp_path, output)

    assert not output.exists()


@pytest.mark.parametrize("metadata", ["all", "path-only", "size-only", "mtime-only", "none", "alias"])
def test_matching_and_legacy_transcript_metadata_remain_supported(tmp_path: Path, metadata: str) -> None:
    edl, source, transcript, payload = _fixture(tmp_path)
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

    output = rendering.build_master_srt(edl, tmp_path, tmp_path / "master.srt")

    assert "ORIGINAL" in output.read_text(encoding="utf-8")


def test_render_checks_later_transcript_freshness_before_media_or_output_work(
    tmp_path: Path, monkeypatch,
) -> None:
    edit_dir = tmp_path / "edit"
    edl, source, transcript, payload = _fixture(edit_dir)
    edl["sources"]["first"] = "missing-legacy.mp4"
    edl["segments"].insert(0, {"source": "first", "start": 0.0, "end": 1.0})
    (transcript.parent / "first.json").write_text(json.dumps({"words": []}), encoding="utf-8")
    source.write_bytes(b"replacement source")
    edl_path = edit_dir / "edl.json"
    edl_path.write_text(json.dumps(edl), encoding="utf-8")
    output = tmp_path / "exports" / "final.mp4"

    def unexpected_media(*args, **kwargs):
        pytest.fail("media work started before stale transcript preflight")

    monkeypatch.setattr(rendering, "_probe_source_fps", unexpected_media)
    monkeypatch.setattr(rendering, "run", unexpected_media)

    with pytest.raises(SystemExit, match="transcript for source 'selected'"):
        rendering.render_edl(edl_path, output_path=output, build_subtitles_flag=True)

    assert not output.parent.exists()
    assert not (edit_dir / "clips").exists()
    assert not (edit_dir / "master.srt").exists()
