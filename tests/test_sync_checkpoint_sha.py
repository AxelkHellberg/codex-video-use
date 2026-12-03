from __future__ import annotations

import json
from pathlib import Path

import pytest

from codex_video_use.syncer import (
    build_sync_parser,
    record_checkpoint,
    record_result,
    run_sync_cli,
)


INVALID_REVISIONS = ["", "main", "HEAD", "a" * 12, "g" * 40, "a" * 39, "a" * 41]


def _record(path: Path, action: str, sha: str):
    if action == "checkpoint":
        return record_checkpoint(path, sha=sha, note="Reviewed and validated.")
    return record_result(path, sha=sha, result=action)


@pytest.mark.parametrize("action", ["checkpoint", "success", "failure"])
@pytest.mark.parametrize("sha", INVALID_REVISIONS)
def test_invalid_revision_preserves_checkpoint_bytes(tmp_path: Path, action: str, sha: str) -> None:
    state_path = tmp_path / "state.json"
    original = b'{ "last_synced_sha": "0123456789abcdef0123456789abcdef01234567", "custom": true }\n'
    state_path.write_bytes(original)

    with pytest.raises(ValueError, match="full 40-character hexadecimal commit SHA"):
        _record(state_path, action, sha)

    assert state_path.read_bytes() == original


@pytest.mark.parametrize("action", ["checkpoint", "success", "failure"])
def test_invalid_revision_is_rejected_before_reading_missing_state(tmp_path: Path, action: str) -> None:
    state_path = tmp_path / "absent" / "state.json"

    with pytest.raises(ValueError, match="full 40-character hexadecimal commit SHA"):
        _record(state_path, action, "main")

    assert not state_path.parent.exists()


@pytest.mark.parametrize("action", ["checkpoint", "success", "failure"])
def test_full_commit_sha_is_recorded_without_losing_state_fields(tmp_path: Path, action: str) -> None:
    state_path = tmp_path / "state.json"
    previous = "0123456789abcdef0123456789abcdef01234567"
    sha = "abcdef0123" * 4
    state_path.write_text(json.dumps({"last_synced_sha": previous, "custom": True}), encoding="utf-8")

    result = _record(state_path, action, sha)
    persisted = json.loads(state_path.read_text(encoding="utf-8"))

    assert persisted == result
    assert persisted["last_checked_sha"] == sha
    assert persisted["last_synced_sha"] == (previous if action == "failure" else sha)
    assert persisted["custom"] is True
    assert persisted["last_result"] == ("validated" if action == "checkpoint" else action)


def test_uppercase_commit_sha_is_stored_in_canonical_form(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text("{}", encoding="utf-8")
    sha = "ABCDEF0123" * 4

    recorded = record_checkpoint(state_path, sha=sha, note="Reviewed.")

    assert recorded["last_synced_sha"] == sha.lower()
    assert recorded["last_checked_sha"] == sha.lower()


@pytest.mark.parametrize("action", ["checkpoint", "success", "failure"])
def test_cli_rejects_revision_alias_before_reading_state(tmp_path: Path, action: str, capsys) -> None:
    state_path = tmp_path / "missing.json"
    args = ["--state", str(state_path), "checkpoint" if action == "checkpoint" else "record", "--sha", "HEAD"]
    args += ["--note", "Reviewed."] if action == "checkpoint" else ["--result", action]

    with pytest.raises(SystemExit) as error:
        parsed = build_sync_parser().parse_args(args)
        run_sync_cli(parsed)

    assert error.value.code == 2
    assert "full 40-character hexadecimal commit SHA" in capsys.readouterr().err
    assert not state_path.exists()
