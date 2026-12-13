from pathlib import Path
import hashlib
import subprocess
import sys

import pytest
from PIL import Image

from codex_video_use.timeline import _extract_frames
from codex_video_use.utils import run


@pytest.mark.parametrize("start,end,frame_count", [(0.0, 1.0, 3), (0.5, 1.0, 4), (0.0, 1.0, 1)])
def test_frame_sampling_excludes_video_end(tmp_path: Path, start: float, end: float, frame_count: int) -> None:
    source = tmp_path / "source.mp4"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-t", "1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)], quiet=True)
    output_dir = tmp_path / "frames"
    output_dir.mkdir()
    paths = _extract_frames(source, start, end, frame_count, output_dir)
    assert len(paths) == frame_count
    for path in paths:
        with Image.open(path) as image:
            assert image.width == 300
            assert image.height > 0


@pytest.mark.parametrize(
    "fps,start,end,frame_count",
    [
        (30, 0.0, 1.0, 30),
        (30, 0.9665, 0.9667, 1),
        (120, 0.9915, 0.9917, 1),
        (30, 0.0, 1.0, 3),
    ],
)
def test_timeline_cli_preserves_submillisecond_frame_seeks(
    tmp_path: Path, fps: int, start: float, end: float, frame_count: int
) -> None:
    source = tmp_path / "source.mp4"
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate={fps}",
        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ], quiet=True)
    source_digest = hashlib.sha256(source.read_bytes()).digest()
    output = tmp_path / "timeline.png"
    # Exercise the installed console entry point, including frame extraction,
    # waveform extraction and final contact-sheet generation.
    result = subprocess.run([
        str(Path(sys.executable).with_name("codex-video-use-timeline-view")),
        str(source), str(start), str(end), "--frames", str(frame_count), "-o", str(output),
    ], text=True, capture_output=True, timeout=60)

    assert result.returncode == 0, result.stderr[-4000:]
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.width >= 1600
        assert image.height == 520
    assert hashlib.sha256(source.read_bytes()).digest() == source_digest
