"""요일별 홍보 캠페인 선택과 날짜별 중복 전송 방지."""

from __future__ import annotations

from datetime import datetime, time
from pathlib import Path
from typing import Any, Callable

import yaml

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.promo_campaign import PromoCampaignError, PromoStep
from kakao_pc_collect.promo_send import run_promo


WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _send_time(path: Path) -> time | None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise PromoCampaignError(f"요일 캠페인은 YAML 객체여야 합니다: {path}")
    if raw.get("send_at") not in (None, ""):
        raise PromoCampaignError(
            f"주간 캠페인에는 send_at 대신 send_time을 사용하세요: {path.name}"
        )
    value = raw.get("send_time")
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        return time.fromisoformat(text)
    except ValueError as exc:
        raise PromoCampaignError(
            f"send_time 형식 오류: {text!r} (예: \"10:00\")"
        ) from exc


def weekly_campaign_path(campaign_dir: Path, moment: datetime) -> Path:
    """현재 요일의 Mon.yaml ... Sun.yaml 경로."""
    path = campaign_dir.resolve() / f"{WEEKDAY_NAMES[moment.weekday()]}.yaml"
    if not path.is_file():
        raise PromoCampaignError(f"오늘 요일 캠페인 파일이 없습니다: {path}")
    return path


def weekly_sent_path(campaign_dir: Path, moment: datetime) -> Path:
    """날짜별 기록. 다음 주 같은 요일에는 새로운 기록을 사용한다."""
    day = WEEKDAY_NAMES[moment.weekday()]
    return campaign_dir.resolve() / ".sent" / f"{moment:%Y%m%d}_{day}.sent.json"


def run_weekly_promo(
    campaign_dir: Path,
    room_specs: list[RoomSpec],
    *,
    coords: Any = None,
    dry_run: bool = False,
    force: bool = False,
    now: datetime | None = None,
    only_ids: set[str] | None = None,
    opener: Callable[[str], tuple[int, str]] | None = None,
    sender: Callable[[int, PromoStep], None] | None = None,
) -> dict[str, Any]:
    moment = now or datetime.now()
    campaign_path = weekly_campaign_path(campaign_dir, moment)
    scheduled = _send_time(campaign_path)
    due = scheduled is None or moment.time() >= scheduled

    if not due and not dry_run:
        return {
            "ok": True,
            "status": "not_due",
            "campaign": str(campaign_path),
            "weekday": WEEKDAY_NAMES[moment.weekday()],
            "date": moment.date().isoformat(),
            "send_time": scheduled.isoformat(timespec="minutes") if scheduled else None,
            "rooms": [],
        }

    out = run_promo(
        campaign_path,
        room_specs,
        coords=coords,
        dry_run=dry_run,
        force=force,
        ignore_schedule=True,
        now=moment,
        only_ids=only_ids,
        opener=opener,
        sender=sender,
        sent_record_path=weekly_sent_path(campaign_dir, moment),
    )
    out["campaign"] = str(campaign_path)
    out["weekday"] = WEEKDAY_NAMES[moment.weekday()]
    out["date"] = moment.date().isoformat()
    out["send_time"] = scheduled.isoformat(timespec="minutes") if scheduled else None
    if dry_run:
        out["due"] = due
    return out
