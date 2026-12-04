from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from codex_video_use.timeline import _extract_waveform


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is required")
@pytest.mark.parametrize(
    "audio_start,audio_duration,start,end,expected",
    [
        (1, 1, 0, 2, [0] * 10 + [1] * 10),
        (0, 1, 0, 2, [1] * 10 + [0] * 10),
        (1, 0.5, 0.5, 2, [0] * 5 + [1] * 5 + [0] * 5),
        (1, 0.5, 0, 0.5, [0] * 5),
        (0, 0.5, 1, 2, [0] * 10),
    ],
)
def test_waveform_keeps_audio_in_its_requested_time_interval(
    tmp_path: Path, audio_start: float, audio_duration: float,
    start: float, end: float, expected: list[int],
) -> None:
    source = tmp_path / "offset-audio.mkv"
    # PCM avoids encoder priming so the expected start and end are exact.
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-t", "2", "-i", "color=c=blue:s=64x48:r=10",
            "-itsoffset", str(audio_start), "-f", "lavfi",
            "-t", str(audio_duration), "-i", "sine=frequency=800:sample_rate=16000",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le",
            str(source),
        ],
        check=True, capture_output=True, timeout=30,
    )

    waveform = _extract_waveform(source, start, end, samples=len(expected))

    np.testing.assert_allclose(waveform, expected, atol=0.01)
