# -*- coding: utf-8 -*-
"""놓친 방송을 치지직 다시보기(VOD) 채팅으로 복구(백필)하는 스크립트.

참고:
- 치지직 VOD API에는 10초별 실시간 시청자 수 기록이 없으므로 시청자 수 그래프는 0으로 표시되며,
  채팅·반응 단어·하이라이트·다시보기 타임스탬프 이동 기능은 정상 동작합니다.

사용 예시:
  python scripts/backfill_vod.py 12345678
  python scripts/backfill_vod.py https://chzzk.naver.com/video/12345678 --push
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
    video_input: str,
    enable_push: bool,
    dry_run_push: bool,
    patch_path: Path | None = None,
) -> None:
    settings = load_settings()
    video_no = extract_video_no(video_input)
    session_salt = secrets.token_hex(16)

    async with httpx.AsyncClient(follow_redirects=True) as client:
        logger.info("VOD(%s) 메타데이터 조회 중...", video_no)
        detail = await fetch_video_detail(client, video_no)

        title = str(detail.get("videoTitle") or f"다시보기 {video_no}").strip()
        category = str(detail.get("videoCategoryValue") or detail.get("videoCategory") or "카테고리 없음").strip()
        started_at = _parse_vod_start(detail)
        broadcast_id = f"{started_at.strftime('%Y-%m-%d')}_vod-{video_no}"

        logger.info("VOD 채팅 수집 시작: [%s] %s (%s)", broadcast_id, title, category)

        def on_progress(page: int, total: int) -> None:
            logger.info("채팅 수집 진행 중... (%d페이지, 누적 %d건)", page, total)

        emote_urls: dict[str, str] = {}
        raw_chats = await fetch_vod_chats(
            client=client,
            video_no=video_no,
            session_salt=session_salt,
            enable_participant_count=settings.enable_participant_count,
            progress_cb=on_progress,
            emote_urls_out=emote_urls,
        )

    logger.info("총 %d건의 다시보기 채팅 수집 완료 (이모지 URL %d종 확보). 원시 로그 저장 및 차트 생성 중...", len(raw_chats), len(emote_urls))

    # 나중에 규칙이 바뀌어도 치지직 재접속 없이 analyze_recording.py --all 로 재집계할 수 있도록 원시 로그 캐싱
    session_dir = settings.log_dir / broadcast_id
    session_dir.mkdir(parents=True, exist_ok=True)
    started_ms = int(started_at.timestamp() * 1000)
    source_note = "다시보기(VOD) 채팅으로 복구된 기록입니다. 치지직 VOD에는 10초별 실시간 시청자 수 기록이 포함되지 않습니다."
    session_info = {
        "broadcastId": broadcast_id,
        "channelId": settings.channel_id,
        "channelName": settings.channel_name,
        "startedAt": started_at.isoformat(timespec="seconds"),
        "startedAtMs": started_ms,
        "title": title,
        "category": category,
        "source": "vod_backfill",
        "videoNo": video_no,
        "sourceNote": source_note,
    }
    (session_dir / "session.json").write_text(
        json.dumps(session_info, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (session_dir / "chat.jsonl").open("w", encoding="utf-8") as fh:
        for c in raw_chats:
            rec = {"e": round(c["offsetMs"] / 1000.0, 2), "t": c["text"]}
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
    parser.add_argument("video", help="치지직 다시보기 번호 또는 URL (예: 12345678 또는 https://chzzk.naver.com/video/12345678)")
    parser.add_argument("--patch", type=Path, default=None, help="시청자 수/구간 수동 보정 JSON 파일 경로 (예: patch.json)")
    parser.add_argument("--push", action="store_true", help="변환 후 GitHub에 자동 커밋/푸시")
    parser.add_argument("--dry-run-push", action="store_true", help="실제 git push 없이 대상만 확인")
    args = parser.parse_args()

    asyncio.run(run_backfill(args.video, args.push, args.dry_run_push, patch_path=args.patch))


if __name__ == "__main__":
    main()
