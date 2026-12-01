from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from codex_video_use.rendering import _chunk_words, build_master_srt


def _write_captions(tmp_path: Path, words: list[dict], segments: list[dict]) -> str:
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    (transcripts / "clip.json").write_text(json.dumps({"words": words}), encoding="utf-8")
    edl = {"sources": {"clip": "clip.mp4"}, "segments": segments}
    output = build_master_srt(edl, tmp_path, tmp_path / "master.srt")
    return output.read_text(encoding="utf-8")


def test_generated_captions_follow_word_times_instead_of_storage_order(tmp_path: Path) -> None:
    words = [
        {"type": "word", "text": "later", "start": 2.0, "end": 2.2},
        {"type": "word", "text": "earlier", "start": 0.0, "end": 0.2},
    ]

    text = _write_captions(tmp_path, words, [{"source": "clip", "start": 0, "end": 3}])

    assert text == (
        "1\n00:00:00,000 --> 00:00:00,200\nEARLIER\n\n"
        "2\n00:00:02,000 --> 00:00:02,200\nLATER\n"
    )


def test_unordered_caption_words_keep_segment_clipping_and_timeline_offsets(tmp_path: Path) -> None:
    words = [
        {"type": "word", "text": "later", "start": 2.0, "end": 2.8},
        {"type": "word", "text": "earlier", "start": 0.8, "end": 1.4},
    ]
    segment = {"source": "clip", "start": 1, "end": 2.5}

    text = _write_captions(tmp_path, words, [segment, segment])

    assert text == (
        "1\n00:00:00,000 --> 00:00:00,400\nEARLIER\n\n"
        "2\n00:00:01,000 --> 00:00:01,500\nLATER\n\n"
        "3\n00:00:01,500 --> 00:00:01,900\nEARLIER\n\n"
        "4\n00:00:02,500 --> 00:00:03,000\nLATER\n"
    )


def test_overlapping_caption_words_are_in_start_order(tmp_path: Path) -> None:
    words = [
        {"type": "word", "text": "third", "start": 0.2, "end": 0.4},
        {"type": "word", "text": "first", "start": 0.0, "end": 0.2},
        {"type": "word", "text": "second", "start": 0.1, "end": 0.3},
    ]

    text = _write_captions(tmp_path, words, [{"source": "clip", "start": 0, "end": 1}])

    assert text == "1\n00:00:00,000 --> 00:00:00,400\nFIRST SECOND THIRD\n"


def test_same_start_words_keep_their_original_order(tmp_path: Path) -> None:
    words = [
        {"type": "word", "text": "alpha", "start": 0.0, "end": 0.1},
        {"type": "word", "text": "beta", "start": 0.0, "end": 0.2},
    ]

    text = _write_captions(tmp_path, words, [{"source": "clip", "start": 0, "end": 1}])

    assert text == "1\n00:00:00,000 --> 00:00:00,200\nALPHA BETA\n"


def test_caption_chunking_preserves_the_supplied_transcript() -> None:
    words = [
        {"type": "word", "text": "later", "start": 2.0, "end": 2.2},
        {"type": "spacing", "text": " ", "start": 0.2, "end": 2.0},
        {"type": "word", "text": "earlier", "start": 0.0, "end": 0.2},
    ]
    original = deepcopy(words)

    chunks = _chunk_words(words)

    assert words == original
    assert [word["text"] for chunk in chunks for word in chunk] == ["earlier", "later"]
    assert chunks[0][0] is words[2]
    assert chunks[1][0] is words[0]
