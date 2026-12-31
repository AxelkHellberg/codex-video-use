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
    assert result.returncode == 0, result.stderr.decode(errors="replace")[-4000:]
    return result


def _packet_times(path: Path) -> list[float]:
    payload = json.loads(_run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_packets", "-show_entries", "packet=pts_time", "-of", "json", str(path),
    ]).stdout)
    return [float(packet["pts_time"]) for packet in payload["packets"]]


def _srt_seconds(value: str) -> float:
    hours, minutes, seconds = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


@pytest.mark.parametrize(
    ("fps", "durations", "preview", "normalize"),
    [
        pytest.param("24", [0.01] * 5, True, False, id="subframe-cuts"),
        pytest.param("24", [0.01] * 5, True, True, id="normalized-noise-subframe-cuts"),
        pytest.param("24", [0.10, 0.15, 0.20], False, False, id="mixed-final-cuts"),
        pytest.param("24", [0.125, 0.25, 0.125], True, False, id="frame-aligned-control"),
        pytest.param("30000/1001", [0.05, 0.10, 0.15], True, False, id="rational-fps"),
    ],
)
@pytest.mark.parametrize("spoken_take", ["first", "last"])
def test_render_cli_aligns_generated_captions_with_concatenated_segments(
    tmp_path: Path, fps: str, durations: list[float], preview: bool, normalize: bool,
    spoken_take: str,
) -> None:
    source = tmp_path / "source.mp4"
    # Purely silent loudness normalization has its own separate fix. Exercise
    # this caption path with seeded nonmusical noise when normalization is on.
    audio = (
        "anoisesrc=color=white:sample_rate=48000:amplitude=0.1:seed=1234"
        if normalize else "anullsrc=r=48000:cl=stereo"
    )
    _run([
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
        f"color=c=red:s=160x90:r={fps}", "-f", "lavfi", "-i",
        audio, "-t", "1", "-c:v", "libx264",
        "-threads:v", "1", "-c:a", "aac", str(source),
    ])
    digest = hashlib.sha256(source.read_bytes()).digest()
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    # Surrounding takes must remain captionless, even when requested cut lengths
    # differ from whole rendered frames or SRT rounds a fractional-ms boundary.
    spoken_index = 0 if spoken_take == "first" else len(durations) - 1
    (transcripts / "speech.json").write_text(json.dumps({"words": [
        {"type": "word", "text": "SPEECH", "start": 0, "end": durations[spoken_index]},
    ]}), encoding="utf-8")
    names = ["speech" if index == spoken_index else f"take{index}" for index in range(len(durations))]
    edl = tmp_path / "edl.json"
    edl.write_text(json.dumps({
        "sources": {name: str(source) for name in names},
        "segments": [
            {"source": name, "start": 0, "end": duration}
            for name, duration in zip(names, durations)
        ],
    }), encoding="utf-8")
    output = tmp_path / "out.mp4"
    command = [
        str(Path(sys.executable).with_name("codex-video-use-render")),
        str(edl), "-o", str(output), "--build-subtitles",
    ]
    if preview:
        command.append("--preview")
    if not normalize:
        command.append("--no-normalize")
    _run(command)

    clips = sorted((tmp_path / ("clips-preview" if preview else "clips")).glob("*.mp4"))
    frame_counts = [len(_packet_times(clip)) for clip in clips]
    base = tmp_path / ("base-preview.mp4" if preview else "base.mp4")
    base_times = _packet_times(base)
    spoken_first_frame = sum(frame_counts[:spoken_index])
    spoken_end_frame = spoken_first_frame + frame_counts[spoken_index]
    expected_start = min(base_times[spoken_first_frame:spoken_end_frame])
    srt = (tmp_path / "master.srt").read_text(encoding="utf-8")
    timing = next(line for line in srt.splitlines() if " --> " in line)
    start, end = map(_srt_seconds, timing.split(" --> "))
    assert abs(start - expected_start) < 0.0011
    assert end > expected_start

    # Inspect actual burned pixels through the installed CLI, not only the SRT.
    # White glyphs are absent from the solid red source. Decode one small strip
    # per encoded picture without FFmpeg duplicating frames for container gaps.
    raw = _run([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(output),
        "-vf", "scale=160:90", "-fps_mode", "passthrough",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 90, 160, 3)
    has_caption = [(frame.min(axis=2) > 150).any() for frame in frames]
    assert len(frames) == sum(frame_counts)
    assert not any(has_caption[:spoken_first_frame]), has_caption
    assert has_caption[spoken_first_frame], has_caption
    assert not any(has_caption[spoken_end_frame:]), has_caption
    assert hashlib.sha256(source.read_bytes()).digest() == digest
    _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(output), "-f", "null", "-"])


@pytest.mark.parametrize("payload", [
    {"streams": [], "packets": [{"pts": 0}], "format": {"start_time": "0"}},
    {"streams": [{"time_base": "1/24"}], "packets": [{}], "format": {"start_time": "0"}},
    {"streams": [{"time_base": "0/1"}], "packets": [{"pts": 0}], "format": {"start_time": "0"}},
    {"streams": [{"time_base": "1/24"}], "packets": [{"pts": 0}], "format": {}},
])
def test_unknown_rendered_clock_stops_instead_of_guessing(payload: dict, monkeypatch) -> None:
    import codex_video_use.rendering as rendering

    monkeypatch.setattr(rendering, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess(
        [], 0, stdout=json.dumps(payload), stderr="",
    ))
    with pytest.raises(RuntimeError, match="cannot determine rendered video clock"):
        rendering._video_packet_clock(Path("missing-clock.mp4"))


def test_changed_concat_packet_count_stops_instead_of_guessing(monkeypatch) -> None:
    from fractions import Fraction
    import codex_video_use.rendering as rendering

    def clock(path: Path):
        times = [Fraction(0)] if path.name == "segment.mp4" else [Fraction(0), Fraction(1, 24)]
        return times, Fraction(0)

    monkeypatch.setattr(rendering, "_video_packet_clock", clock)
    with pytest.raises(RuntimeError, match="packet count differs"):
        rendering._rendered_segment_offsets([Path("segment.mp4")], Path("base.mp4"))


def test_segment_clock_preserves_video_delay_and_reordered_picture_timestamps(monkeypatch) -> None:
    import codex_video_use.rendering as rendering

    def probe(command, **_kwargs):
        base = Path(command[-1]).name == "base.mp4"
        payload = {
            "streams": [{"time_base": "1/1000"}],
            "format": {"start_time": "0.5" if base else "0"},
            "packets": [{"pts": pts} for pts in (
                [604, 521, 562, 729, 646, 688] if base else [83, 0, 41]
            )],
        }
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(rendering, "run", probe)
    assert rendering._rendered_segment_offsets(
        [Path("first.mp4"), Path("second.mp4")], Path("base.mp4"),
    ) == [0.021, 0.146]
