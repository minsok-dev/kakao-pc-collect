"""요일별 홍보 캠페인 선택과 날짜별 중복 전송 방지."""

from __future__ import annotations

import json
from contextlib import AbstractContextManager
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

import yaml

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.logging_util import get_logger
from kakao_pc_collect.promo_campaign import (
    MAX_ROOM_ATTEMPTS,
    ROOM_DONE,
    ROOM_GAVE_UP,
    ROOM_NEEDS_CHECK,
    ROOM_NEW,
    ROOM_RETRY,
    PromoCampaignError,
    PromoStep,
    build_plans,
    load_campaign,
    load_meta,
    missing_image_files,
    update_meta,
)
from kakao_pc_collect.promo_send import run_promo

log = get_logger(__name__)

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# [변경사유]: 발송 시각에서 이 시간이 지나면 그날은 새로 보내지 않는다(수집 시간대에 늦게 나가는 것 방지).
GIVE_UP_AFTER = timedelta(hours=2)
# 알림 전송 자체가 실패했을 때 다시 시도하는 최대 횟수(10분마다 반복 방지)
NOTIFY_MAX_TRIES = 3

STATE_KO = {
    ROOM_DONE: "발송 완료",
    ROOM_NEW: "미발송",
    ROOM_RETRY: "재시도 대기",
    ROOM_NEEDS_CHECK: "확인 필요",
    ROOM_GAVE_UP: "재시도 횟수 초과",
}


def _read_top(path: Path) -> tuple[time | None, bool]:
    """요일 파일 최상위 설정: (send_time, enabled)."""
    # [변경사유]: YAML 문법 오류가 트레이스백으로 끝나지 않게 파일명과 위치를 담아 알린다.
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise PromoCampaignError(f"YAML 문법 오류 ({path.name}): {exc}") from exc
    if not isinstance(raw, dict):
        raise PromoCampaignError(f"요일 캠페인은 YAML 객체여야 합니다: {path}")
    if raw.get("send_at") not in (None, ""):
        raise PromoCampaignError(
            f"주간 캠페인에는 send_at 대신 send_time을 사용하세요: {path.name}"
        )
    # [변경사유]: 요일 전체 휴무를 명시하는 최상위 enabled. 생략은 true, 오타(문자열 등)는 오류.
    enabled_raw = raw.get("enabled")
    if enabled_raw is None:
        enabled = True
    elif isinstance(enabled_raw, bool):
        enabled = enabled_raw
    else:
        raise PromoCampaignError(
            f"최상위 enabled 는 true 또는 false 여야 합니다: {path.name} value={enabled_raw!r}"
        )
    value = raw.get("send_time")
    if value in (None, ""):
        return None, enabled
    text = str(value).strip()
    try:
        return time.fromisoformat(text), enabled
    except ValueError as exc:
        raise PromoCampaignError(
            f"send_time 형식 오류: {text!r} (예: \"10:00\")"
        ) from exc


def _send_time(path: Path) -> time | None:
    return _read_top(path)[0]


def weekly_campaign_file(campaign_dir: Path, moment: datetime) -> Path:
    """현재 요일의 Mon.yaml ... Sun.yaml 경로. 파일이 없어도 경로만 돌려준다."""
    return campaign_dir.resolve() / f"{WEEKDAY_NAMES[moment.weekday()]}.yaml"


def weekly_campaign_path(campaign_dir: Path, moment: datetime) -> Path:
    """현재 요일의 Mon.yaml ... Sun.yaml 경로. 파일이 없으면 오류."""
    path = weekly_campaign_file(campaign_dir, moment)
    if not path.is_file():
        raise PromoCampaignError(f"오늘 요일 캠페인 파일이 없습니다: {path}")
    return path


def weekly_sent_path(campaign_dir: Path, moment: datetime) -> Path:
    """날짜별 기록. 다음 주 같은 요일에는 새로운 기록을 사용한다."""
    day = WEEKDAY_NAMES[moment.weekday()]
    return campaign_dir.resolve() / ".sent" / f"{moment:%Y%m%d}_{day}.sent.json"


def _room_label(item: dict) -> str:
    return str(item.get("search") or item.get("id") or "?")


def build_promo_summary_ko(
    kind: str,
    *,
    moment: datetime,
    summary: list[dict[str, Any]] | None = None,
    detail: str = "",
    missing: list[str] | None = None,
) -> str:
    """관리자 방에 보낼 홍보 결과 요약. kind: final | expired | missing_image | config_error."""
    day = WEEKDAY_NAMES[moment.weekday()]
    head = f"[홍보 {moment:%m/%d}({day})]"
    items = summary or []
    done = sum(1 for item in items if item["state"] == ROOM_DONE)
    lines: list[str] = []
    if kind == "final":
        lines.append(f"{head} 발송 결과: {done}/{len(items)}방 완료")
    elif kind == "expired":
        lines.append(f"{head} 발송 기한 초과 — 남은 방은 오늘 보내지 않습니다")
    elif kind == "missing_image":
        lines.append(f"{head} 이미지 파일이 없어 발송하지 못했습니다")
        for path in missing or []:
            lines.append(f"- 없는 파일: {path.split(':')[-1]}")
        lines.append("이미지를 저장하면 다음 실행(10분 안)에 자동 발송됩니다.")
    elif kind == "config_error":
        lines.append(f"{head} 설정 오류로 발송하지 못했습니다")
        lines.append(detail[:300])
    if kind in ("final", "expired"):
        for item in items:
            state = STATE_KO.get(item["state"], item["state"])
            line = f"- {_room_label(item)}: {state}"
            if item["state"] == ROOM_NEEDS_CHECK:
                line += f" (나갔는지 알 수 없는 단계: {', '.join(item['check_steps'])} — 방을 직접 확인)"
            elif item["state"] in (ROOM_GAVE_UP, ROOM_RETRY, ROOM_NEW) and item["error"]:
                line += f" ({item['error'][:60]})"
            lines.append(line)
    return "\n".join(lines)


def _notify_once(
    sent_path: Path,
    flag: str,
    text: str,
    notifier: Callable[[str], dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """하루에 한 번만 알린다. 알림 전송이 실패하면 NOTIFY_MAX_TRIES 회까지만 다시 시도한다."""
    if notifier is None:
        return None
    meta = load_meta(sent_path)
    tries_key = f"{flag}_tries"
    if meta.get(flag) or int(meta.get(tries_key) or 0) >= NOTIFY_MAX_TRIES:
        return None
    try:
        result = notifier(text)
    except Exception as exc:  # noqa: BLE001
        log.exception("promo notify failed flag=%s", flag)
        result = {"ok": False, "error": str(exc)}
    if result.get("ok"):
        update_meta(sent_path, **{flag: True})
    else:
        update_meta(sent_path, **{tries_key: int(meta.get(tries_key) or 0) + 1})
    log.info("promo notify flag=%s ok=%s err=%s", flag, result.get("ok"), result.get("error"))
    return {"flag": flag, "ok": bool(result.get("ok")), "error": result.get("error")}


def _write_last_run(campaign_dir: Path, out: dict[str, Any]) -> None:
    """마지막으로 실제 시도한 결과. 알림이 없어도 사람이 파일로 확인할 수 있게 남긴다."""
    path = campaign_dir.resolve() / ".sent" / "last_run.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("promo last_run write fail path=%s err=%s", path, exc)


def _maybe_notify_result(
    out: dict[str, Any],
    sent_path: Path,
    moment: datetime,
    notifier: Callable[[str], dict[str, Any]] | None,
) -> None:
    status = out.get("status")
    summary = out.get("summary") or []
    if status == "expired":
        text = build_promo_summary_ko("expired", moment=moment, summary=summary)
        out["notice"] = _notify_once(sent_path, "expired_notified", text, notifier)
    elif status == "missing_image":
        text = build_promo_summary_ko(
            "missing_image", moment=moment, missing=list(out.get("missing") or [])
        )
        out["notice"] = _notify_once(sent_path, "missing_image_notified", text, notifier)
    elif status in ("sent", "partial", "already_sent", "blocked"):
        # [변경사유]: 모든 방이 최종 상태(완료·확인 필요·횟수 초과)가 되었을 때만 한 번 알린다. 재시도 중에는 조용히 둔다.
        if any(item["state"] in (ROOM_RETRY, ROOM_NEW) for item in summary):
            return
        if not any(item["attempts"] > 0 for item in summary):
            return
        text = build_promo_summary_ko("final", moment=moment, summary=summary)
        out["notice"] = _notify_once(sent_path, "notified", text, notifier)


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
    ui_lock: Callable[[], AbstractContextManager[Any]] | None = None,
    notifier: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    moment = now or datetime.now()
    day = WEEKDAY_NAMES[moment.weekday()]
    campaign_path = weekly_campaign_file(campaign_dir, moment)
    sent_path = weekly_sent_path(campaign_dir, moment)
    base = {
        "campaign": str(campaign_path),
        "weekday": day,
        "date": moment.date().isoformat(),
    }

    # [변경사유]: 쉬는 요일은 오류가 아니라 정상 종료로 둔다(10분 반복 실행에서 오류 기록이 쌓이지 않게).
    # 파일명 오타는 `promo-weekly --check` 로 요일별 파일 유무를 확인한다.
    if not campaign_path.is_file():
        log.warning("promo weekly no campaign file day=%s path=%s", day, campaign_path)
        return {"ok": True, "status": "no_campaign", "rooms": [], **base}

    try:
        scheduled, enabled = _read_top(campaign_path)
        if not enabled:
            log.info("promo weekly disabled day=%s", day)
            return {
                "ok": True,
                "status": "disabled",
                "rooms": [],
                "send_time": scheduled.isoformat(timespec="minutes") if scheduled else None,
                **base,
            }
        due = scheduled is None or moment.time() >= scheduled

        if not due and not dry_run:
            return {
                "ok": True,
                "status": "not_due",
                "send_time": scheduled.isoformat(timespec="minutes") if scheduled else None,
                "rooms": [],
                **base,
            }

        deadline = (
            datetime.combine(moment.date(), scheduled) + GIVE_UP_AFTER if scheduled else None
        )
        if force and not dry_run:
            # 수동 재발송은 결과 알림도 다시 보낸다.
            update_meta(sent_path, notified=False, expired_notified=False)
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
            sent_record_path=sent_path,
            ui_lock=ui_lock,
            deadline=deadline,
        )
    except PromoCampaignError as exc:
        # [변경사유]: 설정 오류(YAML 문법 등)는 실행해 봐야 알던 문제 — 하루 한 번 관리자에게 알린다.
        if not dry_run:
            _notify_once(
                sent_path,
                "config_error_notified",
                build_promo_summary_ko("config_error", moment=moment, detail=str(exc)),
                notifier,
            )
        raise
    out.update(base)
    out["send_time"] = scheduled.isoformat(timespec="minutes") if scheduled else None
    if dry_run:
        out["due"] = due
        return out
    _maybe_notify_result(out, sent_path, moment, notifier)
    if out.get("status") not in ("already_sent", "busy"):
        _write_last_run(campaign_dir, out)
    return out


def notify_dated_promo_result(
    campaign_path: Path,
    out: dict[str, Any],
    *,
    moment: datetime | None = None,
    notifier: Callable[[str], dict[str, Any]] | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> None:
    """
    일별 캠페인(`promo --campaign`)의 결과를 요일별 홍보와 같은 기준으로 관리자 방에 알린다.
    [변경사유]: 일별 홍보는 전송 기록만 남기고 관리자 방에 결과를 보내지 않았다.
    기록은 캠페인 옆 `<파일명>.sent.json`의 meta에 남겨 같은 캠페인 결과를 한 번만 알린다.
    """
    if dry_run or notifier is None:
        return
    sent_path = campaign_path.with_name(campaign_path.name + ".sent.json")
    if force:
        # [변경사유]: 수동 재발송은 요일별 홍보와 같이 결과 알림도 다시 보낸다.
        update_meta(sent_path, notified=False, expired_notified=False)
    _maybe_notify_result(out, sent_path, moment or datetime.now(), notifier)


def notify_dated_promo_config_error(
    campaign_path: Path,
    detail: str,
    *,
    moment: datetime | None = None,
    notifier: Callable[[str], dict[str, Any]] | None = None,
    dry_run: bool = False,
) -> None:
    """
    일별 캠페인 설정 오류를 관리자 방에 한 번 알린다.
    [변경사유]: 요일별 홍보는 설정 오류를 알리므로 일별 홍보도 같게 맞춘다.
    """
    if dry_run or notifier is None:
        return
    sent_path = campaign_path.with_name(campaign_path.name + ".sent.json")
    _notify_once(
        sent_path,
        "config_error_notified",
        build_promo_summary_ko(
            "config_error", moment=moment or datetime.now(), detail=detail
        ),
        notifier,
    )


def check_weekly_campaigns(
    campaign_dir: Path,
    room_specs: list[RoomSpec],
) -> list[dict[str, Any]]:
    """
    Mon~Sun 요일 파일을 한 번에 검사한다(카톡·전송 없음).
    [변경사유]: 방 목록이 요일 파일마다 복사돼 있어 빠진 방·문법 오류·없는 이미지를 한눈에 보기 위함.
    """
    rows: list[dict[str, Any]] = []
    for day in WEEKDAY_NAMES:
        path = campaign_dir.resolve() / f"{day}.yaml"
        row: dict[str, Any] = {
            "day": day,
            "file": path.name,
            "exists": path.is_file(),
            "enabled": True,
            "send_time": None,
            "rooms_on": [],
            "rooms_off": [],
            "errors": [],
        }
        rows.append(row)
        if not row["exists"]:
            row["note"] = "파일 없음 (이 요일은 홍보 안 함)"
            continue
        try:
            scheduled, enabled = _read_top(path)
            row["send_time"] = scheduled.isoformat(timespec="minutes") if scheduled else None
            row["enabled"] = enabled
            if not enabled:
                row["note"] = "enabled: false (휴무)"
                continue
            campaign = load_campaign(path)
            row["rooms_on"] = [room.id for room in campaign.rooms if room.enabled]
            row["rooms_off"] = [room.id for room in campaign.rooms if not room.enabled]
            plans = build_plans(campaign, room_specs)
            for item in missing_image_files(plans):
                row["errors"].append(f"이미지 없음: {item.split(':', 2)[-1]}")
        except PromoCampaignError as exc:
            row["errors"].append(str(exc))
    return rows
