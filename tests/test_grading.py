from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from codex_video_use.grading import apply_grade


def _run(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def _audio_packets(path: Path, track: int) -> list[str]:
    payload = json.loads(
        _run(
            [
                "ffprobe", "-v", "error", "-select_streams", f"a:{track}",
                "-show_packets", "-show_data_hash", "sha256",
                "-show_entries", "packet=data_hash", "-of", "json", str(path),
            ]
        )
    )
    return [packet["data_hash"] for packet in payload["packets"]]


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)
@pytest.mark.parametrize("audio_tracks", [0, 1, 2])
def test_grade_preserves_every_audio_track(tmp_path: Path, audio_tracks: int) -> None:
    source = tmp_path / "source.mp4"
    output = tmp_path / "graded.mp4"
    command = [
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x48:d=0.3",
    ]
    for track in range(audio_tracks):
        command += [
            "-f", "lavfi", "-i", f"sine=frequency={440 * (track + 1)}:duration=0.3",
        ]
    command += ["-map", "0:v:0"]
    for track in range(audio_tracks):
        command += ["-map", f"{track + 1}:a:0"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    for track, language in enumerate(["eng", "spa"][:audio_tracks]):
        command += [f"-metadata:s:a:{track}", f"language={language}"]
    command += [str(source)]
    _run(command)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    assert apply_grade(source, output, filter_string="neutral") == output

    payload = json.loads(
        _run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type,codec_name,width,height:stream_tags=language",
                "-of", "json", str(output),
            ]
        )
    )
    video = [stream for stream in payload["streams"] if stream["codec_type"] == "video"]
    audio = [stream for stream in payload["streams"] if stream["codec_type"] == "audio"]
    assert len(video) == 1
    assert (video[0]["codec_name"], video[0]["width"], video[0]["height"]) == ("h264", 64, 48)
    assert len(audio) == audio_tracks
    for track, stream in enumerate(audio):
        assert stream["codec_name"] == "aac"
        assert stream["tags"]["language"] == ["eng", "spa"][track]
        source_packets = _audio_packets(source, track)
        assert source_packets
        assert _audio_packets(output, track) == source_packets
    _run(["ffmpeg", "-v", "error", "-i", str(output), "-map", "0", "-f", "null", "-"])
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
