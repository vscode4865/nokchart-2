# -*- coding: utf-8 -*-
"""assets/js/config.js 와 collector.env / 환경변수를 함께 로드하는 설정 모듈.

웹(config.js)과 Python 수집·분석기가 동일한 채널 ID, 인원수 스위치,
반응 단어 패턴을 단일 소스(assets/js/config.js)에서 공유하도록 합니다.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_JS = ROOT_DIR / "assets" / "js" / "config.js"
DEFAULT_ENV_FILE = ROOT_DIR / "collector.env"


def _strip_js_comments(src: str) -> str:
    """문자열 리터럴 안의 //, /* 를 보존하면서 JS 주석만 제거합니다."""
    out: list[str] = []
    i = 0
    n = len(src)
    in_str: str | None = None
    escaped = False

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue

        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue

        if ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
            continue

        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i += 2
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _quote_unquoted_keys(src: str) -> str:
    """문자열 바깥에 있는 JS 객체 키(identifier:)를 JSON 쌍따옴표 키로 변환합니다."""
    out: list[str] = []
    i = 0
    n = len(src)
    in_str: str | None = None
    escaped = False

    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue

        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue

        if ch.isalpha() or ch in ("_", "$"):
            start = i
            while i < n and (src[i].isalnum() or src[i] in ("_", "$")):
                i += 1
            ident = src[start:i]
            j = i
            while j < n and src[j] in (" ", "\t", "\r", "\n"):
                j += 1
            if j < n and src[j] == ":":
                out.append(f'"{ident}"')
            else:
                out.append(ident)
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _remove_trailing_commas(src: str) -> str:
    """문자열 바깥의 trailing comma(, } 또는 , ])를 제거합니다."""
    out: list[str] = []
    i = 0
    n = len(src)
    in_str: str | None = None
    escaped = False

    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue

        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue

        if ch == ",":
            j = i + 1
            while j < n and src[j] in (" ", "\t", "\r", "\n"):
                j += 1
            if j < n and src[j] in ("}", "]"):
                i += 1
                continue

        out.append(ch)
        i += 1

    return "".join(out)


def load_web_config(config_js_path: Path = DEFAULT_CONFIG_JS) -> dict[str, Any]:
    """assets/js/config.js의 window.NOKCHART_CONFIG 객체를 파싱해 반환합니다."""
    raw = config_js_path.read_text(encoding="utf-8")
    no_comments = _strip_js_comments(raw)

    match = re.search(r"window\.NOKCHART_CONFIG\s*=\s*(\{[\s\S]*\})\s*;?", no_comments)
    if not match:
        raise ValueError(f"window.NOKCHART_CONFIG 정의를 찾지 못했습니다: {config_js_path}")

    body = match.group(1)
    body = _quote_unquoted_keys(body)
    body = _remove_trailing_commas(body)
    return json.loads(body)


def load_env_file(env_path: Path = DEFAULT_ENV_FILE) -> dict[str, str]:
    """collector.env 파일의 KEY=VALUE 항목을 읽습니다(없으면 빈 dict)."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values

    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        values[key] = val
    return values


def _parse_bool(val: str | None, default: bool) -> bool:
    if val is None or val == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "y", "on")


def _parse_int(val: str | None, default: int, min_val: int = 1) -> int:
    if val is None or val == "":
        return default
    try:
        return max(min_val, int(val.strip()))
    except ValueError:
        return default


def _parse_float(val: str | None, default: float, min_val: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return max(min_val, float(val.strip()))
    except ValueError:
        return default


def _parse_quiet_hours(val: str | None) -> tuple[int, int] | None:
    """'05-12' 형식의 비방송 시간대(시, KST)를 파싱합니다."""
    if not val or not val.strip():
        return None
    m = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", val.strip())
    if not m:
        return None
    start_h, end_h = int(m.group(1)), int(m.group(2))
    if 0 <= start_h <= 23 and 0 <= end_h <= 23 and start_h != end_h:
        return (start_h, end_h)
    return None


@dataclass
class ReactionRule:
    key: str
    label: str
    patterns: list[str]
    exclude: list[str] = field(default_factory=list)


@dataclass
class CollectorSettings:
    root_dir: Path
    channel_id: str
    channel_name: str
    enable_participant_count: bool
    reactions: list[ReactionRule] = field(default_factory=list)
    idle_poll_sec: int = 180
    idle_jitter_sec: int = 15
    quiet_hours: tuple[int, int] | None = (5, 12)
    quiet_poll_sec: int = 420
    live_poll_sec: int = 10
    close_grace_sec: int = 360
    vod_lookup_delay_sec: int = 90
    auto_git_push: bool = False
    git_remote: str = "origin"
    git_branch: str = "main"
    log_dir: Path = field(default_factory=lambda: ROOT_DIR / "recordings")
    delete_raw_after_analyze: bool = False
    rebuild_local_bundle: bool = True
    # 19+ / 채팅 공백 구간 방송 종료 후 VOD 채팅 자동 보충 설정
    vod_chat_backfill_enabled: bool = True
    vod_chat_gap_sec: int = 180
    vod_chat_retry_count: int = 3
    vod_chat_retry_delay_sec: int = 180
    # 이메일(SMTP) 장애·복구 알림 설정
    alert_email_to: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # 서버 디스크 사용량 경보 기준 (GB, 0이면 비활성화)
    disk_alert_used_gb: float = 15.0


def load_settings(
    config_js_path: Path = DEFAULT_CONFIG_JS,
    env_path: Path = DEFAULT_ENV_FILE,
) -> CollectorSettings:
    """config.js + collector.env + OS 환경변수를 우선순위대로 병합합니다."""
    web_cfg = load_web_config(config_js_path)
    file_env = load_env_file(env_path)

    def get_env(key: str, default: str = "") -> str:
        if key in os.environ and os.environ[key] != "":
            return os.environ[key]
        return file_env.get(key, default)

    ch = web_cfg.get("channel", {})
    feats = web_cfg.get("features", {})

    reactions = [
        ReactionRule(
            key=str(r["key"]),
            label=str(r.get("label", r["key"])),
            patterns=[str(p) for p in r.get("patterns", []) if str(p)],
            exclude=[str(ex) for ex in r.get("exclude", []) if str(ex)],
        )
        for r in web_cfg.get("reactions", [])
        if r.get("key")
    ]

    raw_log_dir = get_env("LOG_DIR", "recordings").strip() or "recordings"
    log_dir = Path(raw_log_dir)
    if not log_dir.is_absolute():
        log_dir = ROOT_DIR / log_dir

    return CollectorSettings(
        root_dir=ROOT_DIR,
        channel_id=(get_env("CHANNEL_ID", "").strip() or str(ch.get("id", "")).strip()),
        channel_name=(get_env("CHANNEL_NAME", "").strip() or str(ch.get("name", "스트리머")).strip()),
        enable_participant_count=_parse_bool(
            get_env("ENABLE_PARTICIPANT_COUNT", ""),
            bool(feats.get("enableParticipantCount", True)),
        ),
        reactions=reactions,
        idle_poll_sec=_parse_int(get_env("IDLE_POLL_SEC", ""), 180, min_val=30),
        idle_jitter_sec=_parse_int(get_env("IDLE_JITTER_SEC", ""), 15, min_val=0),
        quiet_hours=_parse_quiet_hours(get_env("QUIET_HOURS", "05-12")),
        quiet_poll_sec=_parse_int(get_env("QUIET_POLL_SEC", ""), 420, min_val=60),
        live_poll_sec=_parse_int(get_env("LIVE_POLL_SEC", ""), 10, min_val=5),
        close_grace_sec=_parse_int(get_env("CLOSE_GRACE_SEC", ""), 360, min_val=30),
        vod_lookup_delay_sec=_parse_int(get_env("VOD_LOOKUP_DELAY_SEC", ""), 90, min_val=0),
        auto_git_push=_parse_bool(get_env("AUTO_GIT_PUSH", ""), False),
        git_remote=get_env("GIT_REMOTE", "origin").strip() or "origin",
        git_branch=get_env("GIT_BRANCH", "main").strip() or "main",
        log_dir=log_dir,
        delete_raw_after_analyze=_parse_bool(get_env("DELETE_RAW_AFTER_ANALYZE", ""), False),
        rebuild_local_bundle=_parse_bool(get_env("REBUILD_LOCAL_BUNDLE", ""), True),
        vod_chat_backfill_enabled=_parse_bool(get_env("VOD_CHAT_BACKFILL_ENABLED", ""), True),
        vod_chat_gap_sec=_parse_int(get_env("VOD_CHAT_GAP_SEC", ""), 180, min_val=60),
        vod_chat_retry_count=_parse_int(get_env("VOD_CHAT_RETRY_COUNT", ""), 3, min_val=1),
        vod_chat_retry_delay_sec=_parse_int(get_env("VOD_CHAT_RETRY_DELAY_SEC", ""), 180, min_val=10),
        alert_email_to=get_env("ALERT_EMAIL_TO", "").strip(),
        smtp_host=get_env("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com",
        smtp_port=_parse_int(get_env("SMTP_PORT", ""), 465, min_val=1),
        smtp_user=get_env("SMTP_USER", "").strip(),
        smtp_password=get_env("SMTP_PASSWORD", "").strip(),
        smtp_from=get_env("SMTP_FROM", "").strip(),
        disk_alert_used_gb=_parse_float(get_env("DISK_ALERT_USED_GB", ""), 15.0, min_val=0.0),
    )
