# [변경사유]: 일별 홍보(promo --campaign)도 관리자 방에 발송 결과를 한 번 알리는지 확인
"""dated promo admin notification."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.promo_campaign import PromoCampaignError, load_meta, sent_path_for
from kakao_pc_collect.promo_send import run_promo
from kakao_pc_collect.promo_weekly import (
    notify_dated_promo_config_error,
    notify_dated_promo_result,
)

NOW = datetime(2026, 12, 21, 16, 30)


def _specs() -> list[RoomSpec]:
    return [
        RoomSpec(id="room_a", search="방 A"),
        RoomSpec(id="room_b", search="방 B"),
    ]


def _write(folder: Path) -> Path:
    path = folder / "20261221.yaml"
    path.write_text(
        """id: example-20261221
send_at: "2026-12-21 16:30"
body: "BBMA 안내"
rooms:
  - id: room_a
    url: "https://example.com/a"
  - id: room_b
    url: "https://example.com/b"
""",
        encoding="utf-8",
    )
    return path


def _open(search: str) -> tuple[int, str]:
    return 1, search


def _run(path: Path, *, now: datetime = NOW, dry_run: bool = False) -> dict:
    return run_promo(
        path,
        _specs(),
        dry_run=dry_run,
        now=now,
        opener=_open,
        sender=lambda _h, _s: None,
    )


def test_dated_promo_notifies_once_after_completion(tmp_path: Path) -> None:
    path = _write(tmp_path)
    notices: list[str] = []

    def notifier(text: str) -> dict:
        notices.append(text)
        return {"ok": True}

    first = _run(path)
    notify_dated_promo_result(path, first, moment=NOW, notifier=notifier)
    second = _run(path, now=NOW.replace(minute=40))
    notify_dated_promo_result(path, second, moment=NOW.replace(minute=40), notifier=notifier)

    assert first["status"] == "sent"
    assert second["status"] == "already_sent"
    assert len(notices) == 1
    assert "[홍보 12/21(Mon)] 발송 결과: 2/2방 완료" in notices[0]
    assert "- 방 A: 발송 완료" in notices[0]
    assert load_meta(sent_path_for(path))["notified"] is True


def test_dated_promo_already_finished_record_is_notified_on_next_run(tmp_path: Path) -> None:
    path = _write(tmp_path)
    _run(path)
    notices: list[str] = []
    later = _run(path, now=NOW.replace(minute=40))
    notify_dated_promo_result(
        path,
        later,
        moment=NOW.replace(minute=40),
        notifier=lambda text: notices.append(text) or {"ok": True},
    )
    assert later["status"] == "already_sent"
    assert len(notices) == 1
    assert "2/2방 완료" in notices[0]


def test_dated_promo_before_send_at_does_not_notify(tmp_path: Path) -> None:
    path = _write(tmp_path)
    notices: list[str] = []
    out = _run(path, now=NOW.replace(hour=15, minute=40))
    notify_dated_promo_result(
        path,
        out,
        moment=NOW.replace(hour=15, minute=40),
        notifier=lambda text: notices.append(text) or {"ok": True},
    )
    assert out["status"] == "not_due"
    assert notices == []


def test_dated_promo_dry_run_does_not_notify(tmp_path: Path) -> None:
    path = _write(tmp_path)
    notices: list[str] = []
    out = _run(path, dry_run=True)
    notify_dated_promo_result(
        path,
        out,
        moment=NOW,
        notifier=lambda text: notices.append(text) or {"ok": True},
        dry_run=True,
    )
    assert out["status"] == "dry_run"
    assert notices == []
    assert not sent_path_for(path).exists()


def test_dated_promo_config_error_notified_once(tmp_path: Path) -> None:
    path = tmp_path / "20261221.yaml"
    path.write_text("rooms: [\n", encoding="utf-8")
    notices: list[str] = []

    def notifier(text: str) -> dict:
        notices.append(text)
        return {"ok": True}

    for _ in range(2):
        with pytest.raises(PromoCampaignError):
            run_promo(path, _specs(), now=NOW, opener=_open, sender=lambda _h, _s: None)
        notify_dated_promo_config_error(path, "YAML 문법 오류", moment=NOW, notifier=notifier)
    assert len(notices) == 1
    assert "설정 오류" in notices[0]
