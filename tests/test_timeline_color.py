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
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize("transfer", ["smpte2084", "arib-std-b67", "bt709"], ids=["pq", "hlg", "sdr"])
def test_timeline_thumbnail_matches_rendered_color(tmp_path: Path, transfer: str) -> None:
    source = tmp_path / "source.mp4"
    color = "red" if transfer == "arib-std-b67" else "gray"
    primaries = "bt709" if transfer == "bt709" else "bt2020"
    matrix = "bt709" if transfer == "bt709" else "bt2020nc"
    _run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s=96x64:r=25:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-vf", f"setparams=color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p10le", "-x264-params",
        f"colorprim={primaries}:transfer={transfer}:colormatrix={matrix}",
        "-c:a", "aac", str(source),
    ])
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    metadata = json.loads(_run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=color_transfer", "-of", "json", str(source),
    ]))
    assert metadata["streams"][0]["color_transfer"] == transfer

    timeline = tmp_path / "timeline.png"
    _run([
        "codex-video-use-timeline-view", str(source), "0", "0.4",
        "--frames", "1", "-o", str(timeline),
    ])

    edl = tmp_path / "edl.json"
    edl.write_text(json.dumps({
        "sources": {"clip": str(source)},
        "segments": [{"source": "clip", "start": 0, "end": 0.4}],
    }), encoding="utf-8")
    preview = tmp_path / "preview.mp4"
    _run([
        "codex-video-use-render", str(edl), "-o", str(preview),
        "--preview", "--no-subtitles", "--no-normalize",
    ])
    rendered_frame = tmp_path / "rendered.png"
    _run([
        "ffmpeg", "-v", "error", "-ss", "0.2", "-i", str(preview),
        "-frames:v", "1", str(rendered_frame),
    ])
    with Image.open(timeline) as decision, Image.open(rendered_frame) as rendered:
        thumbnail_pixel = decision.getpixel((100, 100))
        rendered_pixel = rendered.getpixel((rendered.width // 2, rendered.height // 2))
    # Allow JPEG thumbnail and H.264 preview rounding while checking the visible
    # color patch. Untonemapped PQ and HLG differ from the preview by much more.
    assert thumbnail_pixel == pytest.approx(rendered_pixel, abs=4)
    if transfer == "bt709":
        assert thumbnail_pixel == pytest.approx((128, 128, 128), abs=2)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
