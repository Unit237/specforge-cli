"""PeerMirror writes each event id at most once and keeps files bounded."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from spec_cli.realtime import mirror as mirror_mod
from spec_cli.realtime.events import IncomingEvent
from spec_cli.realtime.mirror import PeerMirror


def _event(eid: int, text: str = "hello") -> IncomingEvent:
    at = datetime(2026, 5, 8, 12, 0, 0, tzinfo=timezone.utc)
    return IncomingEvent(
        id=eid,
        project_id=1,
        session_id="s",
        source="codex",
        role="user",
        branch="main",
        commit_sha=None,
        model=None,
        summary=None,
        text=text,
        title=None,
        cwd=None,
        paths_touched=[],
        turn_at=at,
        received_at=at,
        author_user_id=7,
        author_handle="alice",
        author_name="Alice",
        author_avatar_url=None,
    )


def _target(bundle: Path) -> Path:
    return bundle / "prompts" / "captured" / "peers" / "alice" / "main.prompts"


def test_repeated_event_id_is_written_once(tmp_path: Path) -> None:
    m = PeerMirror(tmp_path)
    m.write_event(_event(41))
    m.write_event(_event(41))
    m.write_event(_event(42))
    body = _target(tmp_path).read_text(encoding="utf-8")
    assert body.count("id = 41\n") == 1
    assert body.count("id = 42\n") == 1


def test_ids_already_on_disk_are_not_rewritten_after_restart(tmp_path: Path) -> None:
    PeerMirror(tmp_path).write_event(_event(5))
    fresh = PeerMirror(tmp_path)  # a new daemon run, same file
    fresh.write_event(_event(5))
    fresh.write_event(_event(6))
    assert _target(tmp_path).read_text(encoding="utf-8").count("id = 5\n") == 1


def test_id_text_inside_a_prompt_body_is_not_taken_as_an_id(tmp_path: Path) -> None:
    body = "line one\nid = 99\n[[turn]]\nid = 98"
    PeerMirror(tmp_path).write_event(_event(1, text=body))
    assert mirror_mod._read_mirrored_ids(_target(tmp_path)) == {1}


def test_file_is_rotated_when_it_passes_the_cap(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mirror_mod, "MAX_MIRROR_BYTES", 600)
    m = PeerMirror(tmp_path)
    for i in range(1, 12):
        m.write_event(_event(i, text="x" * 100))
    target = _target(tmp_path)
    rotated = target.with_name(target.name + ".1")
    assert rotated.is_file()
    assert target.stat().st_size <= 600 + 400
    assert rotated.stat().st_size <= 600 + 400
    # Ids written before the rotation stay recorded, so a replay is skipped.
    m.write_event(_event(1, text="x" * 100))
    assert target.read_text(encoding="utf-8").count("id = 1\n") == 0


def test_rotated_out_id_is_not_rewritten_after_restart(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mirror_mod, "MAX_MIRROR_BYTES", 600)
    PeerMirror(tmp_path)
    m = PeerMirror(tmp_path)
    for i in range(1, 12):
        m.write_event(_event(i, text="x" * 100))
    target = _target(tmp_path)
    rotated = target.with_name(target.name + ".1")
    assert rotated.is_file()
    # Event 1 has rotated out of both kept files; a new run replays it.
    assert "id = 1\n" not in target.read_text(encoding="utf-8")
    assert "id = 1\n" not in rotated.read_text(encoding="utf-8")
    fresh = PeerMirror(tmp_path)
    fresh.write_event(_event(1, text="x" * 100))
    fresh.write_event(_event(2, text="x" * 100))
    text = target.read_text(encoding="utf-8") + rotated.read_text(encoding="utf-8")
    assert "id = 1\n" not in text
    assert "id = 2\n" not in text
