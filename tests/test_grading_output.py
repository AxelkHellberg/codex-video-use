from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)
@pytest.mark.parametrize("relative_output", [False, True], ids=["absolute", "relative"])
def test_grade_cli_creates_nested_output_directories(
    tmp_path: Path, relative_output: bool,
) -> None:
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=black:s=64x48:r=12", "-t", "0.25", "-c:v", "libx264",
            str(source),
        ],
        check=True, capture_output=True, timeout=60,
    )
    original = source.read_bytes()
    output = tmp_path / "edit" / "grade exports" / "graded.mp4"
    assert not output.parent.exists()
    requested_output = output.relative_to(tmp_path) if relative_output else output

    result = subprocess.run(
        [
            str(Path(sys.executable).parent / "codex-video-use-grade"),
            str(source), "-o", str(requested_output), "--filter", "scale=32:24",
        ],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )

    assert result.returncode == 0, result.stderr
    info = json.loads(subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_streams", "-of", "json", str(output),
        ],
        check=True, capture_output=True, text=True, timeout=60,
    ).stdout)
    assert (info["streams"][0]["width"], info["streams"][0]["height"]) == (32, 24)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"],
        check=True, capture_output=True, timeout=60,
    )
    assert source.read_bytes() == original
