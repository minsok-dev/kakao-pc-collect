# [변경사유]: cleanup tombstone 이 수집 skip 이름에 포함되는지
"""_existing_photo_names includes media_tombstone.jsonl names."""

from __future__ import annotations

import json
from pathlib import Path

from kakao_pc_collect.pipeline import _existing_photo_names
from kakao_pc_collect.tombstone import names_in_tombstone


def test_names_in_tombstone(tmp_path: Path) -> None:
    room = tmp_path / "room"
    room.mkdir()
    path = room / "media_tombstone.jsonl"
    path.write_text(
        json.dumps(
            {
                "name": "KakaoTalk_20260101_120000001.png",
                "stem": "20260101_120000001",
                "bucket": "photos",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    assert "KakaoTalk_20260101_120000001.png" in names_in_tombstone(room)


def test_existing_photo_names_includes_tombstone(tmp_path: Path) -> None:
    room = tmp_path / "room"
    photos = room / "photos"
    photos.mkdir(parents=True)
    (room / "media_tombstone.jsonl").write_text(
        '{"name":"KakaoTalk_20260101_120000001.png","bucket":"non_posters"}\n',
        encoding="utf-8",
    )
    names = _existing_photo_names(photos)
    assert "KakaoTalk_20260101_120000001.png" in names
