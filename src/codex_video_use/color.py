from __future__ import annotations

from pathlib import Path

from .utils import run


HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
HDR_TONEMAP_FILTER = (
    "zscale=t=linear:npl=100,"
    "format=gbrpf32le,"
    "zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv,"
    "format=yuv420p"
)


def source_color_transfer(source_path: Path) -> str:
    result = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=color_transfer",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(source_path),
        ],
        capture_output=True,
        check=False,
        quiet=True,
    )
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()


def needs_hdr_tonemap(source_path: Path) -> bool:
    return source_color_transfer(source_path) in HDR_TRANSFERS
