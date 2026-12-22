from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from codex_video_use.packing import group_words, pack_edit_dir


def word(text: str, start: float, end: float, speaker: str | None = None) -> dict[str, Any]:
    item = {"type": "word", "text": text, "start": start, "end": end}
    if speaker is not None:
        item["speaker_id"] = speaker
    return item


def test_phrases_follow_timestamps_instead_of_storage_order() -> None:
    phrases = group_words([word("later", 2.0, 2.3), word("earlier", 0.0, 0.3)])

    assert phrases == [
        {"start": 0.0, "end": 0.3, "speaker": None, "text": "earlier"},
        {"start": 2.0, "end": 2.3, "speaker": None, "text": "later"},
    ]


def test_overlapping_words_keep_chronological_text_and_full_coverage() -> None:
    phrases = group_words([
        word("third", 0.2, 0.4), word("first", 0.0, 1.0), word("second", 0.1, 0.3),
    ])

    assert phrases == [
        {"start": 0.0, "end": 1.0, "speaker": None, "text": "first second third"},
    ]


def test_equal_start_words_keep_original_relative_order() -> None:
    phrases = group_words([word("alpha", 0.0, 0.2), word("beta", 0.0, 0.3)])

    assert phrases == [
        {"start": 0.0, "end": 0.3, "speaker": None, "text": "alpha beta"},
    ]


def test_speaker_boundaries_follow_chronological_words() -> None:
    phrases = group_words([
        word("later", 0.4, 0.6, "speaker_1"),
        word("earlier", 0.0, 0.2, "speaker_0"),
        word("middle", 0.2, 0.4, "speaker_0"),
    ])

    assert phrases == [
        {"start": 0.0, "end": 0.4, "speaker": "0", "text": "earlier middle"},
        {"start": 0.4, "end": 0.6, "speaker": "1", "text": "later"},
    ]


def test_explicit_spacing_is_applied_in_chronological_order() -> None:
    phrases = group_words([
        word("after", 1.1, 1.3),
        {"type": "spacing", "text": " ", "start": 0.2, "end": 1.1},
        word("before", 0.0, 0.2),
    ])

    assert [phrase["text"] for phrase in phrases] == ["before", "after"]
    assert [(phrase["start"], phrase["end"]) for phrase in phrases] == [
        (0.0, 0.2), (1.1, 1.3),
    ]


def test_grouping_does_not_mutate_the_transcript_or_word_objects() -> None:
    words = [word("later", 2.0, 2.3), word("earlier", 0.0, 0.3)]
    original = deepcopy(words)
    identities = [id(item) for item in words]

    group_words(words)

    assert words == original
    assert [id(item) for item in words] == identities


def test_packed_markdown_keeps_phrases_and_duration_in_time_order(tmp_path: Path) -> None:
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    (transcripts / "clip.json").write_text(json.dumps({"words": [
        word("later", 2.0, 2.3), word("earlier", 0.0, 0.3),
    ]}), encoding="utf-8")

    text = pack_edit_dir(tmp_path).read_text(encoding="utf-8")

    assert "duration: 2.3s, 2 phrases" in text
    assert text.index("[000.00-000.30] earlier") < text.index("[002.00-002.30] later")
