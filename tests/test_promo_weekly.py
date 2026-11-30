from datetime import datetime
from pathlib import Path

import pytest

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.promo_campaign import PromoCampaignError
from kakao_pc_collect.promo_weekly import run_weekly_promo, weekly_sent_path


def _specs() -> list[RoomSpec]:
    return [RoomSpec(id="room_a", search="방 A", enabled=True)]


def _write_day(folder: Path, day: str, *, send_time: str = "10:00") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.yaml").write_text(
        f'''send_time: "{send_time}"
body: "요일별 문구"
rooms:
  - id: room_a
    url: "https://example.com"
''',
        encoding="utf-8",
    )


def _write_day_with_room_extra(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Mon.yaml").write_text(
        '''send_time: "10:00"
body: "공통 문구"
rooms:
  - id: room_a
    enabled: true
    url: "https://example.com"
    body2: "방별 추가 문구"
    url2: "https://example.com/extra"
  - id: room_disabled
    enabled: false
    url: "https://example.com/disabled"
''',
        encoding="utf-8",
    )


def test_selects_monday_and_waits_until_send_time(tmp_path: Path) -> None:
    _write_day(tmp_path, "Mon")
    out = run_weekly_promo(tmp_path, _specs(), now=datetime(2026, 11, 30, 9, 50))
    assert out["status"] == "not_due"
    assert out["weekday"] == "Mon"


def test_same_day_skips_but_next_week_sends_again(tmp_path: Path) -> None:
    _write_day(tmp_path, "Mon")
    calls: list[str] = []

    def sender(_hwnd: int, step) -> None:
        calls.append(step.label)

    first = run_weekly_promo(
        tmp_path,
        _specs(),
        now=datetime(2026, 11, 30, 10, 0),
        opener=lambda _search: (1, "방 A"),
        sender=sender,
    )
    second = run_weekly_promo(
        tmp_path,
        _specs(),
        now=datetime(2026, 11, 30, 10, 10),
        opener=lambda _search: (1, "방 A"),
        sender=sender,
    )
    third = run_weekly_promo(
        tmp_path,
        _specs(),
        now=datetime(2026, 12, 7, 10, 0),
        opener=lambda _search: (1, "방 A"),
        sender=sender,
    )
    assert first["status"] == "sent"
    assert second["status"] == "already_sent"
    assert third["status"] == "sent"
    assert calls == ["body", "url", "body", "url"]
    assert weekly_sent_path(tmp_path, datetime(2026, 11, 30)).is_file()
    assert weekly_sent_path(tmp_path, datetime(2026, 12, 7)).is_file()


def test_weekly_keeps_room_specific_second_set(tmp_path: Path) -> None:
    _write_day_with_room_extra(tmp_path)
    labels: list[str] = []
    out = run_weekly_promo(
        tmp_path,
        _specs(),
        dry_run=True,
        now=datetime(2026, 11, 30, 10, 0),
        opener=lambda _search: (1, "방 A"),
        sender=lambda _hwnd, step: labels.append(step.label),
    )
    assert out["status"] == "dry_run"
    assert [step["label"] for step in out["rooms"][0]["steps"]] == [
        "body",
        "url",
        "body2",
        "url2",
    ]
    assert [room["id"] for room in out["rooms"]] == ["room_a"]
    assert labels == []


def test_rejects_fixed_send_at(tmp_path: Path) -> None:
    _write_day(tmp_path, "Mon")
    path = tmp_path / "Mon.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + 'send_at: "2026-11-30 10:00"\n',
        encoding="utf-8",
    )
    with pytest.raises(PromoCampaignError, match="send_time"):
        run_weekly_promo(tmp_path, _specs(), now=datetime(2026, 11, 30, 10, 0))
