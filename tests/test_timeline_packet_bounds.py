import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is required")
@pytest.mark.parametrize("video_offset,global_offset", [(0, 0), (2, 0), (0, 5), (2, 5)])
@pytest.mark.parametrize("frame_rate", [10, 24])
def test_timeline_cli_uses_video_packets_when_stream_duration_is_missing(
    tmp_path, video_offset, global_offset, frame_rate
):
    real_ffmpeg = shutil.which("ffmpeg")
    source = tmp_path / "short-video.mkv"
    subprocess.run(
        [real_ffmpeg, "-v", "error", "-copyts", "-itsoffset", str(video_offset),
         "-f", "lavfi", "-i", f"color=c=red:s=64x48:r={frame_rate}:d=1",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-c:a", "aac",
         "-output_ts_offset", str(global_offset), str(source)],
        check=True, capture_output=True, timeout=30,
    )
    metadata = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=duration,start_time:format=duration,start_time", "-of", "json", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout)
    assert "duration" not in metadata["streams"][0]
    container_start = float(metadata["format"]["start_time"])
    first = float(metadata["streams"][0]["start_time"]) - container_start

    # Observe actual extraction commands while exercising the installed entry point.
    command_log = tmp_path / "ffmpeg-calls"
    shims = tmp_path / "bin"
    shims.mkdir()
    shim = shims / "ffmpeg"
    shim.write_text(
        f"#!{sys.executable}\nimport os,sys\n"
        f"with open({str(command_log)!r}, 'a') as log: log.write('extract\\n')\n"
        f"os.execv({real_ffmpeg!r}, [{real_ffmpeg!r}, *sys.argv[1:]])\n"
    )
    shim.chmod(0o755)
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PATH=f"{shims}{os.pathsep}{os.environ['PATH']}", PYTHONPATH=str(root / "src"))
    cli = Path(sys.executable).parent / "codex-video-use-timeline-view"
    output = tmp_path / "timeline.png"
    output.write_bytes(b"existing decision image")

    rejected = subprocess.run(
        [str(cli), str(source), str(first + 1.3), str(first + 1.5),
         "--frames", "1", "-o", str(output)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert rejected.returncode != 0
    assert "outside video duration interval" in rejected.stderr
    assert output.read_bytes() == b"existing decision image"
    assert not command_log.exists()

    accepted = subprocess.run(
        [str(cli), str(source), str(first + 0.1), str(first + 1.0),
         "--frames", "1", "-o", str(output)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert accepted.returncode == 0, accepted.stderr
    assert output.read_bytes().startswith(b"\x89PNG")
    assert command_log.read_text().count("extract") == 2
