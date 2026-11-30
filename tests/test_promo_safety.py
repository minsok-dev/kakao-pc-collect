# [변경사유]: 홍보 무인 운영 안전장치 — 단계별 재시도·확인 필요·횟수 제한·마감·휴무·알림·점검·공유 잠금
"""promo safety."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.promo_campaign import (
    PromoCampaignError,
    StepNotSent,
    load_meta,
    load_sent,
    room_state,
)
from kakao_pc_collect.promo_weekly import (
    check_weekly_campaigns,
    run_weekly_promo,
    weekly_sent_path,
)
from kakao_pc_collect.ui_lock import UiBusy, kakao_ui_lock, lock_path, pid_alive

MON = datetime(2026, 11, 30, 10, 0)


def _specs() -> list[RoomSpec]:
    return [
        RoomSpec(id="room_a", search="방 A"),
        RoomSpec(id="room_b", search="방 B"),
    ]


def _write_mon(folder: Path, *, extra: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Mon.yaml").write_text(
        f"""send_time: "10:00"
{extra}body: "공통 문구"
rooms:
  - id: room_a
    url: "https://example.com/a"
  - id: room_b
    url: "https://example.com/b"
""",
        encoding="utf-8",
    )


def _open(search: str) -> tuple[int, str]:
    return 1, search


def test_retry_resumes_from_failed_step_without_duplicates(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    calls: list[tuple[str, str]] = []
    fail = {"on": True}

    def sender(hwnd: int, step) -> None:
        calls.append((step.value[-1], step.label))
        if fail["on"] and step.value.endswith("/a"):
            raise StepNotSent("enter_failed")

    first = run_weekly_promo(tmp_path, _specs(), now=MON, opener=_open, sender=sender)
    assert first["status"] == "partial"
    record = load_sent(weekly_sent_path(tmp_path, MON))
    assert record["room_a"]["steps"] == {"body": "done", "url": "failed"}
    assert record["room_a"]["attempts"] == 1

    calls.clear()
    fail["on"] = False
    second = run_weekly_promo(
        tmp_path, _specs(), now=MON.replace(minute=10), opener=_open, sender=sender
    )
    assert second["status"] == "sent"
    # room_b 는 이미 끝났고, room_a 는 body 를 다시 보내지 않고 url 만 보낸다
    assert calls == [("a", "url")]


def test_unknown_step_needs_check_and_is_not_retried(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    calls: list[str] = []

    def sender(hwnd: int, step) -> None:
        calls.append(step.label)
        if step.value.endswith("/a") and step.label == "url":
            raise RuntimeError("crashed after enter")  # StepNotSent 가 아니면 알 수 없는 상태

    first = run_weekly_promo(tmp_path, _specs(), now=MON, opener=_open, sender=sender)
    assert first["status"] == "partial"
    record = load_sent(weekly_sent_path(tmp_path, MON))
    assert record["room_a"]["steps"]["url"] == "unknown"
    assert room_state(record["room_a"]) == "needs_check"

    calls.clear()
    second = run_weekly_promo(
        tmp_path, _specs(), now=MON.replace(minute=10), opener=_open, sender=sender
    )
    assert second["status"] == "blocked"
    assert calls == []


def test_in_progress_left_by_crash_needs_check(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    path = weekly_sent_path(tmp_path, MON)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "rooms": {
                    "room_a": {
                        "ok": False,
                        "attempts": 1,
                        "steps": {"body": "done", "url": "in_progress"},
                    },
                    "room_b": {"ok": True, "attempts": 1, "steps": {"body": "done", "url": "done"}},
                }
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []
    out = run_weekly_promo(
        tmp_path, _specs(), now=MON, opener=_open, sender=lambda _h, s: calls.append(s.label)
    )
    assert out["status"] == "blocked"
    assert calls == []


def test_gives_up_after_max_attempts(tmp_path: Path) -> None:
    _write_mon(tmp_path)

    def sender(hwnd: int, step) -> None:
        if step.value.endswith("/a"):
            raise StepNotSent("text_paste_failed")

    statuses = []
    for minute in (0, 10, 20, 30):
        out = run_weekly_promo(
            tmp_path, _specs(), now=MON.replace(minute=minute), opener=_open, sender=sender
        )
        statuses.append(out["status"])
    assert statuses == ["partial", "partial", "partial", "blocked"]
    record = load_sent(weekly_sent_path(tmp_path, MON))
    assert record["room_a"]["attempts"] == 3
    assert room_state(record["room_a"]) == "gave_up"


def test_expired_after_deadline_does_not_send(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    calls: list[str] = []
    out = run_weekly_promo(
        tmp_path,
        _specs(),
        now=datetime(2026, 11, 30, 12, 30),  # send_time 10:00 + 2시간 초과
        opener=_open,
        sender=lambda _h, s: calls.append(s.label),
    )
    assert out["status"] == "expired"
    assert out["ok"] is True
    assert calls == []


def test_force_resends_everything(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    calls: list[str] = []
    sender = lambda _h, s: calls.append(s.label)  # noqa: E731
    run_weekly_promo(tmp_path, _specs(), now=MON, opener=_open, sender=sender)
    calls.clear()
    out = run_weekly_promo(
        tmp_path, _specs(), now=MON.replace(minute=10), force=True, opener=_open, sender=sender
    )
    assert out["status"] == "sent"
    assert calls == ["body", "url", "body", "url"]


def test_missing_day_file_is_not_an_error(tmp_path: Path) -> None:
    out = run_weekly_promo(tmp_path, _specs(), now=MON)
    assert out["status"] == "no_campaign"
    assert out["ok"] is True


def test_top_level_enabled_false_is_holiday(tmp_path: Path) -> None:
    _write_mon(tmp_path, extra="enabled: false\n")
    calls: list[str] = []
    out = run_weekly_promo(
        tmp_path, _specs(), now=MON, opener=_open, sender=lambda _h, s: calls.append(s.label)
    )
    assert out["status"] == "disabled"
    assert calls == []


def test_top_level_enabled_typo_is_error(tmp_path: Path) -> None:
    _write_mon(tmp_path, extra='enabled: "false"\n')
    with pytest.raises(PromoCampaignError, match="enabled"):
        run_weekly_promo(tmp_path, _specs(), now=MON)


def test_yaml_syntax_error_is_promo_error_and_notified_once(tmp_path: Path) -> None:
    (tmp_path / "Mon.yaml").write_text("body: |\n    \n   들여쓰기 오류\nrooms: [\n", encoding="utf-8")
    sent: list[str] = []

    def notifier(text: str) -> dict:
        sent.append(text)
        return {"ok": True}

    for minute in (0, 10):
        with pytest.raises(PromoCampaignError, match="YAML"):
            run_weekly_promo(tmp_path, _specs(), now=MON.replace(minute=minute), notifier=notifier)
    assert len(sent) == 1
    assert "설정 오류" in sent[0]


def test_result_notice_sent_once_when_all_rooms_final(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    notices: list[str] = []

    def notifier(text: str) -> dict:
        notices.append(text)
        return {"ok": True}

    sender = lambda _h, _s: None  # noqa: E731
    first = run_weekly_promo(
        tmp_path, _specs(), now=MON, opener=_open, sender=sender, notifier=notifier
    )
    second = run_weekly_promo(
        tmp_path, _specs(), now=MON.replace(minute=10), opener=_open, sender=sender, notifier=notifier
    )
    assert first["status"] == "sent"
    assert second["status"] == "already_sent"
    assert len(notices) == 1
    assert "2/2방 완료" in notices[0]
    assert load_meta(weekly_sent_path(tmp_path, MON))["notified"] is True


def test_no_notice_while_retry_remains(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    notices: list[str] = []

    def sender(hwnd: int, step) -> None:
        if step.value.endswith("/a"):
            raise StepNotSent("enter_failed")

    run_weekly_promo(
        tmp_path,
        _specs(),
        now=MON,
        opener=_open,
        sender=sender,
        notifier=lambda text: notices.append(text) or {"ok": True},
    )
    assert notices == []


def test_notice_retries_are_capped(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    tries: list[str] = []

    def notifier(text: str) -> dict:
        tries.append(text)
        return {"ok": False, "error": "boom"}

    sender = lambda _h, _s: None  # noqa: E731
    for minute in range(0, 60, 10):
        run_weekly_promo(
            tmp_path,
            _specs(),
            now=MON.replace(minute=minute),
            opener=_open,
            sender=sender,
            notifier=notifier,
        )
    assert len(tries) == 3


def test_busy_lock_skips_without_touching_rooms(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    opened: list[str] = []

    def busy_lock():
        raise UiBusy("collect", 123)

    out = run_weekly_promo(
        tmp_path,
        _specs(),
        now=MON,
        opener=lambda s: opened.append(s) or (1, s),
        sender=lambda _h, _s: None,
        ui_lock=busy_lock,
    )
    assert out["status"] == "busy"
    assert out["ok"] is True
    assert out["busy_owner"] == "collect"
    assert opened == []
    # 방 기록을 만들지 않았으므로 다음 실행에서 정상 발송된다
    again = run_weekly_promo(
        tmp_path, _specs(), now=MON.replace(minute=10), opener=_open, sender=lambda _h, _s: None
    )
    assert again["status"] == "sent"


def test_check_lists_every_weekday_and_errors(tmp_path: Path) -> None:
    _write_mon(tmp_path)
    (tmp_path / "Tue.yaml").write_text(
        'send_time: "10:00"\nimage: images/none.jpg\nbody: "x"\nrooms:\n  - id: room_a\n',
        encoding="utf-8",
    )
    (tmp_path / "Wed.yaml").write_text("enabled: false\n", encoding="utf-8")
    rows = {row["day"]: row for row in check_weekly_campaigns(tmp_path, _specs())}
    assert len(rows) == 7
    assert rows["Mon"]["errors"] == [] and rows["Mon"]["rooms_on"] == ["room_a", "room_b"]
    assert rows["Tue"]["errors"] and "이미지 없음" in rows["Tue"]["errors"][0]
    assert rows["Wed"]["enabled"] is False
    assert rows["Thu"]["exists"] is False


def test_ui_lock_blocks_second_holder_and_releases(tmp_path: Path) -> None:
    with kakao_ui_lock(tmp_path, owner="a"):
        assert lock_path(tmp_path).is_file()
        # 같은 프로세스 PID 는 stale 로 취급되므로, 다른 살아 있는 PID 로 바꿔 충돌을 만든다.
        data = json.loads(lock_path(tmp_path).read_text(encoding="utf-8"))
        data["pid"] = os.getppid() or 4
        lock_path(tmp_path).write_text(json.dumps(data), encoding="utf-8")
        if pid_alive(int(data["pid"])):
            with pytest.raises(UiBusy):
                with kakao_ui_lock(tmp_path, owner="b", wait_sec=0):
                    pass
        lock_path(tmp_path).unlink()
    assert not lock_path(tmp_path).exists()


def test_ui_lock_takes_over_dead_pid(tmp_path: Path) -> None:
    lock_path(tmp_path).write_text(
        json.dumps({"pid": 999999, "owner": "ghost", "since": "2026-11-30T00:00:00"}),
        encoding="utf-8",
    )
    assert not pid_alive(999999)
    with kakao_ui_lock(tmp_path, owner="x"):
        assert json.loads(lock_path(tmp_path).read_text(encoding="utf-8"))["owner"] == "x"
    assert not lock_path(tmp_path).exists()


def test_ui_lock_disabled_does_nothing(tmp_path: Path) -> None:
    with kakao_ui_lock(tmp_path, owner="x", enabled=False):
        assert not lock_path(tmp_path).exists()
