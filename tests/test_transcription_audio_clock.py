from __future__ import annotations

import array
import hashlib
import json
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

import codex_video_use.transcription as transcription
from codex_video_use.rendering import build_master_srt


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)


def _make_media(
    root: Path, *, tracks: list[tuple[float, int]], container_start: float = 0.0
) -> Path:
    source = root / "timed.mkv"
    command = [
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "color=c=black:s=160x120:r=10:d=2",
    ]
    for delay, frequency in tracks:
        command += [
            "-itsoffset", str(delay), "-f", "lavfi", "-i",
            f"sine=frequency={frequency}:sample_rate=16000:duration=1",
        ]
    command += ["-map", "0:v"]
    for index in range(1, len(tracks) + 1):
        command += ["-map", f"{index}:a"]
    command += [
        "-c:v", "libx264", "-c:a", "pcm_s16le",
        "-output_ts_offset", str(container_start), str(source),
    ]
    subprocess.run(command, check=True, stdin=subprocess.DEVNULL, capture_output=True)
    return source


def _read_samples(path: Path) -> tuple[int, array.array]:
    with wave.open(str(path), "rb") as stream:
        assert stream.getnchannels() == 1
        assert stream.getsampwidth() == 2
        rate = stream.getframerate()
        samples = array.array("h")
        samples.frombytes(stream.readframes(stream.getnframes()))
    return rate, samples


def _audible_start(rate: int, samples: array.array) -> float:
    return next(index for index, sample in enumerate(samples) if abs(sample) > 500) / rate


@pytest.mark.parametrize(
    ("tracks", "selected_track", "container_start", "expected_delay", "expected_frequency"),
    [
        ([(0.0, 440)], 0, 0.0, 0.0, 440),
        ([(1.0, 440)], 0, 0.0, 1.0, 440),
        ([(1.0, 440)], 0, 2.0, 1.0, 440),
        ([(0.0, 220), (1.0, 880)], 1, 0.0, 1.0, 880),
        ([(0.0, 220), (1.0, 880)], 0, 0.0, 0.0, 220),
    ],
    ids=["no-delay", "delayed", "nonzero-container", "second-track", "first-track"],
)
def test_extracted_audio_keeps_its_media_time(
    tmp_path: Path,
    tracks: list[tuple[float, int]],
    selected_track: int,
    container_start: float,
    expected_delay: float,
    expected_frequency: int,
) -> None:
    source = _make_media(tmp_path, tracks=tracks, container_start=container_start)
    source_digest = hashlib.sha256(source.read_bytes()).digest()
    output = tmp_path / "selected.wav"

    transcription.extract_audio_track(source, audio_track=selected_track, output_path=output)

    rate, samples = _read_samples(output)
    assert rate == 16000
    assert len(samples) / rate == pytest.approx(expected_delay + 1.0, abs=1 / rate)
    assert _audible_start(rate, samples) == pytest.approx(expected_delay, abs=0.001)
    assert all(sample == 0 for sample in samples[:int(expected_delay * rate)])
    # Check the selected track's actual tone, rather than only its command-line index.
    tone = samples[int((expected_delay + 0.1) * rate):int((expected_delay + 0.9) * rate)]
    rising_crossings = sum(before <= 0 < after for before, after in zip(tone, tone[1:]))
    assert rising_crossings / 0.8 == pytest.approx(expected_frequency, abs=2)
    assert hashlib.sha256(source.read_bytes()).digest() == source_digest


@pytest.mark.parametrize("container_start", [0.0, 2.0])
def test_delayed_transcription_stays_aligned_in_generated_captions(
    tmp_path: Path, monkeypatch, container_start: float
) -> None:
    source = _make_media(tmp_path, tracks=[(1.0, 440)], container_start=container_start)
    edit_dir = tmp_path / "edit"
    uploads = []

    def fake_request(upload: Path, **_kwargs: object) -> dict:
        rate, samples = _read_samples(upload)
        onset = round(_audible_start(rate, samples), 3)
        uploads.append(onset)
        return {"words": [{"text": "hello", "start": onset, "end": onset + 0.25, "type": "word"}]}

    monkeypatch.setattr(transcription, "request_transcript", fake_request)
    output = transcription.transcribe_one(source, edit_dir=edit_dir, api_key="fixture-key")

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert uploads == [1.0]
    assert payload["words"][0]["start"] == 1.0
    srt = build_master_srt(
        {
            "sources": {"timed": str(source)},
            "segments": [{"source": "timed", "start": 0.0, "end": 2.0}],
        },
        edit_dir,
        edit_dir / "master.srt",
    )
    assert "00:00:01,000 --> 00:00:01,250\nHELLO" in srt.read_text(encoding="utf-8")
