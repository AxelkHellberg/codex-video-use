import json
import shutil
from pathlib import Path
from subprocess import CompletedProcess

import numpy as np
import pytest

from codex_video_use import timeline
from codex_video_use.utils import run


@pytest.mark.parametrize(
    "stream,container,start,end,accepted",
    [
        ({"start_time": "2", "duration": "2"}, {"start_time": "0", "duration": "5"}, 2, 4, True),
        ({"start_time": "2", "duration": "2"}, {"start_time": "0", "duration": "5"}, 0, 0.5, False),
        ({"start_time": "2", "duration": "2"}, {"start_time": "0", "duration": "5"}, 1.9, 2.5, False),
        ({"start_time": "2", "duration": "2"}, {"start_time": "0", "duration": "5"}, 3.5, 4.1, False),
        ({"start_time": "5.5", "duration": "0.5"}, {"start_time": "5", "duration": "1"}, 0.5, 1, True),
        ({"start_time": "4.5", "duration": "1"}, {"start_time": "5", "duration": "1"}, 0, 0.5, True),
        ({"start_time": "4.5", "duration": "1"}, {"start_time": "5", "duration": "1"}, 0, 0.75, False),
        ({"start_time": "2", "duration": "N/A"}, {"start_time": "0", "duration": "5"}, 2, 5, True),
        ({"start_time": "2", "duration": "N/A"}, {"start_time": "0", "duration": "5"}, 4, 5.5, False),
        ({"start_time": "N/A", "duration": "2"}, {"start_time": "5", "duration": "4"}, 0, 2, True),
        ({"start_time": "nan", "duration": "2"}, {"start_time": "inf", "duration": "4"}, 0, 2, True),
        ({"duration": "2"}, {"duration": "5"}, 0, 2, True),
    ],
)
def test_timeline_range_uses_container_relative_video_bounds(
    tmp_path: Path, monkeypatch, stream, container, start, end, accepted
):
    monkeypatch.setattr(
        timeline, "run",
        lambda command, **kwargs: CompletedProcess(
            command, 0, stdout=json.dumps({
                "streams": [stream], "format": container,
                "packets": [{"pts_time": "2", "duration_time": "3"}],
            })
        ),
    )
    extracted = []

    def extract_frames(*args):
        extracted.append(True)
        return []

    monkeypatch.setattr(timeline, "_extract_frames", extract_frames)
    monkeypatch.setattr(timeline, "_extract_waveform", lambda *args: np.zeros(10))
    output = tmp_path / "new" / "timeline.png"
    if accepted:
        timeline.render_timeline_image(Path("source.mp4"), start, end, output_path=output)
        assert extracted == [True]
        assert output.is_file()
    else:
        with pytest.raises(ValueError, match="video duration"):
            timeline.render_timeline_image(Path("source.mp4"), start, end, output_path=output)
        assert extracted == []
        assert not output.parent.exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is required")
@pytest.mark.parametrize("start,end,accepted", [(2.2, 3, True), (2, 4, True), (0, 0.5, False), (1.9, 2.5, False)])
def test_real_delayed_video_accepts_its_available_interval(tmp_path: Path, start, end, accepted):
    source = tmp_path / "delayed.mp4"
    run(
        ["ffmpeg", "-v", "error", "-y", "-itsoffset", "2",
         "-f", "lavfi", "-t", "2", "-i", "color=c=red:size=160x90:rate=24",
         "-f", "lavfi", "-t", "5", "-i", "sine=frequency=880:sample_rate=48000",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
         "-c:a", "aac", str(source)],
        capture_output=True, quiet=True,
    )
    metadata = json.loads(run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=start_time,duration:format=start_time,duration", "-of", "json", str(source)],
        capture_output=True, quiet=True,
    ).stdout)
    assert float(metadata["streams"][0]["start_time"]) == 2
    assert float(metadata["streams"][0]["duration"]) == 2
    assert float(metadata["format"]["start_time"]) == 0
    output = tmp_path / "new" / "timeline.png"
    if accepted:
        timeline.render_timeline_image(source, start, end, output_path=output, frame_count=1)
        assert output.is_file()
    else:
        with pytest.raises(ValueError, match="video duration"):
            timeline.render_timeline_image(source, start, end, output_path=output, frame_count=1)
        assert not output.parent.exists()
