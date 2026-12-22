# -*- coding: utf-8 -*-
"""저장된 원시 녹화 폴더(recordings/<session_id>)를 다시 분석해 차트 JSON을 재생성합니다.

assets/js/config.js의 반응 단어 패턴이나 설정을 바꾼 뒤
기존 녹화 로그를 새 규칙으로 다시 집계할 때 유용합니다.

사용 예시:
  python scripts/analyze_recording.py recordings/2026-12-22_19-00-00
  python scripts/analyze_recording.py --all
  python scripts/analyze_recording.py recordings/2026-12-22_19-00-00 --video-no 1234567 --push
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.nokchart_core.analyzer import (
    analyze_recording_dir,
    save_broadcast_and_update_catalog,
)
from scripts.nokchart_core.config_loader import load_settings
from scripts.nokchart_core.publisher import publish_data_to_git

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("nokchart.analyze")


def main() -> None:
    parser = argparse.ArgumentParser(description="녹화 폴더(recordings/...)를 녹차트 2 JSON으로 재분석합니다.")
    parser.add_argument("target", nargs="?", type=Path, help="녹화 세션 폴더 경로 (예: recordings/2026-12-22_19-00-00)")
    parser.add_argument("--all", action="store_true", help="recordings 폴더 안의 모든 세션을 일괄 재분석")
    parser.add_argument("--video-no", type=str, default=None, help="다시보기 videoNo 수동 지정")
    parser.add_argument("--no-patch", action="store_true", help="세션 폴더에 보관된 patch.json 수동 보정을 무시하고 순수 재집계")
    parser.add_argument("--push", action="store_true", help="분석 후 GitHub에 자동 커밋/푸시")
    parser.add_argument("--dry-run-push", action="store_true", help="실제 git push 없이 대상만 확인")
    args = parser.parse_args()

    settings = load_settings()

    targets: list[Path] = []
    if args.all:
        if settings.log_dir.exists():
            targets = sorted(p for p in settings.log_dir.iterdir() if p.is_dir() and (p / "session.json").exists())
    elif args.target:
        targets = [args.target if args.target.is_absolute() else (ROOT_DIR / args.target)]
    else:
        parser.error("세션 폴더 경로를 지정하거나 --all 옵션을 사용하세요.")

    if not targets:
        logger.warning("분석할 녹화 폴더가 없습니다.")
        return

    all_touched: list[Path] = []
    for session_dir in targets:
        if not session_dir.exists():
            logger.error("폴더를 찾을 수 없습니다: %s", session_dir)
            continue
        extra_emotes: dict[str, str] = {}
        emotes_file = session_dir / "emotes.json"
        if emotes_file.exists():
            try:
                loaded_em = json.loads(emotes_file.read_text(encoding="utf-8"))
                if isinstance(loaded_em, dict):
                    extra_emotes = {str(k): str(v) for k, v in loaded_em.items()}
            except Exception:
                pass
        doc = analyze_recording_dir(
            session_dir,
            settings,
            video_no_override=args.video_no,
            apply_saved_patch=not args.no_patch,
        )
        touched = save_broadcast_and_update_catalog(doc, settings, extra_emote_urls=extra_emotes)
        all_touched.extend(touched)
        logger.info(
            "완료: %s | 제목=%s | 채팅=%d건 | 하이라이트=%d개",
            doc["broadcastId"],
            doc["title"],
            doc["summary"]["chat"]["total"],
            doc["summary"]["chat"]["highlightCount"],
        )

    if args.push and all_touched:
        unique_touched = list(dict.fromkeys(all_touched))
        publish_data_to_git(
            settings,
            unique_touched,
            commit_message=f"data: 방송 기록 {len(targets)}건 재분석 반영",
            dry_run=args.dry_run_push,
        )


if __name__ == "__main__":
    main()
