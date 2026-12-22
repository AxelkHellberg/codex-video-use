from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

from .utils import load_json


def _finite_nonnegative_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _load_packing_transcript(path: Path) -> dict[str, Any]:
    def invalid(field: str, requirement: str) -> None:
        raise SystemExit(f"invalid transcript {path}: {field} {requirement}")

    def require_utf8(field: str, text: str) -> None:
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            invalid(field, "must be representable in UTF-8")

    require_utf8("filename", path.stem)
    try:
        payload = load_json(path)
    except (OSError, ValueError):
        raise SystemExit(f"invalid transcript {path}: could not read UTF-8 JSON") from None
    if not isinstance(payload, dict):
        invalid("root", "must be a JSON object")
    if not isinstance(payload.get("words"), list):
        invalid("words", "must be a list")
    for index, word in enumerate(payload["words"]):
        field = f"words[{index}]"
        if not isinstance(word, dict):
            invalid(field, "must be an object")
        # Spacing text is unused, so manual spacing entries may omit it.
        if word.get("type") != "spacing" or "text" in word:
            if not isinstance(word.get("text"), str):
                invalid(f"{field}.text", "must be a string")
            require_utf8(f"{field}.text", word["text"])
        if word.get("speaker_id") is not None:
            require_utf8(f"{field}.speaker_id", str(word["speaker_id"]))
        for timestamp in ("start", "end"):
            if not _finite_nonnegative_number(word.get(timestamp)):
                invalid(f"{field}.{timestamp}", "must be a finite nonnegative JSON number")
        if word["end"] < word["start"]:
            invalid(f"{field}.end", "must be at or after start")
    if "duration_seconds" in payload and not _finite_nonnegative_number(payload["duration_seconds"]):
        invalid("duration_seconds", "must be a finite nonnegative JSON number")
    return payload


def _speaker_label(word: dict[str, Any]) -> str | None:
    speaker = word.get("speaker_id")
    if speaker is None:
        return None
    text = str(speaker)
    return text.removeprefix("speaker_")


def _flush_phrase(bucket: list[dict[str, Any]], speaker: str | None) -> dict[str, Any] | None:
    if not bucket:
        return None
    start = float(bucket[0]["start"])
    end = max(float(word["end"]) for word in bucket)
    parts: list[str] = []
    for word in bucket:
        raw = str(word.get("text", "")).strip()
        if not raw:
            continue
        if word.get("type") == "audio_event" and not raw.startswith("("):
            raw = f"({raw})"
        parts.append(raw)
    if not parts:
        return None
    text = " ".join(parts).replace(" ,", ",").replace(" .", ".")
    return {"start": start, "end": end, "speaker": speaker, "text": text}


def group_words(words: list[dict[str, Any]], *, silence_threshold: float = 0.5) -> list[dict[str, Any]]:
    """Group words in stable timestamp order without changing the input transcript."""
    phrases: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_speaker: str | None = None
    covered_end: float | None = None

    for word in sorted(words, key=lambda word: float(word.get("start", 0.0))):
        kind = word.get("type", "word")
        if kind == "spacing":
            gap = float(word.get("end", 0.0)) - float(word.get("start", 0.0))
            if gap >= silence_threshold:
                flushed = _flush_phrase(current, current_speaker)
                if flushed:
                    phrases.append(flushed)
                current = []
                current_speaker = None
            continue

        speaker = _speaker_label(word)
        start = float(word.get("start", 0.0))
        if current and covered_end is not None and start - covered_end >= silence_threshold:
            flushed = _flush_phrase(current, current_speaker)
            if flushed:
                phrases.append(flushed)
            current = []
            current_speaker = None
        if current and speaker is not None and current_speaker is not None and speaker != current_speaker:
            flushed = _flush_phrase(current, current_speaker)
            if flushed:
                phrases.append(flushed)
            current = []
        if not current:
            current_speaker = speaker
            covered_end = None
        current.append(word)
        end = float(word.get("end", start))
        covered_end = end if covered_end is None else max(covered_end, end)

    flushed = _flush_phrase(current, current_speaker)
    if flushed:
        phrases.append(flushed)
    return phrases


def format_clock(seconds: float) -> str:
    return f"{seconds:06.2f}"


def render_packed_markdown(items: list[tuple[str, float, list[dict[str, Any]]]], *, silence_threshold: float) -> str:
    lines = [
        "# Packed transcripts",
        "",
        f"Grouped on silence gaps >= {silence_threshold:.2f}s and speaker switches.",
        "",
    ]
    for name, duration, phrases in items:
        lines.append(f"## {name}  (duration: {duration:.1f}s, {len(phrases)} phrases)")
        if not phrases:
            lines.append("  _no transcripted speech_")
            lines.append("")
            continue
        for phrase in phrases:
            speaker = f" S{phrase['speaker']}" if phrase.get("speaker") is not None else ""
            lines.append(f"  [{format_clock(phrase['start'])}-{format_clock(phrase['end'])}]{speaker} {phrase['text']}")
        lines.append("")
    return "\n".join(lines)


def pack_edit_dir(edit_dir: Path, *, silence_threshold: float = 0.5, output: Path | None = None) -> Path:
    transcripts_dir = edit_dir.resolve() / "transcripts"
    transcript_files = sorted(transcripts_dir.glob("*.json"))
    if not transcript_files:
        raise SystemExit(f"no transcripts found in {transcripts_dir}")
    items = []
    for path in transcript_files:
        payload = _load_packing_transcript(path)
        phrases = group_words(payload["words"], silence_threshold=silence_threshold)
        duration = float(payload.get("duration_seconds") or max((phrase["end"] for phrase in phrases), default=0.0))
        items.append((path.stem, duration, phrases))
    destination = output or (edit_dir / "takes_packed.md")
    report = render_packed_markdown(items, silence_threshold=silence_threshold) + "\n"
    try:
        report.encode("utf-8")
    except UnicodeEncodeError:
        raise SystemExit("packed report must be representable in UTF-8") from None
    destination.write_text(report, encoding="utf-8")
    print(f"packed transcripts -> {destination}")
    return destination


def build_pack_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pack transcript JSON files into a compact markdown view.")
    parser.add_argument("--edit-dir", type=Path, required=True)
    parser.add_argument("--silence-threshold", type=float, default=0.5)
    parser.add_argument("-o", "--output", type=Path, default=None)
    return parser

