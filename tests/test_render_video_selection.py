from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)


def _run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(command, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return result


def _source(path: Path, *, first_portrait: bool, second_video: bool, audio: str) -> None:
    first = "color=red:size=64x96:rate=12" if first_portrait else "color=blue:size=160x90:rate=15"
    second = "color=blue:size=160x90:rate=24" if first_portrait else "color=red:size=64x96:rate=24"
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", first]
    if second_video:
        command += ["-f", "lavfi", "-i", second]
    if audio != "none":
        command += [
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000,aformat=channel_layouts=stereo",
        ]
    command += ["-map", "0:v:0"]
    if second_video:
        command += ["-map", "1:v:0", "-disposition:v:0", "0", "-disposition:v:1", "default"]
    if audio != "none":
        audio_input = 2 if second_video else 1
        command += [
            "-map", f"{audio_input}:a:0", "-map", f"{audio_input + 1}:a:0",
            "-disposition:a:0", "default" if audio == "mono-default" else "0",
            "-disposition:a:1", "default" if audio == "stereo-default" else "0",
            "-c:a", "pcm_s16le",
        ]
    command += ["-t", "0.75", "-c:v", "libx264", "-threads:v", "1", "-crf", "0", "-pix_fmt", "yuv420p", str(path)]
    _run(command)


@pytest.mark.parametrize(
    ("first_portrait", "second_video", "audio", "normalize", "fps", "grade"),
    [
        pytest.param(True, True, "stereo-default", False, None, "neutral", id="portrait-first-stereo-default"),
        pytest.param(False, True, "mono-default", True, None, "eq=brightness=0.01,unsharp=3:3:0.2", id="landscape-first-normalized-mono-default"),
        pytest.param(True, True, "no-default", False, "20", "neutral", id="portrait-first-fps-override"),
        pytest.param(False, True, "none", False, None, "neutral", id="landscape-first-video-only"),
        pytest.param(True, False, "none", False, None, "neutral", id="single-video-only"),
        pytest.param(False, False, "stereo-default", False, None, "split[a][b];[a][b]blend=all_mode=average", id="single-video-branching-grade"),
    ],
)
def test_render_cli_uses_first_video_and_first_audio(
    tmp_path: Path,
    first_portrait: bool,
    second_video: bool,
    audio: str,
    normalize: bool,
    fps: str | None,
    grade: str,
) -> None:
    source = tmp_path / "source.mkv"
    _source(source, first_portrait=first_portrait, second_video=second_video, audio=audio)
    source_digest = hashlib.sha256(source.read_bytes()).digest()
    edl = tmp_path / "edl.json"
    edl.write_text(
        json.dumps({
            "sources": {"take": str(source)},
            "segments": [{"source": "take", "start": 0.1, "end": 0.6}],
            "grade": grade,
        }),
        encoding="utf-8",
    )
    output = tmp_path / "preview.mp4"
    cli = Path(sys.executable).parent / "codex-video-use-render"
    command = [str(cli), str(edl), "-o", str(output), "--preview", "--no-subtitles"]
    if not normalize:
        command += ["--no-normalize"]
    if fps is not None:
        command += ["--fps", fps]
    _run(command)

    info = json.loads(_run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)]).stdout)
    video_streams = [stream for stream in info["streams"] if stream["codec_type"] == "video"]
    assert len(video_streams) == 1
    video = video_streams[0]
    assert (video["width"], video["height"]) == ((720, 1280) if first_portrait else (1280, 720))
    assert video["avg_frame_rate"] == f"{fps or (12 if first_portrait else 15)}/1"
    frame = _run([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", "0.2", "-i", str(output),
        "-frames:v", "1", "-vf", "crop=2:2:(iw-2)/2:(ih-2)/2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]).stdout
    pixels = np.frombuffer(frame, dtype=np.uint8).reshape(-1, 3).mean(axis=0)
    expected_channel, other_channel = (0, 2) if first_portrait else (2, 0)

    assert pixels[expected_channel] > 200 and pixels[other_channel] < 30, pixels

    audio_streams = [stream for stream in info["streams"] if stream["codec_type"] == "audio"]
    assert len(audio_streams) == 1
    assert audio_streams[0]["channels"] == 2
    assert audio_streams[0]["sample_rate"] == "48000"
    pcm = _run([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", "0.1", "-i", str(output),
        "-t", "0.25", "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "-",
    ]).stdout
    samples = np.frombuffer(pcm, dtype=np.float32)
    assert samples.size > 0
    if audio == "none":
        assert float(np.sqrt(np.mean(samples ** 2))) < 0.001
    else:
        frequencies = np.fft.rfftfreq(samples.size, 1 / 48000)
        dominant = frequencies[np.abs(np.fft.rfft(samples)).argmax()]
        assert abs(dominant - 440) < 10
    _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(output), "-f", "null", "-"])
    assert hashlib.sha256(source.read_bytes()).digest() == source_digest
