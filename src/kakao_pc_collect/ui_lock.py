# [변경사유]: 수집·관리자 알림·홍보가 카카오톡 창과 클립보드를 동시에 쓰지 않게 하는 공유 잠금
"""카카오톡 PC 화면 조작 잠금 (data/kakao-ui.lock)."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from kakao_pc_collect.logging_util import get_logger

log = get_logger(__name__)

LOCK_NAME = "kakao-ui.lock"
# [변경사유]: 화면 조작은 길어도 수십 분이다. 이보다 오래된 잠금은 죽은 프로세스의 PID 재사용으로 보고 푼다.
STALE_AFTER_SEC = 2 * 60 * 60
# [변경사유]: 쓰는 도중 파일을 읽어 내용이 비어 보이는 경우를 바로 stale 로 보지 않는다.
EMPTY_LOCK_GRACE_SEC = 60.0
POLL_SEC = 5.0
# 수집은 홍보가 끝나길 기다린다(수집 누락 방지). 홍보는 기다리지 않고 다음 틱에 다시 시도한다.
COLLECT_WAIT_SEC = 45 * 60
NOTIFY_WAIT_SEC = 120.0


class UiBusy(RuntimeError):
    """다른 작업이 카카오톡 화면을 쓰는 중."""

    def __init__(self, owner: str, pid: int) -> None:
        super().__init__(f"kakao ui busy owner={owner} pid={pid}")
        self.owner = owner
        self.pid = pid


def lock_path(data_dir: Path) -> Path:
    return Path(data_dir) / LOCK_NAME


def pid_alive(pid: int) -> bool:
    """
    프로세스가 살아 있으면 True.
    [변경사유]: Windows 의 os.kill(pid, 0) 은 Ctrl+C 신호라 생존 확인에 쓸 수 없어 OpenProcess 로 확인한다.
    """
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            # 접근 거부(5)는 존재하는 프로세스, 그 외(잘못된 PID 등)는 없는 프로세스
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _try_create(path: Path, owner: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    payload = {
        "pid": os.getpid(),
        "owner": owner,
        "since": datetime.now().isoformat(timespec="seconds"),
    }
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        fp.write(json.dumps(payload, ensure_ascii=False))
    return True


def _read_holder(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _file_age_sec(path: Path) -> float:
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return 0.0


def _is_stale(holder: dict, path: Path) -> bool:
    pid = int(holder.get("pid") or 0)
    if not holder:
        return _file_age_sec(path) > EMPTY_LOCK_GRACE_SEC
    if pid == os.getpid():
        return True
    if not pid_alive(pid):
        return True
    return _file_age_sec(path) > STALE_AFTER_SEC


def _release(path: Path) -> None:
    holder = _read_holder(path)
    if int(holder.get("pid") or 0) != os.getpid():
        return
    try:
        path.unlink()
        log.info("kakao ui lock released path=%s", path)
    except OSError as exc:
        log.warning("kakao ui lock release fail path=%s err=%s", path, exc)


@contextmanager
def kakao_ui_lock(
    data_dir: Path | None,
    *,
    owner: str,
    wait_sec: float = 0.0,
    enabled: bool = True,
    poll_sec: float = POLL_SEC,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[None]:
    """
    카카오톡 화면을 쓰는 동안 잡는다. wait_sec 안에 못 잡으면 UiBusy.
    data_dir 이 None 이거나 enabled=False 면 잠그지 않는다(드라이런·테스트).
    """
    if not enabled or data_dir is None:
        yield
        return
    path = lock_path(Path(data_dir))
    deadline = time.monotonic() + max(0.0, wait_sec)
    waited_logged = False
    while True:
        if _try_create(path, owner):
            break
        holder = _read_holder(path)
        if _is_stale(holder, path):
            log.info("kakao ui lock stale holder=%s path=%s", holder, path)
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise UiBusy(str(holder.get("owner") or "?"), int(holder.get("pid") or 0)) from exc
            continue
        if time.monotonic() >= deadline:
            raise UiBusy(str(holder.get("owner") or "?"), int(holder.get("pid") or 0))
        if not waited_logged:
            log.info(
                "kakao ui lock wait owner=%s holder=%s wait_sec=%s",
                owner,
                holder.get("owner"),
                wait_sec,
            )
            waited_logged = True
        sleep(poll_sec)
    log.info("kakao ui lock acquired owner=%s path=%s", owner, path)
    try:
        yield
    finally:
        _release(path)
