# [변경사유]: 친구/채팅 탭 좌표·side_tab 분기 단위 테스트
"""ensure_side_tab / open_room side_tab / coords 로드."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from kakao_pc_collect.config import CoordConfig, load_coords
from kakao_pc_collect.uia_kakao import ensure_side_tab


def test_load_coords_friends_chats_tabs(tmp_path: Path) -> None:
    p = tmp_path / "coords.yaml"
    p.write_text(
        "friends_tab: [31, 59]\nchats_tab: [33, 119]\n",
        encoding="utf-8",
    )
    cfg = load_coords(p)
    assert cfg.friends_tab == (31, 59)
    assert cfg.chats_tab == (33, 119)


def test_load_coords_friends_first_search_result(tmp_path: Path) -> None:
    p = tmp_path / "coords.yaml"
    p.write_text(
        "friends_first_search_result: [215, 220]\n",
        encoding="utf-8",
    )
    cfg = load_coords(p)
    assert cfg.friends_first_search_result == (215, 220)


def test_load_coords_friends_first_optional(tmp_path: Path) -> None:
    p = tmp_path / "coords.yaml"
    p.write_text("first_search_result: [215, 168]\n", encoding="utf-8")
    cfg = load_coords(p)
    assert cfg.friends_first_search_result is None


def test_load_coords_friends_search_icon(tmp_path: Path) -> None:
    p = tmp_path / "coords.yaml"
    p.write_text(
        "search_icon: [329, 56]\nfriends_search_icon: [360, 56]\n",
        encoding="utf-8",
    )
    cfg = load_coords(p)
    assert cfg.search_icon == (329, 56)
    assert cfg.friends_search_icon == (360, 56)


def test_load_coords_friends_search_icon_optional(tmp_path: Path) -> None:
    p = tmp_path / "coords.yaml"
    p.write_text("search_icon: [329, 56]\n", encoding="utf-8")
    cfg = load_coords(p)
    assert cfg.friends_search_icon is None


def test_resolve_search_icon_friends_uses_dedicated() -> None:
    from kakao_pc_collect.uia_kakao import resolve_search_icon_xy

    coords = CoordConfig(
        search_icon=(329, 56),
        friends_search_icon=(360, 56),
    )
    xy, label = resolve_search_icon_xy(coords, "friends")
    assert xy == (360, 56)
    assert label == "friends_search_icon"


def test_resolve_search_icon_chats_uses_search_icon() -> None:
    from kakao_pc_collect.uia_kakao import resolve_search_icon_xy

    coords = CoordConfig(
        search_icon=(329, 56),
        friends_search_icon=(360, 56),
    )
    xy, label = resolve_search_icon_xy(coords, "chats")
    assert xy == (329, 56)
    assert label == "search_icon"


def test_resolve_search_icon_friends_fallback() -> None:
    from kakao_pc_collect.uia_kakao import resolve_search_icon_xy

    coords = CoordConfig(search_icon=(329, 56), friends_search_icon=None)
    xy, label = resolve_search_icon_xy(coords, "friends")
    assert xy == (329, 56)
    assert label == "friends_search_icon"


def test_edit_rect_is_search_row_requires_header_field() -> None:
    from kakao_pc_collect.uia_kakao import edit_rect_is_search_row

    # 검색 입력줄 — 돋보기(x=367) 쪽까지 닿는 넓은 칸
    assert edit_rect_is_search_row(40, 90, 400, 122, (213, 106)) is True
    # 2026-10-08 실측: 프로필 이름 DanceInfo. 가로 187·오른쪽 311 이라 검색줄이 아님
    assert edit_rect_is_search_row(124, 95, 311, 118, (213, 106)) is False
    # 친구 목록의 다른 Edit — 검색줄이 아님
    assert edit_rect_is_search_row(20, 400, 200, 430, (213, 106)) is False
    # 창 전체처럼 높은 컨트롤은 검색 입력줄이 아님
    assert edit_rect_is_search_row(0, 0, 441, 1032, (213, 106)) is False


def test_ensure_search_bar_open_clicks_friends_icon() -> None:
    from kakao_pc_collect.uia_kakao import ensure_search_bar_open

    coords = CoordConfig(
        search_icon=(329, 56),
        friends_search_icon=(360, 56),
        main_search=(213, 106),
    )
    win = MagicMock()
    with (
        patch(
            "kakao_pc_collect.uia_kakao.search_row_edit_open",
            side_effect=[False, True],
        ),
        patch("kakao_pc_collect.win_click.click_client") as click,
    ):
        ensure_search_bar_open(win, 1, coords, side_tab="friends")
    click.assert_called_once()
    args, kwargs = click.call_args
    assert args[1] == (360, 56)
    assert kwargs.get("label") == "friends_search_icon"


def test_ensure_search_bar_open_friends_continues_when_edit_unchanged() -> None:
    """돋보기 뒤에도 프로필 Edit 만 있으면 예외 없이 붙여넣기 단계로 넘긴다."""
    from kakao_pc_collect.uia_kakao import ensure_search_bar_open

    coords = CoordConfig(
        friends_search_icon=(367, 57),
        main_search=(213, 106),
    )
    win = MagicMock()
    clock = {"t": 0.0}

    def _now() -> float:
        clock["t"] += 1.0
        return clock["t"]

    with (
        patch(
            "kakao_pc_collect.uia_kakao.search_row_edit_open",
            return_value=False,
        ),
        patch("kakao_pc_collect.win_click.click_client") as click,
        patch("kakao_pc_collect.uia_kakao.time.sleep"),
        patch("kakao_pc_collect.uia_kakao.time.time", side_effect=_now),
    ):
        ensure_search_bar_open(win, 1, coords, side_tab="friends")
    click.assert_called_once()
    assert click.call_args.kwargs.get("label") == "friends_search_icon"


def test_ensure_side_tab_clicks_friends() -> None:
    coords = CoordConfig(friends_tab=(33, 56), chats_tab=(30, 118))
    with patch("kakao_pc_collect.win_click.click_client") as click:
        ensure_side_tab(1, coords, "friends")
    click.assert_called_once()
    args, kwargs = click.call_args
    assert args[1] == (33, 56)
    assert kwargs.get("label") == "friends_tab"


def test_ensure_side_tab_clicks_chats() -> None:
    coords = CoordConfig(friends_tab=(33, 56), chats_tab=(30, 118))
    with patch("kakao_pc_collect.win_click.click_client") as click:
        ensure_side_tab(1, coords, "chats")
    args, _kwargs = click.call_args
    assert args[1] == (30, 118)


def test_ensure_side_tab_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        ensure_side_tab(1, CoordConfig(), "settings")


def test_send_admin_summary_uses_friends_tab_and_restores_chats() -> None:
    from kakao_pc_collect.admin_notify import send_admin_summary

    coords = MagicMock()
    fake_win = MagicMock()
    with (
        patch(
            "kakao_pc_collect.admin_notify.open_room_by_search",
            return_value=fake_win,
        ) as open_room,
        patch("kakao_pc_collect.admin_notify.hwnd_of", return_value=42),
        patch(
            "kakao_pc_collect.admin_notify.window_title",
            return_value="댄스인포관리자",
        ),
        patch(
            "kakao_pc_collect.admin_notify.title_is_room_match",
            return_value=True,
        ),
        patch("kakao_pc_collect.admin_notify.focus_window"),
        patch("kakao_pc_collect.admin_notify.click_client"),
        # [변경사유]: 붙여넣기 전 입력칸 비우기가 추가되어 실제 키 입력이 나가지 않게 막는다.
        patch(
            "kakao_pc_collect.admin_notify.clear_input_if_foreground",
            return_value=True,
        ),
        patch(
            "kakao_pc_collect.admin_notify.paste_into_hwnd",
            return_value=True,
        ),
        patch("kakao_pc_collect.admin_notify._press_enter"),
        patch(
            "kakao_pc_collect.admin_notify.ensure_chats_tab_on_main"
        ) as restore,
        patch(
            "kakao_pc_collect.admin_notify._message_input_xy",
            return_value=(100, 900),
        ),
    ):
        out = send_admin_summary(
            search="댄스인포관리자",
            text="요약",
            coords=coords,
            dry_run=False,
        )
    assert out["ok"] is True
    assert open_room.call_args.kwargs.get("side_tab") == "friends"
    restore.assert_called_once_with(coords)
