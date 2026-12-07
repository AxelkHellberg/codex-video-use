from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from codex_video_use.rendering import composite_output

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")


@pytest.fixture
def media(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "base.mp4"
    overlay = tmp_path / "overlay.mp4"
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=black:s=64x48:r=10",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "3", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-c:a", "aac", str(base),
        ],
        check=True, timeout=60,
    )
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=white:s=16x16:r=10",
            "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(overlay),
        ],
        check=True, timeout=60,
    )
    return base, overlay


def frames(path: Path) -> np.ndarray:
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True, timeout=60,
    )
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, 48, 64, 3)


@pytest.mark.parametrize("start,duration", [(0.0, 1.0), (1.0, 1.0), (0.55, 0.8), (0.0, 1.0004), (0.0004, 1.0)])
def test_overlay_end_is_exclusive(media, tmp_path, start, duration):
    base, overlay = media
    output = tmp_path / "result.mp4"
    composite_output(
        base, overlays=[{"file": str(overlay), "start": start, "duration": duration}],
        subtitles_path=None, output_path=output, edit_dir=tmp_path,
    )

    rendered = frames(output)
    assert len(rendered) == 30
    visible = np.flatnonzero(rendered[:, 8, 8, 0] > 180).tolist()
    assert visible == [index for index in range(30) if start <= index / 10 < start + duration]


def test_adjacent_overlays_do_not_share_the_boundary_frame(media, tmp_path):
    base, overlay = media
    output = tmp_path / "result.mp4"
    composite_output(
        base,
        overlays=[
            {"file": str(overlay), "start": 0.0, "duration": 1.0, "x": 0},
            {"file": str(overlay), "start": 1.0, "duration": 1.0, "x": 32},
        ],
        subtitles_path=None, output_path=output, edit_dir=tmp_path,
    )

    rendered = frames(output)
    assert len(rendered) == 30
    assert np.flatnonzero(rendered[:, 8, 8, 0] > 180).tolist() == list(range(10))
    assert np.flatnonzero(rendered[:, 8, 40, 0] > 180).tolist() == list(range(10, 20))
