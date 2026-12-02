from __future__ import annotations

from pathlib import Path

import pytest

import codex_video_use.utils as utils
from codex_video_use.transcription import resolve_api_key


@pytest.mark.parametrize("file_value", ["", "older-file-key"])
@pytest.mark.parametrize("location", ["search", "working", "repository"])
def test_environment_key_overrides_dotenv_files(
    tmp_path: Path, monkeypatch, file_value: str, location: str
) -> None:
    roots = {name: tmp_path / name for name in ("search", "working", "repository")}
    for root in roots.values():
        root.mkdir()
    monkeypatch.chdir(roots["working"])
    monkeypatch.setattr(utils, "REPO_ROOT", roots["repository"])
    monkeypatch.setenv("ELEVENLABS_API_KEY", "process-key")
    (roots[location] / ".env").write_text(
        f"ELEVENLABS_API_KEY={file_value}\n", encoding="utf-8"
    )

    assert resolve_api_key(roots["search"]) == "process-key"


def test_explicit_empty_environment_key_is_not_replaced_by_dotenv(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    (tmp_path / ".env").write_text("ELEVENLABS_API_KEY=file-key\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="ELEVENLABS_API_KEY not found"):
        resolve_api_key(tmp_path)


def test_dotenv_fallback_keeps_search_working_repository_order(tmp_path: Path, monkeypatch) -> None:
    roots = [tmp_path / name for name in ("search", "working", "repository")]
    for index, root in enumerate(roots):
        root.mkdir()
        (root / ".env").write_text(
            f"ELEVENLABS_API_KEY='file-key-{index}'\n", encoding="utf-8"
        )
    monkeypatch.chdir(roots[1])
    monkeypatch.setattr(utils, "REPO_ROOT", roots[2])
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)

    for index, root in enumerate(roots):
        assert resolve_api_key(roots[0]) == f"file-key-{index}"
        (root / ".env").unlink()
    with pytest.raises(SystemExit, match="ELEVENLABS_API_KEY not found"):
        resolve_api_key(roots[0])
