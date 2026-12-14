# [변경사유]: I5 — 실행 리포트 JSON + 관리자용 한 줄 요약
"""collect/upload 실행 요약 리포트."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kakao_pc_collect.logging_util import get_logger

log = get_logger(__name__)

# [변경사유]: 실행마다 덮어쓰지 않는 이력 — data/runs/<run_id>/
_UPLOAD_ARTIFACT_NAMES = ("upload-result.json", "last_upload_manifest.json")


def new_run_id() -> str:
    """초 단위 + pid — 같은 초 재실행과 구분."""
    return datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"


def run_archive_dir(data_dir: Path, run_id: str) -> Path:
    d = data_dir / "runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def copy_upload_artifacts(import_root: Path, dest_dir: Path) -> list[str]:
    """kakao-import data 의 upload 산출물을 실행 폴더에 복사."""
    copied: list[str] = []
    src_dir = import_root / "data"
    dest_dir.mkdir(parents=True, exist_ok=True)
    for name in _UPLOAD_ARTIFACT_NAMES:
        src = src_dir / name
        if not src.is_file():
            continue
        shutil.copy2(src, dest_dir / name)
        copied.append(name)
    if copied:
        log.info("run-archive upload artifacts dest=%s files=%s", dest_dir, copied)
    return copied


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _load_upload_result(import_root: Path) -> dict[str, Any] | None:
    """kakao-import data/upload-result.json 로드."""
    candidates = [
        import_root / "data" / "upload-result.json",
        import_root / "upload-result.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("upload-result read fail path=%s err=%s", path, exc)
    return None


# [변경사유]: 업로드 JSON 전체에서 "401" 을 찾으면 SHA(…34011…)가 cookie_expired 로 오인됨
# 인증 판별은 실행 오류·항목 error 문구만 본다. 성공 응답 본문(해시)은 제외.
_AUTH_ERROR_RE = re.compile(
    r"session_cookie|unauthorized|\bcookie\b|인증|로그인|(?<![0-9a-f])401(?![0-9a-f])",
    re.IGNORECASE,
)


def _upload_result_errors(upload: dict[str, Any] | None) -> list[str]:
    """업로드 요약·실패 항목의 error 문구. 성공 응답의 SHA 는 포함하지 않는다."""
    if not isinstance(upload, dict):
        return []
    found: list[str] = []
    summary = upload.get("summary") if isinstance(upload.get("summary"), dict) else {}
    for raw in (upload.get("error"), summary.get("error")):
        text = str(raw or "").strip()
        if text:
            found.append(text)
    results = upload.get("results")
    if isinstance(results, list):
        for item in results:
            if not isinstance(item, dict) or item.get("ok") is not False:
                continue
            text = str(item.get("error") or "").strip()
            if text:
                found.append(text)
    return found


def _is_auth_error_text(text: str) -> bool:
    """쿠키 미설정·HTTP 401·인증 문구만 참. 해시 한가운데의 401 은 제외."""
    return bool(text and _AUTH_ERROR_RE.search(text))


def _detect_cookie_issue(upload: dict[str, Any] | None, error: str | None) -> bool:
    """쿠키/인증 실패. 성공 건 SHA 에 401 이 있어도 쿠키 오류가 아니다."""
    texts = [str(error or "").strip(), *_upload_result_errors(upload)]
    return any(_is_auth_error_text(t) for t in texts)


def _non_cookie_upload_fail_reason(upload: dict[str, Any] | None) -> str | None:
    """쿠키가 아닌 업로드 실패 문구. 없으면 summary FAIL 건수 only 일 때 upload_http_fail."""
    reasons: list[str] = []
    for text in _upload_result_errors(upload):
        if _is_auth_error_text(text):
            continue
        compact = " ".join(text.split())
        if compact and compact not in reasons:
            reasons.append(compact)
    if reasons:
        return "; ".join(reasons)[:120]
    if not isinstance(upload, dict):
        return None
    summary = upload.get("summary") if isinstance(upload.get("summary"), dict) else upload
    try:
        fail_n = int(summary.get("FAIL", summary.get("fail", summary.get("http_fail"))) or 0)
    except (TypeError, ValueError):
        return None
    if fail_n > 0:
        return "upload_http_fail"
    return None


def build_admin_summary_ko(report: dict[str, Any]) -> str:
    """관리자 카톡용 한 줄~수 줄 요약."""
    ok = bool(report.get("ok"))
    status = "성공" if ok else "실패"
    reason = str(report.get("exit_reason") or "")
    rooms = report.get("rooms") or []
    # [변경사유]: 방 앞 5개만 보이던 제한 제거 — 전체 id + 개수 표기
    room_ids = [str(r) for r in rooms if str(r)]
    room_s = ",".join(room_ids) if room_ids else "-"
    room_n = len(room_ids)
    upload = report.get("upload") if isinstance(report.get("upload"), dict) else {}
    ocr = upload.get("ocr_queued")
    http_ok = upload.get("http_ok")
    skipped = upload.get("skipped_uploaded")
    holds = upload.get("holds") if isinstance(upload.get("holds"), dict) else {}
    hold_n = sum(int(v or 0) for v in holds.values()) if holds else 0
    collect = report.get("collect") if isinstance(report.get("collect"), dict) else {}
    copied = collect.get("copied_total")
    lines = [
        f"[카카오수집] {status}",
        f"방({room_n}): {room_s}",
    ]
    if copied is not None:
        lines.append(f"수집복사: {copied}")
    if ocr is not None or http_ok is not None:
        lines.append(
            f"업로드: OCR큐 {ocr if ocr is not None else '-'} / "
            f"HTTP OK {http_ok if http_ok is not None else '-'} / "
            f"스킵 {skipped if skipped is not None else '-'} / hold {hold_n}"
        )
    if reason and reason not in ("success",):
        lines.append(f"사유: {reason}")
    if report.get("error"):
        if reason == "import_busy_skipped":
            lines.append("다른 수집이 DB를 사용 중이라 이번 import는 건너뜀")
        lines.append(f"오류: {str(report.get('error'))[:120]}")
    lines.append(f"시각: {str(report.get('finished_at') or '')[:19]}")
    return "\n".join(lines)


def build_run_report(
    *,
    collect_results: list[dict[str, Any]],
    import_root: Path,
    room_ids: list[str] | None = None,
    run_upload: bool = False,
    import_error: str | None = None,
    started_at: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """collect + (선택) upload-result 를 합친 실행 리포트."""
    rooms = room_ids or [
        str(r.get("room_id") or "")
        for r in collect_results
        if str(r.get("room_id") or "")
    ]
    copied_total = 0
    room_errors: list[dict[str, str]] = []
    for r in collect_results:
        if r.get("error"):
            room_errors.append(
                {"room_id": str(r.get("room_id") or ""), "error": str(r.get("error"))}
            )
        copied_total += int(r.get("copied") or 0)

    upload_raw = _load_upload_result(import_root) if run_upload else None
    upload_summary = {}
    if isinstance(upload_raw, dict):
        summary = upload_raw.get("summary") if isinstance(upload_raw.get("summary"), dict) else upload_raw
        upload_summary = {
            "http_ok": summary.get("OK", summary.get("ok", summary.get("http_ok"))),
            "http_fail": summary.get("FAIL", summary.get("fail", summary.get("http_fail"))),
            "ocr_queued": summary.get("ocr_queued"),
            "by_next": summary.get("by_next"),
            "ocr_idx_present": summary.get("ocr_idx_present"),
            "skipped_uploaded": (upload_raw.get("candidate_sync") or {}).get(
                "skipped_uploaded_count"
            )
            if isinstance(upload_raw.get("candidate_sync"), dict)
            else summary.get("skipped_uploaded"),
            "holds": {
                "similar_deferred": summary.get("SIMILAR_DEFERRED_BLOCKED"),
                "file_missing": summary.get("FILE_MISSING"),
            },
            "error": summary.get("error") or upload_raw.get("error"),
        }

    cookie_bad = _detect_cookie_issue(upload_raw, import_error)
    busy = bool(import_error and str(import_error).startswith("import_busy:"))
    ok = import_error is None and not room_errors and not cookie_bad
    if cookie_bad:
        exit_reason = "cookie_expired"
        ok = False
    elif busy:
        # [변경사유]: DB 잠금은 실패가 아니라 먼저 시작한 수집이 끝날 때까지 건너뛴 것
        exit_reason = "import_busy_skipped"
        ok = False
    elif import_error:
        exit_reason = "import_or_upload_failed"
        ok = False
    elif room_errors and not collect_results:
        exit_reason = "collect_failed"
        ok = False
    elif room_errors:
        exit_reason = "partial_collect_error"
        # 일부 방만 실패해도 리포트는 남기되 ok=false
        ok = False
    else:
        # [변경사유]: 쿠키 오인이 아니면 항목 오류(MESSAGE_TOO_LONG 등)를 사유로 표시
        fail_reason = _non_cookie_upload_fail_reason(upload_raw) if run_upload else None
        if fail_reason:
            exit_reason = fail_reason
            ok = False
        else:
            exit_reason = "success"

    report: dict[str, Any] = {
        "run_id": run_id or new_run_id(),
        "started_at": started_at or _now_iso(),
        "finished_at": _now_iso(),
        "ok": ok,
        "exit_reason": exit_reason,
        "rooms": rooms,
        "collect": {
            "copied_total": copied_total,
            "room_count": len(collect_results),
            "room_errors": room_errors,
            "rooms": collect_results,
        },
        "upload": upload_summary if run_upload else None,
        "cookie": {"ok": not cookie_bad},
        "error": import_error,
    }
    report["admin_summary_ko"] = build_admin_summary_ko(report)
    return report


def write_run_report(path: Path, report: dict[str, Any]) -> Path:
    """UTF-8 JSON 저장."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("run-report written path=%s ok=%s reason=%s", path, report.get("ok"), report.get("exit_reason"))
    return path


def write_run_report_latest_and_archive(
    data_dir: Path,
    report: dict[str, Any],
    *,
    import_root: Path | None = None,
) -> Path:
    """최신 run-report.json + data/runs/<run_id>/ 이력."""
    latest = data_dir / "run-report.json"
    write_run_report(latest, report)
    run_id = str(report.get("run_id") or new_run_id())
    arch = run_archive_dir(data_dir, run_id)
    write_run_report(arch / "run-report.json", report)
    if import_root is not None:
        copy_upload_artifacts(import_root, arch)
    return arch
