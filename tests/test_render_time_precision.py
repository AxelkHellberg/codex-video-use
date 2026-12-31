from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from fractions import Fraction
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


def _frame_levels(path: Path) -> np.ndarray:
    # Decode each encoded frame exactly once; the default output frame sync can
    # duplicate pictures to fill an AAC/container start offset.
    raw = _run([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
        "-vf", "crop=2:2:(iw-2)/2:(ih-2)/2", "-fps_mode", "passthrough",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, 4).mean(axis=1)


@pytest.mark.parametrize(
    ("fps", "first", "end_frame", "extra_end", "preview", "normalize", "expected"),
    [
        pytest.param("120", 2, 6, 0, True, False, [2, 3, 4, 5], id="120fps-seek"),
        pytest.param("24", 1, 5, 0, False, False, [1, 2, 3, 4], id="24fps-final-seek"),
        pytest.param("30000/1001", 2, 6, 0, True, False, [2, 3, 4, 5], id="rational-fps-seek"),
        pytest.param("120", 0, 4, 0.0001, True, False, [0, 1, 2, 3, 4], id="duration-past-frame"),
        pytest.param("120", 0, 4, 0.0001, True, True, [0, 1, 2, 3, 4], id="normalized-preview-duration"),
        pytest.param("100", 2, 6, 0, True, False, [2, 3, 4, 5], id="millisecond-aligned-control"),
    ],
)
def test_render_cli_preserves_requested_frame_boundaries(
    tmp_path: Path,
    fps: str,
    first: int,
    end_frame: int,
    extra_end: float,
    preview: bool,
    normalize: bool,
    expected: list[int],
) -> None:
    rate = float(Fraction(fps))
    source = tmp_path / "source.mp4"
    _run([
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-f", "lavfi", "-i",
        f"nullsrc=s=32x32:r={fps}:d={12 / rate:.9f},geq=lum=16+N*15:cb=128:cr=128",
        "-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate=48000:duration={12 / rate:.9f}",
        "-c:v", "libx264", "-threads:v", "1", "-crf", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(source),
    ])
    source_digest = hashlib.sha256(source.read_bytes()).digest()
    source_levels = _frame_levels(source)
    edl = tmp_path / "edl.json"
    edl.write_text(json.dumps({
        "sources": {"take": str(source)},
        "segments": [{"source": "take", "start": first / rate, "end": end_frame / rate + extra_end}],
    }), encoding="utf-8")
    output = tmp_path / "out.mp4"
    command = [
        str(Path(sys.executable).with_name("codex-video-use-render")),
        str(edl), "-o", str(output), "--no-subtitles",
    ]
    if preview:
        command.append("--preview")
    if not normalize:
        command.append("--no-normalize")
    _run(command)

    levels = _frame_levels(output)
    assert len(levels) == len(expected), levels
    np.testing.assert_allclose(levels, source_levels[expected], atol=2)
    _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(output), "-f", "null", "-"])
    assert hashlib.sha256(source.read_bytes()).digest() == source_digest
