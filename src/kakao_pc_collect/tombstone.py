# [변경사유]: import cleanup media_tombstone.jsonl — 파일 없어도 재다운로드 skip
"""방별 media_tombstone.jsonl 읽기 (쓰기 SSOT 는 kakao-import)."""

from __future__ import annotations

import json
from pathlib import Path

from kakao_pc_collect.logging_util import get_logger

log = get_logger(__name__)

TOMBSTONE_NAME = "media_tombstone.jsonl"


def tombstone_path(room_dir: Path) -> Path:
    return Path(room_dir) / TOMBSTONE_NAME


def names_in_tombstone(room_dir: Path) -> set[str]:
    """canonical KakaoTalk_* 파일명 집합."""
    path = tombstone_path(room_dir)
    if not path.is_file():
        return set()
    out: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            name = str(row.get("name") or "").strip()
            if name:
                out.add(name)
    except OSError as exc:
        log.warning("tombstone read fail path=%s err=%s", path, exc)
    return out
