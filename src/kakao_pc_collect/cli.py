# [변경사유]: kakao-pc-collect CLI — run / calibrate
"""CLI."""

from __future__ import annotations

import json
import time
from pathlib import Path

import click

from kakao_pc_collect.config import load_settings
from kakao_pc_collect.logging_util import get_logger
from kakao_pc_collect.pipeline import run_collect
from kakao_pc_collect.win_click import (
    find_hwnd_by_title_contains,
    foreground_hwnd,
    print_cursor_client_offset,
    window_client_size,
)


@click.group()
@click.option("--log-level", default=None, help="DEBUG|INFO|WARNING")
@click.pass_context
def main(ctx: click.Context, log_level: str | None) -> None:
    """카카오톡 PC 하이브리드 수집 → kakao-import input/raw."""
    settings = load_settings()
    level = log_level or settings.log_level
    get_logger("kakao_pc_collect", level=level)
    ctx.ensure_object(dict)
    ctx.obj["settings"] = settings


@main.command("run")
@click.option(
    "--room",
    "rooms",
    multiple=True,
    help="방 id (rooms.yaml). 수집+import+upload E2E 한정. 생략 시 enabled 방 수집·import는 전체 raw",
)
@click.option("--chats-only", is_flag=True, help="txt 내보내기만")
@click.option("--photos-only", is_flag=True, help="서랍 사진만")
@click.option("--no-import", is_flag=True, help="수집 후 kakao-import 호출 안 함")
@click.option(
    "--with-upload",
    is_flag=True,
    help="import 체인 완료 직후 kakao-import upload --no-dry-run (similar hold 유지)",
)
@click.option("--dry-run", is_flag=True, help="클릭·키 입력 없이 경로만 확인")
@click.pass_context
def cmd_run(
    ctx: click.Context,
    rooms: tuple[str, ...],
    chats_only: bool,
    photos_only: bool,
    no_import: bool,
    with_upload: bool,
    dry_run: bool,
) -> None:
    """허용 방 수집. 기본은 upload 없음. --with-upload 또는 KAKAO_COLLECT_RUN_UPLOAD=1 이면 완료 후 upload."""
    if chats_only and photos_only:
        raise click.UsageError("--chats-only 와 --photos-only 동시 사용 불가")
    if no_import and with_upload:
        raise click.UsageError("--no-import 와 --with-upload 동시 사용 불가")
    settings = ctx.obj["settings"]
    chats = not photos_only
    photos = not chats_only
    results = run_collect(
        settings,
        room_ids=list(rooms) if rooms else None,
        chats=chats,
        photos=photos,
        dry_run=dry_run,
        run_import=False if no_import else None,
        run_upload=True if with_upload else None,
    )
    click.echo(json.dumps(results, ensure_ascii=False, indent=2))


@main.command("notify-test")
@click.option(
    "--text",
    default="[테스트] kakao-pc-collect notify-test",
    show_default=True,
    help="전송할 본문",
)
@click.option(
    "--search",
    default=None,
    help="검색 닉네임. 생략 시 KAKAO_ADMIN_NOTIFY_SEARCH",
)
@click.option("--dry-run", is_flag=True, help="실제 클릭·전송 없이 설정만 확인")
@click.pass_context
def cmd_notify_test(
    ctx: click.Context,
    text: str,
    search: str | None,
    dry_run: bool,
) -> None:
    """
    관리자 알림만 단독 테스트 (수집/upload 없음).
    친구 탭 검색 → 제목 검증 → 전송 → 채팅 탭 복귀.
    """
    from kakao_pc_collect.admin_notify import send_admin_summary

    settings = ctx.obj["settings"]
    q = (search or settings.admin_notify_search or "").strip()
    if not q:
        raise click.UsageError(
            "--search 또는 .env 의 KAKAO_ADMIN_NOTIFY_SEARCH 가 필요합니다"
        )
    out = send_admin_summary(
        search=q,
        text=text,
        coords=settings.coords,
        dry_run=dry_run,
    )
    click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    if not out.get("ok"):
        raise click.ClickException(str(out.get("error") or "notify-test failed"))


@main.command("promo")
@click.option(
    "--campaign",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="홍보 YAML. 예: data/promo/current.yaml",
)
@click.option("--dry-run", is_flag=True, help="카톡을 열지 않고 말풍선 순서만 출력")
@click.option("--force", is_flag=True, help="이미 성공한 방도 다시 전송")
@click.option("--now", "ignore_schedule", is_flag=True, help="send_at 이전이어도 지금 전송")
@click.option(
    "--room",
    "rooms",
    multiple=True,
    help="캠페인 안 이 방 id 만. 생략 시 캠페인 rooms 전체",
)
@click.pass_context
def cmd_promo(
    ctx: click.Context,
    campaign: Path,
    dry_run: bool,
    force: bool,
    ignore_schedule: bool,
    rooms: tuple[str, ...],
) -> None:
    """
    단톡 홍보. 방마다 이미지 → 문구 → 바로가기, 방에 값이 있으면 이미지2 → 문구2 → 바로가기2.
    수집·완료 알림과는 별도 실행. send_at 전엔 나가지 않고, 성공한 방은 기록 후 다시 보내지 않는다.
    """
    from kakao_pc_collect.promo_campaign import PromoCampaignError
    from kakao_pc_collect.promo_send import run_promo
    from kakao_pc_collect.promo_weekly import (
        notify_dated_promo_config_error,
        notify_dated_promo_result,
    )
    from kakao_pc_collect.ui_lock import NOTIFY_WAIT_SEC, UiBusy, kakao_ui_lock

    settings = ctx.obj["settings"]
    # [변경사유]: 일별 홍보도 요일별 홍보처럼 발송 결과를 관리자 방에 알린다.
    notify_search = (settings.admin_notify_search or "").strip()

    def _notifier(text: str) -> dict:
        from kakao_pc_collect.admin_notify import send_admin_summary

        try:
            with kakao_ui_lock(
                settings.data_dir, owner="promo-notify", wait_sec=NOTIFY_WAIT_SEC
            ):
                return send_admin_summary(
                    search=notify_search,
                    text=text,
                    coords=settings.coords,
                    dry_run=False,
                )
        except UiBusy as exc:
            return {"ok": False, "error": f"ui_busy:{exc.owner}"}

    notifier = _notifier if (notify_search and not dry_run) else None
    try:
        out = run_promo(
            campaign,
            settings.rooms,
            coords=settings.coords,
            dry_run=dry_run,
            force=force,
            ignore_schedule=ignore_schedule,
            only_ids=set(rooms) if rooms else None,
            # [변경사유]: 수집·알림과 카톡 화면을 동시에 쓰지 않게 공유 잠금을 잡는다(못 잡으면 busy).
            ui_lock=lambda: kakao_ui_lock(settings.data_dir, owner="promo", wait_sec=0),
        )
    except PromoCampaignError as exc:
        notify_dated_promo_config_error(
            campaign, str(exc), notifier=notifier, dry_run=dry_run
        )
        raise click.ClickException(str(exc)) from exc
    notify_dated_promo_result(
        campaign,
        out,
        notifier=notifier,
        force=force,
        dry_run=dry_run,
    )
    click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    if not out.get("ok"):
        raise click.ClickException(str(out.get("status") or "promo failed"))


@main.command("promo-weekly")
@click.option(
    "--campaign-dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Mon.yaml ... Sun.yaml 이 있는 폴더",
)
@click.option("--dry-run", is_flag=True, help="카카오톡에 보내지 않고 오늘 계획만 출력")
@click.option("--force", is_flag=True, help="오늘 이미 성공한 방도 다시 전송")
@click.option(
    "--check",
    "check_all",
    is_flag=True,
    help="Mon~Sun 요일 파일 전체를 검사(카톡·전송 없음). 문법 오류·방·이미지 확인",
)
@click.option(
    "--room",
    "rooms",
    multiple=True,
    help="오늘 캠페인 안의 이 방 id만 전송",
)
@click.pass_context
def cmd_promo_weekly(
    ctx: click.Context,
    campaign_dir: Path,
    dry_run: bool,
    force: bool,
    check_all: bool,
    rooms: tuple[str, ...],
) -> None:
    """오늘 요일의 캠페인을 골라 날짜별로 한 번만 전송합니다."""
    from kakao_pc_collect.promo_campaign import PromoCampaignError
    from kakao_pc_collect.promo_weekly import check_weekly_campaigns, run_weekly_promo
    from kakao_pc_collect.ui_lock import NOTIFY_WAIT_SEC, UiBusy, kakao_ui_lock

    settings = ctx.obj["settings"]
    if check_all:
        # [변경사유]: 방 목록이 요일 파일 7개에 복사돼 있어 한 번에 훑어보는 점검 명령.
        rows = check_weekly_campaigns(campaign_dir, settings.rooms)
        bad = False
        for row in rows:
            head = f"{row['day']}  {row['file']:<9}"
            if not row["exists"] or not row["enabled"]:
                click.echo(f"{head} -- {row.get('note')}")
                continue
            status = "오류" if row["errors"] else "OK"
            bad = bad or bool(row["errors"])
            off = f" / 끔: {','.join(row['rooms_off'])}" if row["rooms_off"] else ""
            click.echo(
                f"{head} {status}  발송 {row['send_time'] or '(즉시)'}  "
                f"방 {len(row['rooms_on'])}: {','.join(row['rooms_on'])}{off}"
            )
            for err in row["errors"]:
                click.echo(f"      ! {err}")
        if bad:
            raise click.ClickException("요일 파일에 오류가 있습니다")
        return

    # [변경사유]: 수집·알림과 카톡 화면을 동시에 쓰지 않게 공유 잠금을 잡고, 결과를 관리자 방에 알린다.
    notify_search = (settings.admin_notify_search or "").strip()

    def _notifier(text: str) -> dict:
        from kakao_pc_collect.admin_notify import send_admin_summary

        try:
            with kakao_ui_lock(
                settings.data_dir, owner="promo-notify", wait_sec=NOTIFY_WAIT_SEC
            ):
                return send_admin_summary(
                    search=notify_search,
                    text=text,
                    coords=settings.coords,
                    dry_run=False,
                )
        except UiBusy as exc:
            return {"ok": False, "error": f"ui_busy:{exc.owner}"}

    try:
        out = run_weekly_promo(
            campaign_dir,
            settings.rooms,
            coords=settings.coords,
            dry_run=dry_run,
            force=force,
            only_ids=set(rooms) if rooms else None,
            ui_lock=lambda: kakao_ui_lock(settings.data_dir, owner="promo-weekly", wait_sec=0),
            notifier=_notifier if (notify_search and not dry_run) else None,
        )
    except PromoCampaignError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    if not out.get("ok"):
        raise click.ClickException(str(out.get("status") or "promo-weekly failed"))


@main.command("calibrate")
@click.option(
    "--title",
    default=None,
    help="창 제목 부분 문자열 (예: 카카오톡 / 채팅방 서랍). 없으면 전경 창",
)
@click.option(
    "--watch",
    is_flag=True,
    help="0.5초마다 커서 클라이언트 오프셋 출력 (Ctrl+C 종료)",
)
def cmd_calibrate(title: str | None, watch: bool) -> None:
    """
    현재 커서의 창 클라이언트 상대 좌표를 출력.
    coords.yaml 의 hamburger / first_photo / download / search_icon /
    friends_search_icon / friends_tab / chats_tab / friends_first_search_result 에 기입.
    """
    # [변경사유]: 친구 탭 돋보기는 채팅과 X가 다름 — friends_search_icon 별도 실측.
    def _once() -> tuple[int, int]:
        hwnd = None
        if title:
            hwnd = find_hwnd_by_title_contains(title)
            if hwnd is None:
                raise click.ClickException(f"창 없음 title 포함={title!r}")
        else:
            hwnd = foreground_hwnd()
        off = print_cursor_client_offset(hwnd)
        size = window_client_size(hwnd)
        click.echo(f"client_offset={list(off)}  client_size={list(size)}")
        return off

    if watch:
        click.echo("watch mode — 목표 위에 마우스 올리고 값 확인 (Ctrl+C)")
        try:
            while True:
                _once()
                time.sleep(0.5)
        except KeyboardInterrupt:
            click.echo("stopped")
            return
    _once()


if __name__ == "__main__":
    main(prog_name="kakao-pc-collect")
