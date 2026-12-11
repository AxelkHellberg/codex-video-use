from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest


def _command(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(args, check=True, capture_output=True, timeout=60)


def _video_info(path: Path) -> dict:
    return json.loads(
        _command(
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_streams", "-of", "json", str(path),
        ).stdout
    )["streams"][0]


def _mean_rgb(path: Path) -> np.ndarray:
    pixels = _command(
        "ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ).stdout
    return np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 3).mean(axis=0)


def _audio_packets(path: Path) -> list[str]:
    return [
        packet["data_hash"]
        for packet in json.loads(
            _command(
                "ffprobe", "-v", "error", "-select_streams", "a:0",
                "-show_packets", "-show_data_hash", "sha256", "-of", "json", str(path),
            ).stdout
        )["packets"]
    ]


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)
@pytest.mark.parametrize(
    ("transfer", "primaries", "matrix", "color"),
    [
        ("smpte2084", "bt2020", "bt2020nc", "gray"),
        ("arib-std-b67", "bt2020", "bt2020nc", "red"),
        ("bt709", "bt709", "bt709", "gray"),
    ],
    ids=["pq", "hlg", "sdr"],
)
@pytest.mark.parametrize("grade", ["", "neutral", "eq=brightness=0.1"], ids=["none", "preset", "custom"])
def test_grade_cli_matches_rendered_sdr_colors(
    tmp_path: Path, transfer: str, primaries: str, matrix: str, color: str, grade: str,
) -> None:
    source = tmp_path / "source.mp4"
    _command(
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        f"color={color}:s=160x90:r=24", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=48000", "-t", "0.5",
        "-vf", f"setparams=color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p10le", "-x264-params",
        f"colorprim={primaries}:transfer={transfer}:colormatrix={matrix}",
        "-c:a", "aac", str(source),
    )
    assert _video_info(source)["color_transfer"] == transfer
    source_hash = hashlib.sha256(source.read_bytes()).digest()
    graded = tmp_path / "graded.mp4"
    bin_dir = Path(sys.executable).parent
    _command(
        str(bin_dir / "codex-video-use-grade"), str(source), "--filter", grade,
        "-o", str(graded),
    )

    # A solid frame is unaffected by the renderer's canvas resize. Its existing
    # HDR-to-SDR path defines the color workflow that standalone grading follows.
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    edl = edit_dir / "edl.json"
    edl.write_text(json.dumps({
        "sources": {"source": str(source)},
        "segments": [{"source": "source", "start": 0, "end": 0.5}],
        "grade": grade,
    }), encoding="utf-8")
    rendered = edit_dir / "preview.mp4"
    _command(
        str(bin_dir / "codex-video-use-render"), str(edl), "-o", str(rendered),
        "--preview", "--no-subtitles", "--no-normalize",
    )

    graded_info = _video_info(graded)
    assert (graded_info["width"], graded_info["height"]) == (160, 90)
    assert graded_info["pix_fmt"] == "yuv420p"
    np.testing.assert_allclose(_mean_rgb(graded), _mean_rgb(rendered), atol=3)
    assert {
        field: graded_info[field]
        for field in ("color_transfer", "color_primaries", "color_space")
    } == {field: "bt709" for field in ("color_transfer", "color_primaries", "color_space")}
    if transfer == "smpte2084" and not grade:
        np.testing.assert_allclose(_mean_rgb(graded), [153, 153, 153], atol=3)
    assert _audio_packets(graded) == _audio_packets(source)
    assert hashlib.sha256(source.read_bytes()).digest() == source_hash
    _command("ffmpeg", "-v", "error", "-i", str(graded), "-f", "null", "-")


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are required",
)
@pytest.mark.parametrize("first_transfer", ["smpte2084", "bt709"], ids=["hdr-first", "sdr-first"])
def test_grade_cli_tonemaps_the_selected_first_video(tmp_path: Path, first_transfer: str) -> None:
    second_transfer = "bt709" if first_transfer == "smpte2084" else "smpte2084"
    sources = []
    for index, transfer in enumerate((first_transfer, second_transfer)):
        primaries = "bt709" if transfer == "bt709" else "bt2020"
        matrix = "bt709" if transfer == "bt709" else "bt2020nc"
        source = tmp_path / f"source-{index}.mp4"
        size = "160x90" if index == 0 else "320x180"
        _command(
            "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
            f"color=gray:s={size}:r=24", "-t", "0.5", "-vf",
            f"setparams=color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p10le", "-x264-params",
            f"colorprim={primaries}:transfer={transfer}:colormatrix={matrix}", str(source),
        )
        sources.append(source)
    combined = tmp_path / "two-videos.mp4"
    _command(
        "ffmpeg", "-v", "error", "-y", "-i", str(sources[0]), "-i", str(sources[1]),
        "-map", "0:v:0", "-map", "1:v:0", "-c", "copy",
        "-disposition:v:0", "0", "-disposition:v:1", "default", str(combined),
    )
    source_hash = hashlib.sha256(combined.read_bytes()).digest()
    graded = tmp_path / "graded.mp4"
    _command(
        str(Path(sys.executable).parent / "codex-video-use-grade"), str(combined),
        "--filter", "", "-o", str(graded),
    )
    info = _video_info(graded)
    assert (info["width"], info["height"]) == (160, 90)
    assert info["color_transfer"] == "bt709"
    expected_gray = 153 if first_transfer == "smpte2084" else 128
    np.testing.assert_allclose(_mean_rgb(graded), [expected_gray] * 3, atol=3)
    assert hashlib.sha256(combined.read_bytes()).digest() == source_hash
    _command("ffmpeg", "-v", "error", "-i", str(graded), "-f", "null", "-")
