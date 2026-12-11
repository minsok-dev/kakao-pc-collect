# [변경사유]: 서랍 유지(배치 간 재사용)·저장 결과 팝업 닫기·HOME 복귀·최소 5칸 단위 테스트
"""서랍 유지 및 재사용 동작 테스트."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from kakao_pc_collect import drawer, pipeline
from kakao_pc_collect.config import CoordConfig, RoomSpec, Settings


def test_select_photo_batch_uses_home_and_reuse_clicks(monkeypatch) -> None:
    clicks: list[tuple[str, tuple[int, int]]] = []
    keys: list[str] = []
    fronts: list[int] = []

    monkeypatch.setattr(drawer.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        drawer,
        "bring_to_front",
        lambda hwnd: fronts.append(hwnd) or True,
    )
    monkeypatch.setattr(
        drawer,
        "click_client",
        lambda _hwnd, xy, *, dry_run=False, label="": clicks.append((label, xy)),
    )
    monkeypatch.setattr(drawer, "_send", lambda k: keys.append(k))

    coords = CoordConfig(
        first_photo=(345, 332),
        select_count=5,
        preload_arrow_presses=6,
        arrow_mode="right",
    )

    # 1) 첫 배치: reuse_drawer=False → first_photo 1회 + HOME
    drawer.select_photo_batch(
        100, coords, skip_tiles=0, select_count=5, reuse_drawer=False
    )
    assert fronts == []
    assert clicks == [("first_photo", (345, 332))]
    assert keys.count("{HOME}") == 2
    assert keys.count("+{RIGHT}") == 4

    # 2) 다음 배치: reuse_drawer=True → 전경 복구 + (y+45) alt 클릭 + first_photo 클릭 + HOME
    clicks.clear()
    keys.clear()
    fronts.clear()
    drawer.select_photo_batch(
        100, coords, skip_tiles=5, select_count=5, reuse_drawer=True
    )
    assert fronts == [100]
    assert clicks == [
        ("first_photo_alt", (345, 377)),
        ("first_photo", (345, 332)),
    ]
    assert keys.count("{HOME}") == 3
    assert keys.count("+{RIGHT}") == 4


def test_collect_room_reuses_open_drawer_across_batches(
    tmp_path: Path, monkeypatch
) -> None:
    raw_root = tmp_path / "raw"
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    room = RoomSpec(id="test_room", search="테스트방", select_count=5)
    settings = Settings(
        project_root=tmp_path,
        kakao_import_root=tmp_path,
        download_dir=dl_dir,
        raw_root=raw_root,
        chats_dir=raw_root / "chats",
        photos_dir=raw_root / "photos",
        rooms=[room],
        coords=CoordConfig(select_count=50),
        data_dir=tmp_path / "data",
        watermark_path=tmp_path / "data" / "watermarks.json",
    )
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)

    open_calls: list[int] = []
    reuse_flags: list[bool] = []
    dismiss_calls: int = 0
    close_calls: int = 0

    monkeypatch.setattr(pipeline, "open_room_by_search", lambda *a, **kw: MagicMock())
    monkeypatch.setattr(pipeline, "hwnd_of", lambda _w: 111)
    monkeypatch.setattr(pipeline, "focus_window", lambda _w: None)
    monkeypatch.setattr(pipeline, "load_watermarks", lambda _p: {"test_room": "20261201_000000000"})
    monkeypatch.setattr(pipeline, "save_watermarks", lambda _p, _m: None)
    monkeypatch.setattr(pipeline, "open_drawer", lambda *a, **kw: open_calls.append(1) or 222)
    monkeypatch.setattr(pipeline, "is_drawer_open", lambda hwnd: hwnd == 222)
    monkeypatch.setattr(
        pipeline,
        "select_photo_batch",
        lambda *a, **kw: reuse_flags.append(bool(kw.get("reuse_drawer"))),
    )
    monkeypatch.setattr(pipeline, "snapshot_names", lambda _d: set())
    monkeypatch.setattr(pipeline, "snapshot_mtimes", lambda _d: {})
    monkeypatch.setattr(pipeline, "click_download", lambda *a, **kw: None)

    batches = [
        ["KakaoTalk_20261210_010000000.jpg"],  # 워터마크보다 최신 → 계속
        ["KakaoTalk_20261201_000000000.jpg"],  # 워터마크 도달 → 중단
    ]
    batch_iter = iter(batches)
    monkeypatch.setattr(
        pipeline, "wait_for_new_files", lambda *a, **kw: next(batch_iter)
    )
    monkeypatch.setattr(
        pipeline,
        "copy_new_images",
        lambda *, download_dir, photos_dir, names: list(names),
    )

    def _dismiss(*, dry_run: bool = False) -> None:
        nonlocal dismiss_calls
        dismiss_calls += 1

    def _close() -> None:
        nonlocal close_calls
        close_calls += 1

    monkeypatch.setattr(pipeline, "dismiss_save_result_popup", _dismiss)
    monkeypatch.setattr(pipeline, "_close_drawer", _close)

    summary = pipeline.collect_room(
        settings, room, chats=False, photos=True, max_photo_batches=5
    )

    assert summary["photo_batches"] == 2
    assert summary["stop_reason"] == "reached_watermark"
    # 서랍은 첫 배치에서만 1회 열고 2번째 배치는 재사용
    assert len(open_calls) == 1
    assert reuse_flags == [False, True]
    # 1번째 배치 후 팝업만 닫기 1회, 전체 종료 시 서랍 닫기 1회
    assert dismiss_calls == 1
    assert close_calls == 1


def test_collect_room_reopens_drawer_if_closed_unexpectedly(
    tmp_path: Path, monkeypatch
) -> None:
    raw_root = tmp_path / "raw"
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    room = RoomSpec(id="test_room", search="테스트방", select_count=5)
    settings = Settings(
        project_root=tmp_path,
        kakao_import_root=tmp_path,
        download_dir=dl_dir,
        raw_root=raw_root,
        chats_dir=raw_root / "chats",
        photos_dir=raw_root / "photos",
        rooms=[room],
        coords=CoordConfig(select_count=50),
        data_dir=tmp_path / "data",
        watermark_path=tmp_path / "data" / "watermarks.json",
    )
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)

    open_calls: list[int] = []
    reuse_flags: list[bool] = []

    monkeypatch.setattr(pipeline, "open_room_by_search", lambda *a, **kw: MagicMock())
    monkeypatch.setattr(pipeline, "hwnd_of", lambda _w: 111)
    monkeypatch.setattr(pipeline, "focus_window", lambda _w: None)
    monkeypatch.setattr(pipeline, "load_watermarks", lambda _p: {"test_room": "20261201_000000000"})
    monkeypatch.setattr(pipeline, "save_watermarks", lambda _p, _m: None)
    monkeypatch.setattr(pipeline, "open_drawer", lambda *a, **kw: open_calls.append(1) or 222)
    # 2번째 배치 시작 시 서랍이 닫힌 상태 시뮬레이션
    monkeypatch.setattr(pipeline, "is_drawer_open", lambda _hwnd: False)
    monkeypatch.setattr(
        pipeline,
        "select_photo_batch",
        lambda *a, **kw: reuse_flags.append(bool(kw.get("reuse_drawer"))),
    )
    monkeypatch.setattr(pipeline, "snapshot_names", lambda _d: set())
    monkeypatch.setattr(pipeline, "snapshot_mtimes", lambda _d: {})
    monkeypatch.setattr(pipeline, "click_download", lambda *a, **kw: None)

    batches = [
        ["KakaoTalk_20261210_010000000.jpg"],
        ["KakaoTalk_20261201_000000000.jpg"],
    ]
    batch_iter = iter(batches)
    monkeypatch.setattr(
        pipeline, "wait_for_new_files", lambda *a, **kw: next(batch_iter)
    )
    monkeypatch.setattr(
        pipeline,
        "copy_new_images",
        lambda *, download_dir, photos_dir, names: list(names),
    )
    monkeypatch.setattr(pipeline, "dismiss_save_result_popup", lambda *, dry_run=False: None)
    monkeypatch.setattr(pipeline, "_close_drawer", lambda: None)

    summary = pipeline.collect_room(
        settings, room, chats=False, photos=True, max_photo_batches=5
    )

    assert summary["photo_batches"] == 2
    assert len(open_calls) == 2
    assert reuse_flags == [False, False]


def test_run_cmd_logged_writes_to_file_only_on_success(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """[변경사유]: log_path 지정 시 정상 출력은 파일에만 기록하고 stderr 를 막지 않음."""
    captured_timeout: list[int | None] = []

    class _FakeProc:
        returncode = 0
        stdout = "line1\nline2\n"

    def _fake_run(cmd, **kwargs):
        captured_timeout.append(kwargs.get("timeout"))
        return _FakeProc()

    monkeypatch.setattr(pipeline.subprocess, "run", _fake_run)
    log_path = tmp_path / "import-chain.log"

    pipeline._run_cmd_logged(["echo", "hi"], cwd=tmp_path, log_path=log_path)

    assert captured_timeout == [pipeline.IMPORT_CMD_TIMEOUT_SEC]
    assert "line1\nline2\n" in log_path.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""


def test_timeout_for_import_cmd_per_step() -> None:
    """[변경사유]: 단계별 소요시간 차이에 따른 타임아웃 배분 검증."""
    assert pipeline._timeout_for_import_cmd("run") == 3600
    assert pipeline._timeout_for_import_cmd("poster-classify") == 2700
    assert pipeline._timeout_for_import_cmd("similar-detect") == 2700
    assert pipeline._timeout_for_import_cmd("upload") == 5400
    assert pipeline._timeout_for_import_cmd("unknown") == pipeline.IMPORT_CMD_TIMEOUT_SEC
