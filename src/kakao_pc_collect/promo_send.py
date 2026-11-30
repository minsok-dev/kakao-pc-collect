# [변경사유]: 홍보 캠페인을 채팅 탭 검색으로 방마다 말풍선 단위 전송. 수집·완료 알림은 호출하지 않음
"""카카오톡 PC 홍보 전송."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from kakao_pc_collect.config import RoomSpec
from kakao_pc_collect.logging_util import get_logger
from kakao_pc_collect.promo_campaign import (
    MAX_ROOM_ATTEMPTS,
    ROOM_DONE,
    STEP_DONE,
    STEP_FAILED,
    STEP_IN_PROGRESS,
    STEP_UNKNOWN,
    PromoCampaignError,
    PromoStep,
    RoomPlan,
    StepNotSent,
    build_plans,
    is_due,
    load_campaign,
    load_sent,
    mark_sent,
    missing_image_files,
    pending_plans,
    room_state,
    room_steps,
    sent_path_for,
    summarize_rooms,
)
from kakao_pc_collect.ui_lock import UiBusy

log = get_logger(__name__)

# [변경사유]: 사진 붙여넣기 직후 Enter 가 글과 한 말풍선으로 합쳐지지 않게 간격을 둔다.
IMAGE_BEFORE_ENTER_SEC = 1.0
IMAGE_AFTER_ENTER_SEC = 1.2
TEXT_BEFORE_ENTER_SEC = 0.25
TEXT_AFTER_ENTER_SEC = 0.55
# [변경사유]: 주소는 링크 미리보기가 붙는 동안 다음 붙여넣기가 입력칸을 지웠다.
URL_BEFORE_ENTER_SEC = 1.2
URL_AFTER_ENTER_SEC = 1.6
BETWEEN_ROOMS_SEC = 2.0
# [변경사유]: 카톡이 클립보드 사진을 이 창으로 열고, Enter 가 전송이다.
CLIPBOARD_IMAGE_TITLE = "클립보드 이미지 전송"


def image_enter_hwnd(
    *,
    room_hwnd: int,
    foreground_hwnd: int,
    foreground_title: str,
    dialog_hwnd: int | None,
    foreground_same_process: bool = False,
) -> int | None:
    """
    사진 붙여넣기 뒤 Enter 를 받을 창.
    제목이 있는 전송 창, 제목이 비어 있는 카톡 팝업, 아직 전경인 방 창 순이다.
    """
    if dialog_hwnd:
        return int(dialog_hwnd)
    if CLIPBOARD_IMAGE_TITLE in (foreground_title or ""):
        return int(foreground_hwnd)
    if foreground_hwnd and int(foreground_hwnd) == int(room_hwnd):
        return int(room_hwnd)
    # [변경사유]: 실측 — 클립보드 전송 창은 제목이 빈 문자열이고 카톡 프로세스다.
    title = (foreground_title or "").strip()
    if (
        foreground_same_process
        and foreground_hwnd
        and int(foreground_hwnd) != int(room_hwnd)
        and not title
    ):
        return int(foreground_hwnd)
    return None


def _same_process(hwnd_a: int, hwnd_b: int) -> bool:
    """두 창이 같은 프로세스면 카톡이 띄운 팝업으로 본다."""
    import win32process

    if not hwnd_a or not hwnd_b:
        return False
    _thread_a, pid_a = win32process.GetWindowThreadProcessId(int(hwnd_a))
    _thread_b, pid_b = win32process.GetWindowThreadProcessId(int(hwnd_b))
    return bool(pid_a) and pid_a == pid_b


def _message_input_xy(hwnd: int, coords: Any) -> tuple[int, int]:
    """메시지 입력칸. coords.message_input 이 없으면 하단 중앙."""
    from kakao_pc_collect.win_click import window_client_size

    configured = getattr(coords, "message_input", None)
    if configured and isinstance(configured, tuple) and len(configured) >= 2:
        return int(configured[0]), int(configured[1])
    width, height = window_client_size(hwnd)
    return (max(40, width // 2), max(120, height - 55))


def _focus_input(hwnd: int, coords: Any) -> None:
    from kakao_pc_collect.win_click import bring_to_front, click_client

    bring_to_front(hwnd)
    time.sleep(0.2)
    click_client(hwnd, _message_input_xy(hwnd, coords), dry_run=False, label="promo_input")
    time.sleep(0.15)


def _confirm_pasted_image(room_hwnd: int) -> None:
    """
    클립보드 이미지 전송 창이 방 창을 가리면 그 창에 Enter.
    [변경사유]: 방 hwnd 가 아니면 Enter 를 건너뛰어 전송 창이 열린 채 실패했다.
    """
    from kakao_pc_collect.win_click import (
        bring_to_front,
        find_hwnd_by_title_contains,
        foreground_hwnd,
        press_enter_if_foreground,
        window_title,
    )

    deadline = time.time() + 2.5
    last_fg = 0
    last_title = ""
    while time.time() < deadline:
        dialog = find_hwnd_by_title_contains(CLIPBOARD_IMAGE_TITLE)
        fg = int(foreground_hwnd() or 0)
        title = window_title(fg) if fg else ""
        last_fg, last_title = fg, title
        target = image_enter_hwnd(
            room_hwnd=room_hwnd,
            foreground_hwnd=fg,
            foreground_title=title,
            dialog_hwnd=int(dialog) if dialog else None,
            foreground_same_process=_same_process(fg, room_hwnd),
        )
        if target is None:
            time.sleep(0.15)
            continue
        if int(target) != fg:
            bring_to_front(int(target))
            time.sleep(0.12)
        if press_enter_if_foreground(int(target)):
            log.info(
                "promo image enter hwnd=%s title=%r",
                target,
                window_title(int(target)),
            )
            return
        time.sleep(0.15)
    log.warning(
        "promo image enter skipped fg=%s title=%r room=%s",
        last_fg,
        last_title,
        room_hwnd,
    )
    raise RuntimeError("enter_failed")


def _wait_clipboard_dialog_closed() -> None:
    """전송 창이 닫힌 뒤에 다음 문구를 붙인다. 설명 칸(50자)으로 들어가지 않게."""
    from kakao_pc_collect.win_click import find_hwnd_by_title_contains

    deadline = time.time() + 2.0
    while time.time() < deadline:
        if not find_hwnd_by_title_contains(CLIPBOARD_IMAGE_TITLE):
            return
        time.sleep(0.1)
    log.warning("promo clipboard image dialog still open")


def link_step(step: PromoStep) -> bool:
    """바로가기 말풍선. 본문에 들어 있는 주소는 여기 포함하지 않는다."""
    return step.kind == "text" and step.label in ("url", "url2")


def text_pause_seconds(step: PromoStep) -> tuple[float, float]:
    """붙여넣기 뒤 Enter 전·후 대기(초). 주소는 미리보기 때문에 더 기다린다."""
    if link_step(step):
        return URL_BEFORE_ENTER_SEC, URL_AFTER_ENTER_SEC
    return TEXT_BEFORE_ENTER_SEC, TEXT_AFTER_ENTER_SEC


def send_step_to_room(hwnd: int, step: PromoStep, coords: Any) -> None:
    """
    말풍선 하나.
    이미지는 클립보드에 붙인 뒤, 전송 창이 열리면 그 창에 Enter.
    글·URL 은 방 입력칸에 붙여넣기 후 Enter.
    """
    from kakao_pc_collect.win_click import (
        clear_input_if_foreground,
        ctrl_v_if_foreground,
        paste_into_hwnd,
        press_enter_if_foreground,
        set_clipboard_image,
    )

    # [변경사유]: Enter 를 누르기 전의 실패는 말풍선이 나가지 않았으므로 StepNotSent 로 구분한다.
    # 이 구분이 있어야 재시도가 같은 단계를 안전하게 다시 보낼 수 있다.
    try:
        _focus_input(hwnd, coords)
        # [변경사유]: 입력칸에 남은 글 뒤에 새 글이 붙어 함께 전송되는 것을 막는다.
        if not clear_input_if_foreground(hwnd):
            raise RuntimeError("input_clear_failed")
        if step.kind == "image":
            set_clipboard_image(Path(step.value))
            if not ctrl_v_if_foreground(hwnd):
                raise RuntimeError("image_paste_failed")
            time.sleep(IMAGE_BEFORE_ENTER_SEC)
            _confirm_pasted_image(hwnd)
        else:
            if not paste_into_hwnd(hwnd, step.value):
                raise RuntimeError("text_paste_failed")
            before_enter, after_enter = text_pause_seconds(step)
            time.sleep(before_enter)
            if not press_enter_if_foreground(hwnd):
                raise RuntimeError("enter_failed")
    except StepNotSent:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StepNotSent(str(exc)) from exc
    # 여기부터는 Enter 를 이미 눌렀다. 이후 예외는 나갔는지 알 수 없는 상태로 취급한다.
    if step.kind == "image":
        _wait_clipboard_dialog_closed()
    else:
        time.sleep(after_enter)
        # [변경사유]: 미리보기 로딩 중 첫 Enter 가 전송이 아니면 주소가 입력칸에 남는다.
        if link_step(step) and press_enter_if_foreground(hwnd):
            log.info("promo link enter confirm step=%s", step.label)
            time.sleep(0.35)
    if step.kind == "image":
        time.sleep(IMAGE_AFTER_ENTER_SEC)
    if step.kind == "image":
        log.info("promo sent step=%s kind=image file=%s", step.label, Path(step.value).name)
    else:
        # [변경사유]: 홍보 본문은 로그에 남기지 않는다. 길이만 남긴다.
        log.info("promo sent step=%s kind=text chars=%s", step.label, len(step.value))


def open_room_for_promo(search: str, coords: Any) -> tuple[int, str]:
    """
    채팅 탭 검색으로 방을 연다.
    창 제목에 search 가 없으면 전송하지 않는다.
    """
    from kakao_pc_collect.uia_kakao import (
        find_room_window,
        hwnd_of,
        open_room_by_search,
        title_is_room_match,
    )
    from kakao_pc_collect.win_click import window_title

    win = open_room_by_search(search, coords=coords, dry_run=False, side_tab="chats")
    hwnd = hwnd_of(win)
    title = window_title(hwnd) if hwnd else ""
    if not title_is_room_match(title, search):
        room2 = find_room_window(search, timeout=3.0)
        if room2 is not None:
            win = room2
            hwnd = hwnd_of(win)
            title = window_title(hwnd) if hwnd else ""
    if not title_is_room_match(title, search):
        log.error("promo abort title_mismatch search=%r title=%r", search, title)
        raise RuntimeError(f"title_mismatch:{title}")
    log.info("promo room open search=%r title=%r hwnd=%s", search, title, hwnd)
    return int(hwnd), title


def _step_public(step: PromoStep, *, include_text: bool) -> dict[str, Any]:
    item: dict[str, Any] = {
        "label": step.label,
        "kind": step.kind,
        "chars": len(step.value) if step.kind == "text" else 0,
    }
    if step.kind == "image":
        item["file"] = Path(step.value).name
    elif include_text:
        item["text"] = step.value
    return item


def _restore_chats_tab(coords: Any) -> None:
    """전송 후 채팅 탭. 다음 수집 검색이 친구 탭에 남지 않게."""
    from kakao_pc_collect.uia_kakao import ensure_chats_tab_on_main

    try:
        ensure_chats_tab_on_main(coords)
    except Exception:  # noqa: BLE001
        log.exception("promo ensure chats tab failed")


def _start_attempt(previous: dict | None, *, force: bool) -> dict[str, Any]:
    """이번 시도의 방 기록. force 면 처음부터, 아니면 이전 단계 진행을 이어받고 시도 횟수만 늘린다."""
    if force or not previous:
        steps: dict[str, str] = {}
        attempts = 0
    else:
        steps = room_steps(previous)
        attempts = int(previous.get("attempts") or 0)
    return {
        "ok": False,
        "state": "retry",
        "attempts": attempts + 1,
        "steps": steps,
        "at": datetime.now().isoformat(timespec="seconds"),
    }


def run_promo(
    campaign_path: Path,
    room_specs: list[RoomSpec],
    *,
    coords: Any = None,
    dry_run: bool = False,
    force: bool = False,
    ignore_schedule: bool = False,
    now: datetime | None = None,
    only_ids: set[str] | None = None,
    opener: Callable[[str], tuple[int, str]] | None = None,
    sender: Callable[[int, PromoStep], None] | None = None,
    sent_record_path: Path | None = None,
    ui_lock: Callable[[], AbstractContextManager[Any]] | None = None,
    deadline: datetime | None = None,
    max_attempts: int = MAX_ROOM_ATTEMPTS,
) -> dict[str, Any]:
    """
    예약 시각이 지났고 아직 성공하지 않은 방에만 전송.
    dry_run 은 카톡을 열지 않고 순서만 돌려준다.
    opener/sender 는 테스트용. 없으면 PC 카톡 UI 를 사용한다.

    [변경사유]: 실패한 방은 이미 나간 단계를 건너뛰고 실패한 단계부터 이어 보낸다.
    나갔는지 알 수 없는 단계(unknown/in_progress)가 있는 방은 자동 재시도하지 않고 확인을 요청한다.
    방마다 max_attempts 회까지만 시도하고, deadline 이 지나면 새로 보내지 않는다(expired).
    ui_lock 은 카톡 화면을 쓰는 동안 잡는 잠금 팩토리. 못 잡으면 busy 로 끝나고 다음 실행에 다시 시도한다.
    """
    campaign = load_campaign(campaign_path)
    moment = now or datetime.now()
    due = ignore_schedule or is_due(campaign, moment)
    plans = build_plans(campaign, room_specs, only_ids=only_ids)
    sent_path = sent_record_path or sent_path_for(campaign.path)
    sent = load_sent(sent_path)
    pending = pending_plans(plans, sent, force=force, max_attempts=max_attempts)
    out: dict[str, Any] = {
        "ok": True,
        "campaign_id": campaign.campaign_id,
        "send_at": campaign.send_at.isoformat(sep=" ") if campaign.send_at else None,
        "dry_run": dry_run,
        "force": force,
        "rooms": [],
    }
    if not due and not dry_run:
        out["status"] = "not_due"
        log.info(
            "promo not due id=%s send_at=%s now=%s",
            campaign.campaign_id,
            out["send_at"],
            moment.isoformat(sep=" "),
        )
        return out
    if not pending:
        summary = summarize_rooms(plans, sent, max_attempts)
        out["summary"] = summary
        # [변경사유]: 전부 나간 경우(already_sent)와, 남은 방이 확인 필요·횟수 초과로 막힌 경우(blocked)를 구분한다.
        if all(item["state"] == ROOM_DONE for item in summary):
            out["status"] = "already_sent"
            log.info("promo already sent id=%s file=%s", campaign.campaign_id, sent_path.name)
        else:
            out["status"] = "blocked"
            log.warning(
                "promo blocked id=%s rooms=%s",
                campaign.campaign_id,
                ",".join(f"{i['id']}:{i['state']}" for i in summary if i["state"] != ROOM_DONE),
            )
        return out

    if deadline is not None and not dry_run and not force and moment > deadline:
        out["status"] = "expired"
        out["expired_rooms"] = [plan.id for plan in pending]
        out["summary"] = summarize_rooms(plans, sent, max_attempts)
        log.warning(
            "promo expired id=%s deadline=%s now=%s rooms=%s",
            campaign.campaign_id,
            deadline.isoformat(sep=" ", timespec="minutes"),
            moment.isoformat(sep=" ", timespec="minutes"),
            ",".join(out["expired_rooms"]),
        )
        return out

    missing = missing_image_files(pending)
    if missing:
        out["ok"] = False
        out["status"] = "missing_image"
        out["missing"] = missing
        out["summary"] = summarize_rooms(plans, sent, max_attempts)
        log.error("promo missing image count=%s", len(missing))
        return out

    if dry_run:
        out["status"] = "dry_run"
        out["rooms"] = [
            {
                "id": plan.id,
                "search": plan.search,
                "ok": True,
                "steps": [_step_public(step, include_text=True) for step in plan.steps],
            }
            for plan in pending
        ]
        out["due"] = due
        log.info(
            "promo dry-run id=%s rooms=%s due=%s",
            campaign.campaign_id,
            len(pending),
            due,
        )
        return out

    use_ui = opener is None or sender is None
    if use_ui and (opener is not None or sender is not None):
        raise PromoCampaignError("opener 와 sender 는 함께 넘기거나 둘 다 비웁니다")
    open_room = opener or (lambda search: open_room_for_promo(search, coords))
    send_step = sender or (lambda hwnd, step: send_step_to_room(hwnd, step, coords))
    opened = False
    any_fail = False
    try:
        with (ui_lock() if ui_lock is not None else nullcontext()):
            try:
                for index, plan in enumerate(pending):
                    # [변경사유]: 테스트용 sender 에는 방 사이 대기를 걸지 않는다.
                    if index > 0 and use_ui:
                        time.sleep(BETWEEN_ROOMS_SEC)
                    room_out: dict[str, Any] = {
                        "id": plan.id,
                        "search": plan.search,
                        "ok": False,
                        "steps": [step.label for step in plan.steps],
                    }
                    record = _start_attempt(sent.get(plan.id), force=force)
                    mark_sent(sent_path, plan.id, record, quiet=True)
                    steps_state: dict[str, str] = record["steps"]
                    try:
                        hwnd, title = open_room(plan.search)
                        opened = True
                        room_out["title"] = title
                        for step in plan.steps:
                            if steps_state.get(step.label) == STEP_DONE:
                                room_out.setdefault("skipped_steps", []).append(step.label)
                                log.info(
                                    "promo skip done step room=%s step=%s", plan.id, step.label
                                )
                                continue
                            # [변경사유]: 보내기 직전에 기록해 두면, 도중에 프로세스가 끊겨도 확인 필요로 남는다.
                            steps_state[step.label] = STEP_IN_PROGRESS
                            mark_sent(sent_path, plan.id, record, quiet=True)
                            try:
                                send_step(hwnd, step)
                            except StepNotSent:
                                steps_state[step.label] = STEP_FAILED
                                mark_sent(sent_path, plan.id, record, quiet=True)
                                raise
                            except Exception:
                                steps_state[step.label] = STEP_UNKNOWN
                                mark_sent(sent_path, plan.id, record, quiet=True)
                                raise
                            steps_state[step.label] = STEP_DONE
                            mark_sent(sent_path, plan.id, record, quiet=True)
                        room_out["ok"] = True
                        record["ok"] = True
                        record["state"] = ROOM_DONE
                        record.pop("error", None)
                        record["at"] = datetime.now().isoformat(timespec="seconds")
                        mark_sent(sent_path, plan.id, record)
                    except Exception as exc:  # noqa: BLE001
                        any_fail = True
                        room_out["error"] = str(exc)
                        log.exception("promo room fail id=%s", plan.id)
                        record["ok"] = False
                        record["error"] = str(exc)
                        record["at"] = datetime.now().isoformat(timespec="seconds")
                        record["state"] = room_state(record, max_attempts)
                        mark_sent(sent_path, plan.id, record)
                    out["rooms"].append(room_out)
            finally:
                if use_ui and opened:
                    _restore_chats_tab(coords)
    except UiBusy as exc:
        # [변경사유]: 수집 등 다른 작업이 카톡을 쓰는 중이면 건드리지 않고 다음 실행에 다시 시도한다.
        out["status"] = "busy"
        out["busy_owner"] = exc.owner
        out["summary"] = summarize_rooms(plans, sent, max_attempts)
        log.warning("promo busy owner=%s pid=%s", exc.owner, exc.pid)
        return out
    out["ok"] = not any_fail
    out["status"] = "sent" if out["ok"] else "partial"
    out["summary"] = summarize_rooms(plans, load_sent(sent_path), max_attempts)
    log.info(
        "promo done id=%s status=%s rooms=%s",
        campaign.campaign_id,
        out["status"],
        len(out["rooms"]),
    )
    return out
