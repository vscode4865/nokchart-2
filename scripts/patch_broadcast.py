# -*- coding: utf-8 -*-
"""이미 생성된 방송 JSON(data/broadcasts/<id>.json)에 수동 보정(patch.json)을 적용합니다.

사용 예시:
  python scripts/patch_broadcast.py 2026-12-20_vod-16774147 patch.json
  python scripts/patch_broadcast.py data/broadcasts/2026-12-20_vod-16774147.json patch.json --push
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

from scripts.nokchart_core.analyzer import save_broadcast_and_update_catalog
from scripts.nokchart_core.config_loader import load_settings
from scripts.nokchart_core.patcher import apply_manual_patch, load_patch_file
from scripts.nokchart_core.publisher import publish_data_to_git

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("nokchart.patch")


def resolve_broadcast_path(target: str) -> Path:
    p = Path(target)
    if p.exists():
        return p
    by_rel = ROOT_DIR / target
    if by_rel.exists():
        return by_rel
    by_id = ROOT_DIR / "data" / "broadcasts" / f"{target}.json"
    if by_id.exists():
        return by_id
    raise FileNotFoundError(f"방송 JSON 파일을 찾을 수 없습니다: {target}")


def _merge_patch_dicts(base: dict, incoming: dict) -> dict:
    merged = dict(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            sub = dict(merged[k])
            sub.update(v)
            merged[k] = sub
        else:
            merged[k] = v
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description="방송 JSON에 시청자 수/구간 등 수동 보정 파일을 적용합니다.")
    parser.add_argument("broadcast", help="broadcastId (예: 2026-12-20_vod-16774147) 또는 JSON 경로")
    parser.add_argument("patch", type=Path, help="수동 보정 JSON 파일 경로 (예: patch.json)")
    parser.add_argument("--push", action="store_true", help="적용 후 GitHub에 자동 커밋/푸시")
    parser.add_argument("--dry-run-push", action="store_true", help="실제 git push 없이 대상만 확인")
    args = parser.parse_args()

    settings = load_settings()
    broadcast_path = resolve_broadcast_path(args.broadcast)
    patch_path = args.patch if args.patch.is_absolute() else (ROOT_DIR / args.patch)

    doc = json.loads(broadcast_path.read_text(encoding="utf-8"))
    patch = load_patch_file(patch_path)
    patched = apply_manual_patch(doc, patch)
    touched = save_broadcast_and_update_catalog(patched, settings)

    # 원시 녹화 폴더(recordings/<broadcastId>)가 있으면 patch.json도 자동 보관해 재분석 시 유지
    session_dir = settings.log_dir / patched["broadcastId"]
    if session_dir.exists():
        saved_patch_path = session_dir / "patch.json"
        if saved_patch_path.exists():
            try:
                existing_patch = load_patch_file(saved_patch_path)
            except Exception:
                existing_patch = {}
            merged_patch = _merge_patch_dicts(existing_patch, patch)
        else:
            merged_patch = patch
        saved_patch_path.write_text(json.dumps(merged_patch, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("재분석용 보정 파일 자동 보관 완료: %s", saved_patch_path)

    v = patched.get("summary", {}).get("viewers", {})
    logger.info(
        "보정 완료: %s | 평균 시청자 %s명 / 최고 %s명 | 제목·카테고리 구간 %d개 | 연령 변경 %d건",
        patched["broadcastId"],
        v.get("avg"),
        v.get("peak"),
        len(patched.get("segments", [])),
        len(patched.get("ageChanges", [])),
    )

    if args.push:
        publish_data_to_git(
            settings,
            touched,
            commit_message=f"data: {patched['date']} 방송 수동 보정 반영",
            dry_run=args.dry_run_push,
        )


if __name__ == "__main__":
    main()
