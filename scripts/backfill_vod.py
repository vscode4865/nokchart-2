# -*- coding: utf-8 -*-
"""놓친 방송을 치지직 다시보기(VOD) 채팅으로 복구(백필)하는 스크립트.

참고:
- 치지직 VOD API에는 10초별 실시간 시청자 수 기록이 없으므로 시청자 수 그래프는 0으로 표시되며,
  채팅·반응 단어·하이라이트·다시보기 타임스탬프 이동 기능은 정상 동작합니다.

사용 예시:
  python scripts/backfill_vod.py 12345678
  python scripts/backfill_vod.py https://chzzk.naver.com/video/12345678 --push
  # 방송 도중 끊겨 나뉜 다시보기 2개 이상을 하나의 타임라인으로 합쳐 복구
  python scripts/backfill_vod.py 16459754 16461926 --patch patch.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.nokchart_core.analyzer import (
    KST,
    analyze_recording_dir,
    save_broadcast_and_update_catalog,
)
from scripts.nokchart_core.chzzk_api import fetch_video_detail, fetch_vod_chats
from scripts.nokchart_core.config_loader import load_settings
from scripts.nokchart_core.patcher import load_patch_file
from scripts.nokchart_core.publisher import publish_data_to_git

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("nokchart.backfill")


def extract_video_no(raw: str) -> str:
    m = re.search(r"(?:video/)?(\d+)", raw.strip())
    if not m:
        raise ValueError(f"올바른 치지직 다시보기 번호 또는 URL이 아닙니다: {raw}")
    return m.group(1)


def _parse_vod_start(detail: dict) -> datetime:
    for key in ("liveOpenDate", "publishDate"):
        raw = detail.get(key)
        if not raw:
            continue
        s = str(raw).strip()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(s[:19], fmt).replace(tzinfo=KST)
            except ValueError:
                continue
    return datetime.now(KST)


async def run_backfill(
    video_inputs: list[str],
    enable_push: bool,
    dry_run_push: bool,
    patch_path: Path | None = None,
) -> None:
    settings = load_settings()
    video_nos: list[str] = []
    for raw in video_inputs:
        vno = extract_video_no(raw)
        if vno not in video_nos:
            video_nos.append(vno)

    if not video_nos:
        raise ValueError("최소 1개 이상의 다시보기 번호 또는 URL을 입력해야 합니다.")

    # 여러 조각을 합칠 때도 같은 시청자 해시를 유지해 참여 인원 중복 집계를 방지
    session_salt = secrets.token_hex(16)
    emote_urls: dict[str, str] = {}
    fetched_parts: list[dict] = []

    async with httpx.AsyncClient(follow_redirects=True) as client:
        for idx, vno in enumerate(video_nos, start=1):
            logger.info("VOD(%s) [%d/%d] 메타데이터 조회 중...", vno, idx, len(video_nos))
            detail = await fetch_video_detail(client, vno)

            part_title = str(detail.get("videoTitle") or f"다시보기 {vno}").strip()
            part_category = str(
                detail.get("videoCategoryValue") or detail.get("videoCategory") or "카테고리 없음"
            ).strip()
            part_started = _parse_vod_start(detail)
            part_duration = detail.get("duration")
            part_duration_sec = int(part_duration) if isinstance(part_duration, (int, float)) and part_duration > 0 else None
            part_chat_enabled = detail.get("videoChatEnabled")

            logger.info(
                "VOD 채팅 수집 시작 [%d/%d]: %s (%s, 시작 %s, 길이 %s초, 채팅지원=%s)",
                idx,
                len(video_nos),
                part_title,
                part_category,
                part_started.strftime("%Y-%m-%d %H:%M:%S"),
                part_duration_sec if part_duration_sec is not None else "?",
                part_chat_enabled,
            )

            def on_progress(page: int, total: int, _vno: str = vno) -> None:
                logger.info("VOD(%s) 채팅 수집 진행 중... (%d페이지, 누적 %d건)", _vno, page, total)

            part_chats = await fetch_vod_chats(
                client=client,
                video_no=vno,
                session_salt=session_salt,
                enable_participant_count=settings.enable_participant_count,
                progress_cb=on_progress,
                emote_urls_out=emote_urls,
            )
            if not part_chats:
                logger.warning(
                    "VOD(%s)에서 수집된 다시보기 채팅이 0건입니다 (치지직 videoChatEnabled=%s). "
                    "영상 길이(%s초)는 타임라인에 유지됩니다.",
                    vno,
                    part_chat_enabled,
                    part_duration_sec,
                )
            fetched_parts.append(
                {
                    "videoNo": vno,
                    "title": part_title,
                    "category": part_category,
                    "startedAt": part_started,
                    "durationSec": part_duration_sec,
                    "chatEnabled": bool(part_chat_enabled) if part_chat_enabled is not None else bool(part_chats),
                    "chats": part_chats,
                }
            )

    # 시작 시각 순으로 자동 정렬 (URL 순서를 거꾸로 입력해도 안전)
    fetched_parts.sort(key=lambda p: p["startedAt"])

    first = fetched_parts[0]
    started_at: datetime = first["startedAt"]
    primary_video_no: str = first["videoNo"]
    title: str = first["title"]
    category: str = first["category"]
    broadcast_id = f"{started_at.strftime('%Y-%m-%d')}_vod-{primary_video_no}"

    merged_chats: list[dict] = []
    vod_parts_meta: list[dict] = []
    prev_end_sec = 0

    for idx, part in enumerate(fetched_parts):
        if idx == 0:
            offset_sec = 0
        else:
            raw_offset = int(round((part["startedAt"] - started_at).total_seconds()))
            if raw_offset < prev_end_sec:
                logger.warning(
                    "VOD(%s) 시작 시각 차이(%ds)가 이전 조각 종료(%ds)보다 작아 직후(+10s)로 보정합니다.",
                    part["videoNo"],
                    raw_offset,
                    prev_end_sec,
                )
                offset_sec = prev_end_sec + 10
            else:
                offset_sec = raw_offset

        part_max_chat_sec = 0
        for c in part["chats"]:
            local_sec = max(0.0, float(c["offsetMs"]) / 1000.0)
            if local_sec > part_max_chat_sec:
                part_max_chat_sec = int(round(local_sec))
            merged_chats.append(
                {
                    "offsetSec": round(offset_sec + local_sec, 2),
                    "text": c["text"],
                    "u": c.get("u"),
                }
            )

        part_dur = part["durationSec"] or part_max_chat_sec
        prev_end_sec = max(prev_end_sec, offset_sec + part_dur)
        vod_parts_meta.append(
            {
                "videoNo": part["videoNo"],
                "startOffsetSec": offset_sec,
                "durationSec": part_dur,
                "startedAt": part["startedAt"].isoformat(timespec="seconds"),
                "chatCount": len(part["chats"]),
            }
        )

    merged_chats.sort(key=lambda c: c["offsetSec"])

    logger.info(
        "총 %d건의 다시보기 채팅 수집 완료 (조각 %d개, 이모지 URL %d종 확보). 원시 로그 저장 및 차트 생성 중...",
        len(merged_chats),
        len(fetched_parts),
        len(emote_urls),
    )

    # 나중에 규칙이 바뀌어도 치지직 재접속 없이 analyze_recording.py --all 로 재집계할 수 있도록 원시 로그 캐싱
    session_dir = settings.log_dir / broadcast_id
    session_dir.mkdir(parents=True, exist_ok=True)
    started_ms = int(started_at.timestamp() * 1000)
    if len(fetched_parts) > 1:
        part_ids_str = ", ".join(p["videoNo"] for p in fetched_parts)
        empty_chat_parts = [p["videoNo"] for p in fetched_parts if len(p["chats"]) == 0]
        source_note = (
            f"방송 중 끊김으로 나뉜 다시보기 {len(fetched_parts)}건({part_ids_str})을 "
            "하나의 타임라인으로 합쳐 복구한 기록입니다."
        )
        if empty_chat_parts:
            source_note += (
                f" (치지직 원본 다시보기 {', '.join(empty_chat_parts)}에는 다시보기 채팅이 제공되지 않아 "
                "해당 구간은 채팅 데이터가 비어 있습니다.)"
            )
    else:
        source_note = "다시보기(VOD) 채팅으로 복구된 기록입니다. 치지직 VOD에는 10초별 실시간 시청자 수 기록이 포함되지 않습니다."

    session_info = {
        "broadcastId": broadcast_id,
        "channelId": settings.channel_id,
        "channelName": settings.channel_name,
        "startedAt": started_at.isoformat(timespec="seconds"),
        "startedAtMs": started_ms,
        "durationSec": prev_end_sec,
        "title": title,
        "category": category,
        "source": "vod_backfill",
        "videoNo": primary_video_no,
        "sourceNote": source_note,
    }
    if len(vod_parts_meta) > 1:
        session_info["vodParts"] = vod_parts_meta

    (session_dir / "session.json").write_text(
        json.dumps(session_info, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (session_dir / "chat.jsonl").open("w", encoding="utf-8") as fh:
        for c in merged_chats:
            rec = {"e": c["offsetSec"], "t": c["text"]}
            if c.get("u"):
                rec["u"] = c["u"]
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    if emote_urls:
        (session_dir / "emotes.json").write_text(
            json.dumps(emote_urls, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    if patch_path is not None:
        resolved_patch = patch_path if patch_path.is_absolute() else (ROOT_DIR / patch_path)
        patch_data = load_patch_file(resolved_patch)
        (session_dir / "patch.json").write_text(
            json.dumps(patch_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("수동 보정 파일 보관 및 적용 준비 완료: %s", resolved_patch.name)

    doc = analyze_recording_dir(session_dir, settings)
    touched = save_broadcast_and_update_catalog(doc, settings, extra_emote_urls=emote_urls)
    logger.info(
        "복구 완료: %s (총 채팅 %d건, 하이라이트 %d개)",
        touched[0].name,
        doc["summary"]["chat"]["total"],
        doc["summary"]["chat"]["highlightCount"],
    )

    if enable_push:
        msg = f"data: {doc['date']} 다시보기 기록 추가 ({title[:40]})"
        publish_data_to_git(settings, touched, msg, dry_run=dry_run_push)


def main() -> None:
    parser = argparse.ArgumentParser(description="치지직 다시보기(VOD) 채팅을 녹차트 2 JSON으로 변환합니다.")
    parser.add_argument(
        "videos",
        nargs="+",
        help="치지직 다시보기 번호 또는 URL (끊긴 방송을 하나로 합칠 때는 공백으로 구분해 2개 이상 입력)",
    )
    parser.add_argument("--patch", type=Path, default=None, help="시청자 수/구간 수동 보정 JSON 파일 경로 (예: patch.json)")
    parser.add_argument("--push", action="store_true", help="변환 후 GitHub에 자동 커밋/푸시")
    parser.add_argument("--dry-run-push", action="store_true", help="실제 git push 없이 대상만 확인")
    args = parser.parse_args()

    asyncio.run(run_backfill(args.videos, args.push, args.dry_run_push, patch_path=args.patch))


if __name__ == "__main__":
    main()
