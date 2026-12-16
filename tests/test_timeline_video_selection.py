from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)


def _run(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=60).stdout


def _color_parameters(transfer: str) -> str:
    if transfer == "bt709":
        return "colorprim=bt709:transfer=bt709:colormatrix=bt709"
    return f"colorprim=bt2020:transfer={transfer}:colormatrix=bt2020nc"


@pytest.mark.parametrize(
    "first_transfer,second_transfer,first_color,second_color,default_second,frame_count",
    [
        ("smpte2084", "bt709", "gray", "red", True, 1),
        ("arib-std-b67", "bt709", "red", "blue", True, 3),
        ("bt709", "smpte2084", "gray", "red", True, 3),
        ("bt709", "arib-std-b67", "gray", "blue", True, 1),
        ("bt709", "bt709", "gray", "red", True, 1),
        ("smpte2084", "bt709", "gray", "red", False, 1),
    ],
    ids=["pq-first", "hlg-first", "pq-second", "hlg-second", "sdr-only", "first-default-control"],
)
def test_timeline_uses_first_video_and_its_color_metadata(
    tmp_path: Path,
    first_transfer: str,
    second_transfer: str,
    first_color: str,
    second_color: str,
    default_second: bool,
    frame_count: int,
) -> None:
    source = tmp_path / "multiple-videos.mp4"
    _run([
        "ffmpeg", "-v", "error",
        "-f", "lavfi", "-i", f"color={first_color}:s=96x64:r=25:d=1",
        "-f", "lavfi", "-i", f"color={second_color}:s=192x128:r=25:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-map", "0:v:0", "-map", "1:v:0", "-map", "2:a:0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p10le",
        "-x264-params:v:0", _color_parameters(first_transfer),
        "-x264-params:v:1", _color_parameters(second_transfer),
        "-disposition:v:0", "0" if default_second else "default",
        "-disposition:v:1", "default" if default_second else "0",
        "-c:a", "aac", str(source),
    ])
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    streams = json.loads(_run([
        "ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
        "stream=width,height,color_transfer:stream_disposition=default", "-of", "json", str(source),
    ]))["streams"]
    assert [(stream["width"], stream["height"]) for stream in streams] == [(96, 64), (192, 128)]
    assert [stream["color_transfer"] for stream in streams] == [first_transfer, second_transfer]
    assert [stream["disposition"]["default"] for stream in streams] == (
        [0, 1] if default_second else [1, 0]
    )

    # A source containing only the explicitly selected first stream supplies a
    # decoded-color reference without relying on FFmpeg's automatic selection.
    reference = tmp_path / "first-video-only.mp4"
    _run([
        "ffmpeg", "-v", "error", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", str(reference),
    ])
    outputs = []
    for media in (source, reference):
        output = tmp_path / f"{media.stem}.png"
        _run([
            "codex-video-use-timeline-view", str(media), "0", "0.4",
            "--frames", str(frame_count), "-o", str(output),
        ])
        outputs.append(output)

    with Image.open(outputs[0]) as actual, Image.open(outputs[1]) as expected:
        assert actual.size == expected.size
        for index in range(frame_count):
            point = (100 + index * 274, 100)
            assert actual.getpixel(point) == pytest.approx(expected.getpixel(point), abs=3)
        reference_color = expected.getpixel((100, 100))
        if first_transfer == "bt709":
            assert reference_color == pytest.approx((128, 128, 128), abs=3)
        elif first_transfer == "smpte2084":
            assert reference_color == pytest.approx((153, 153, 153), abs=4)
        else:
            # HLG peak brightness varies between FFmpeg versions. The decoded
            # first-stream reference above checks matching HDR treatment; this
            # guard only distinguishes its red picture from the second blue one.
            assert reference_color[0] > 100
            assert reference_color[1:] == pytest.approx((0, 0), abs=5)
    _run(["ffmpeg", "-v", "error", "-i", str(source), "-map", "0", "-f", "null", "-"])
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
