# -*- coding: utf-8 -*-
"""GitHub Pages 자동 게시용 안전한 Git 커밋·푸시 헬퍼.

data/ 아래의 생성된 JSON/카탈로그 파일만 스테이징하며,
임시 원시 로그(recordings/)나 설정 파일(collector.env)은 절대 포함하지 않습니다.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from .config_loader import CollectorSettings

logger = logging.getLogger("nokchart.publisher")


def _run_git(root_dir: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(root_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def publish_data_to_git(
    settings: CollectorSettings,
    touched_files: list[Path],
    commit_message: str,
    dry_run: bool = False,
) -> bool:
    """변경된 data/ 파일만 커밋 후 원격 저장소로 푸시합니다."""
    root = settings.root_dir
    if not (root / ".git").exists():
        logger.warning("Git 저장소가 초기화되어 있지 않아 자동 푸시를 건너뜁니다: %s", root)
        return False

    rel_paths: list[str] = []
    for p in touched_files:
        try:
            rel = p.resolve().relative_to(root.resolve())
        except ValueError:
            continue
        # data/ 하위 파일만 허용하며, 로컬 전용 local-bundle.js(.gitignore 대상)는 제외
        if not rel.parts or rel.parts[0] != "data":
            continue
        if rel.as_posix() == "data/local-bundle.js":
            continue
        rel_paths.append(rel.as_posix())

    if not rel_paths:
        logger.info("푸시할 data/ 파일이 없습니다.")
        return False

    if dry_run:
        logger.info("[DRY-RUN] git add %s && commit '%s' && push %s %s", rel_paths, commit_message, settings.git_remote, settings.git_branch)
        return True

    add_res = _run_git(root, ["add", "--", *rel_paths])
    if add_res.returncode != 0:
        logger.error("git add 실패: %s", add_res.stderr.strip())
        return False

    diff_res = _run_git(root, ["diff", "--cached", "--quiet"])
    if diff_res.returncode == 0:
        logger.info("변경된 데이터가 없어 커밋을 건너뜁니다.")
        return True

    commit_res = _run_git(root, ["commit", "-m", commit_message])
    if commit_res.returncode != 0:
        logger.error("git commit 실패: %s", commit_res.stderr.strip())
        return False

    push_res = _run_git(root, ["push", settings.git_remote, settings.git_branch])
    if push_res.returncode != 0:
        logger.error("git push 실패 (로컬 커밋은 보존됨): %s", push_res.stderr.strip())
        return False

    logger.info("GitHub 푸시 완료: %s/%s (%s)", settings.git_remote, settings.git_branch, commit_message)
    return True
