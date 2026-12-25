# -*- coding: utf-8 -*-
"""원시 녹화 로그(meta.jsonl, chat.jsonl) 또는 VOD 채팅을
녹차트 2 schemaVersion 2 JSON 및 catalog.json / local-bundle.js로 변환하는 분석기.
"""

from __future__ import annotations

import bisect
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config_loader import CollectorSettings, ReactionRule

KST = timezone(timedelta(hours=9))

EMOTE_BRACKET_RE = re.compile(r"\[([a-zA-Z0-9_.-]+\.(?:png|gif|webp))\]")
EMOTE_COLON_RE = re.compile(r":([a-zA-Z0-9_]+):")
TOKEN_SPLIT_RE = re.compile(r"(\[[a-zA-Z0-9_.-]+\.(?:png|gif|webp)\]|:[a-zA-Z0-9_]+:)")

STOPWORDS = {
    "ㅋㅋ", "ㅋㅋㅋ", "ㅋㅋㅋㅋ", "ㅎㅎ", "ㅇㅇ", "ㄴㄴ", "ㄱㄱ", "ㅠㅠ", "ㅜㅜ",
    "진짜", "아니", "이건", "그거", "저거", "너무", "그냥", "좀", "다", "안",
    "잘", "더", "못", "왜", "뭐", "이거", "저", "그", "이", "있음", "없음",
    "같은", "있는", "하는", "되는", "합니다", "입니다", "있어", "없는",
    "ㄴㅋㄴㅋ", "ㅎㅇㅇ", "ㅂㅂ", "녹바", "ㄴㅂ", "^^7", "ㄷㄷ", "ㄷㄷㄷ",
    "ㄲㅂ", "아", "어", "와", "오", "앗", "으", "음", "휴", "굿",
}

_REACTION_FILLERS = {
    "아", "어", "오", "와", "우", "으", "음", "흠",
    "헐", "앗", "엇", "엌", "에", "야", "잉", "네", "예",
}
_PUNCT_SPACE_RE = re.compile(r"[\s.,!~?？…·\-_'\"`()\[\]{}<>/\\|+*^=@#$%&:;]+")
_SINGLE_JAMO_RE = re.compile(r"^[ㄱ-ㅎㅏ-ㅣ]$")
_ELONGATED_BY_BASE = {
    "캬": r"캬+[ㅑㅏ아]+",
    "헉": r"허+어*억+",
    "꺼억": r"꺼+어*억+",
    "끄윽": r"끄+으*윽+",
    "엥": r"에+엥+",
    "뭣": r"뭐+어*엇+",
}


def _pattern_to_flexible_regex(pattern: str) -> str:
    """반응 단어 패턴을 반복 문자('ㅋㅋㅋ', '???', 'ㄷㄷㄷ' 등)까지 매칭하는 정규식으로 변환합니다."""
    collapsed: list[str] = []
    for ch in pattern:
        if not collapsed or collapsed[-1] != ch:
            collapsed.append(ch)
    parts: list[str] = []
    for ch in collapsed:
        if ch in ("?", "？"):
            parts.append(r"[?？]+")
        elif ch.isspace():
            parts.append(r"\s*")
        else:
            parts.append(re.escape(ch) + "+")
    return "".join(parts)


def _build_reaction_strip_re(rx_rules: list[ReactionRule] | None) -> re.Pattern[str] | None:
    """config.js의 reactions 패턴 목록으로부터 단독 반응 채팅 판별용 정규식을 컴파일합니다."""
    if not rx_rules:
        return None
    raw_patterns: list[str] = []
    for rule in rx_rules:
        for pat in rule.patterns:
            p = pat.strip()
            if p:
                raw_patterns.append(p)
    if not raw_patterns:
        return None

    # 긴 패턴을 먼저 제거해 부분 매칭 잔여를 방지
    unique_patterns = sorted(set(raw_patterns), key=len, reverse=True)
    regex_parts: list[str] = []
    for base, elongated in _ELONGATED_BY_BASE.items():
        if base in unique_patterns:
            regex_parts.append(elongated)
    for pat in unique_patterns:
        regex_parts.append(_pattern_to_flexible_regex(pat))

    return re.compile("|".join(regex_parts), re.IGNORECASE)


def _is_reaction_only_chat(text: str, strip_re: re.Pattern[str] | None) -> bool:
    """이모티콘 없이 그래프 관리 반응 단어(+공백/기호/단순 감탄사)만으로 이루어진 채팅인지 판별합니다."""
    if strip_re is None:
        return False
    if EMOTE_BRACKET_RE.search(text) or EMOTE_COLON_RE.search(text):
        return False
    if not strip_re.search(text):
        return False
    stripped = strip_re.sub(" ", text)
    remainder = _PUNCT_SPACE_RE.sub("", stripped).strip().lower()
    if not remainder or remainder in _REACTION_FILLERS:
        return True
    # 'ㅋㅋㅋㅋㅋㅋㅋㅋㅋㅌ'처럼 긴 반응 연타 끝 오타 자모 1글자만 남은 경우도 단독 반응으로 처리
    if len(text) - len(remainder) >= 4 and _SINGLE_JAMO_RE.fullmatch(remainder):
        return True
    return False


def parse_tokens(text: str) -> list[dict[str, str]]:
    """채팅 텍스트를 일반 텍스트와 이모티콘 토큰으로 분리합니다."""
    tokens: list[dict[str, str]] = []
    for part in TOKEN_SPLIT_RE.split(text):
        if not part:
            continue
        m_br = EMOTE_BRACKET_RE.fullmatch(part)
        m_co = EMOTE_COLON_RE.fullmatch(part)
        if m_br:
            tokens.append({"type": "emote", "id": m_br.group(1), "kind": "nokchart"})
        elif m_co:
            tokens.append({"type": "emote", "id": m_co.group(1), "kind": "chzzk"})
        else:
            tokens.append({"type": "text", "value": part})
    return tokens


def calc_median(values: list[int | float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return round(float(s[mid]), 1)
    return round((float(s[mid - 1]) + float(s[mid])) / 2.0, 1)


def _format_hhmm(start_dt: datetime, elapsed_sec: int) -> str:
    dt = start_dt + timedelta(seconds=int(elapsed_sec))
    return dt.strftime("%H:%M")


def _normalize_sample_key(text: str) -> str:
    """대표 채팅 묶기용 정규화(공백/반복 특수문자 단순화)."""
    s = re.sub(r"\s+", " ", text.strip().lower())
    s = re.sub(r"(.)\1{3,}", r"\1\1\1", s)
    return s


def _extract_highlights(
    elapsed_sec: list[int],
    chats_total: list[int],
    real_times: list[str],
    chat_events: list[tuple[float, str, str | None]],
    enable_participant_count: bool,
    rx_rules: list[ReactionRule] | None = None,
) -> list[dict[str, Any]]:
    """분당 채팅 시계열에서 급증 피크 구간을 찾고 구간별 대표 채팅 1~3줄을 추출합니다."""
    n = len(elapsed_sec)
    if n == 0 or not chat_events:
        return []

    reaction_strip_re = _build_reaction_strip_re(rx_rules)

    positive = [c for c in chats_total if c > 0]
    if not positive:
        return []

    median_c = calc_median(positive)
    avg_c = sum(positive) / len(positive)
    # 방송 규모에 따라 자동 적응하는 기준선 (최소 18/분 이상)
    base_floor = max(18.0, median_c * 1.15, avg_c * 0.95)

    # 1. 로컬 이동평균(전후 90초) 대비 급증 또는 기준선 초과 지점 탐지
    active_flags = [False] * n
    half_win = 9  # +-90초
    for i in range(n):
        c = chats_total[i]
        if c < 18:
            continue
        lo = max(0, i - half_win)
        hi = min(n, i + half_win + 1)
        local_avg = sum(chats_total[lo:hi]) / max(1, hi - lo)
        if c >= base_floor or (c >= 24 and c >= local_avg * 1.35):
            active_flags[i] = True

    # 2. 연속 구간 묶기 (10초 1칸 공백은 병합)
    raw_spans: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if not active_flags[i]:
            i += 1
            continue
        start_i = i
        while i < n:
            if active_flags[i]:
                i += 1
            elif i + 1 < n and active_flags[i + 1]:
                i += 2
            else:
                break
        end_i = i - 1
        raw_spans.append((start_i, end_i))

    # 3. 너무 긴 구간(> 70초)은 국소 최솟값 또는 60초 단위로 분할해 가독성 유지
    spans: list[tuple[int, int]] = []
    for s_i, e_i in raw_spans:
        cur = s_i
        while cur <= e_i:
            if e_i - cur <= 6:
                spans.append((cur, e_i))
                break
            # cur+3 ~ min(e_i, cur+6) 사이에서 가장 낮은 지점에서 분할
            split_lo = cur + 3
            split_hi = min(e_i, cur + 6)
            split_at = min(range(split_lo, split_hi + 1), key=lambda k: chats_total[k])
            spans.append((cur, split_at))
            cur = split_at + 1

    # chat_events는 elapsed_sec(float) 오름차순 정렬 상태
    chat_secs = [ev[0] for ev in chat_events]
    highlights: list[dict[str, Any]] = []

    for idx, (s_i, e_i) in enumerate(spans, start=1):
        start_s = max(0.0, float(elapsed_sec[s_i]) - 5.0)
        end_s = float(elapsed_sec[e_i]) + 15.0
        peak_i = max(range(s_i, e_i + 1), key=lambda k: chats_total[k])
        peak_score = int(chats_total[peak_i])
        peak_sec = int(elapsed_sec[peak_i])
        real_time = real_times[peak_i] if peak_i < len(real_times) else "00:00"

        lo_ev = bisect.bisect_left(chat_secs, start_s)
        hi_ev = bisect.bisect_right(chat_secs, end_s)
        window_evs = chat_events[lo_ev:hi_ev]
        if not window_evs:
            continue

        # 대표 문구 집계 (정규화 키 기준으로 묶고 가장 많이 쓰인 원문 선택)
        key_counts: Counter[str] = Counter()
        key_variants: dict[str, Counter[str]] = {}
        unique_users: set[str] = set()

        for _, text, uhash in window_evs:
            if uhash:
                unique_users.add(uhash)
            cleaned = text.strip()
            if not cleaned:
                continue
            # 반응 단어 그래프로 따로 관리하는 단독/단순 반응 채팅은 세로 그래프 라벨에서 제외
            if _is_reaction_only_chat(cleaned, reaction_strip_re):
                continue
            norm = _normalize_sample_key(cleaned)
            if not norm:
                continue
            key_counts[norm] += 1
            if norm not in key_variants:
                key_variants[norm] = Counter()
            key_variants[norm][cleaned] += 1

        # 빈도순 상위 문구 중 의미 있는 대표 채팅 최대 3개 선정
        ranked = sorted(
            key_counts.items(),
            key=lambda kv: (
                # 의미 없는 단일 초성(ㅋㅋ/ㅎㅎ)은 동점이거나 약간 높을 때 후순위
                0 if re.fullmatch(r"[ㅋㅎㅠㅜ]+", kv[0]) else 1,
                kv[1],
            ),
            reverse=True,
        )

        samples: list[dict[str, Any]] = []
        for norm_key, cnt in ranked[:3]:
            rep_text = key_variants[norm_key].most_common(1)[0][0]
            if len(rep_text) > 60:
                rep_text = rep_text[:59] + "…"
            samples.append(
                {
                    "text": rep_text,
                    "count": int(cnt),
                    "tokens": parse_tokens(rep_text),
                }
            )

        if not samples:
            continue

        highlights.append(
            {
                "id": f"h-{len(highlights) + 1:03d}",
                "startSec": round(start_s, 1),
                "endSec": round(end_s, 1),
                "peakSec": peak_sec,
                "realTime": real_time,
                "peakScore": peak_score,
                "uniqueChatters": len(unique_users) if enable_participant_count else None,
                "origin": "auto",
                "samples": samples,
                "memo": "",
                "clipUrl": "",
            }
        )

    return highlights


def _extract_top_words_and_emotes(highlights: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    word_counter: Counter[str] = Counter()
    emote_counter: Counter[str] = Counter()

    for h in highlights:
        for sample in h.get("samples", []):
            weight = max(1, int(sample.get("count") or 1))
            for tok in sample.get("tokens", []):
                if tok.get("type") == "emote":
                    emote_counter[tok["id"]] += weight
                else:
                    cleaned = re.sub(r"[^가-힣a-zA-Z0-9\s]", " ", tok.get("value", ""))
                    for w in cleaned.split():
                        if len(w) < 2 or w in STOPWORDS:
                            continue
                        if re.fullmatch(r"[ㅋㅎㅠㅜㄷㄱㄴㅇㅈㅂ]+", w):
                            continue
                        word_counter[w] += weight

    top_tokens = [{"token": k, "count": v} for k, v in word_counter.most_common(20)]
    top_emotes = [{"id": k, "count": v} for k, v in emote_counter.most_common(20)]
    return top_tokens, top_emotes


def _build_segments(
    meta_rows: list[dict[str, Any]],
    duration_sec: int,
    elapsed_sec: list[int],
    viewers: list[int],
    chats_total: list[int],
    highlights: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """meta.jsonl에서 방제/카테고리 변화 시점을 모아 구간 요약을 생성합니다."""
    if not meta_rows:
        return []

    raw_segs: list[dict[str, Any]] = []
    for row in meta_rows:
        sec = max(0, int(row.get("elapsedSec", 0)))
        title = str(row.get("title") or "").strip() or "제목 없음"
        category = str(row.get("category") or "").strip() or "카테고리 없음"
        cat_type = str(row.get("categoryType") or "ETC").strip() or "ETC"

        if not raw_segs:
            raw_segs.append(
                {
                    "startSec": sec,
                    "endSec": sec,
                    "title": title,
                    "category": category,
                    "categoryType": cat_type,
                }
            )
            continue

        prev = raw_segs[-1]
        if prev["title"] == title and prev["category"] == category:
            prev["endSec"] = sec
        else:
            prev["endSec"] = sec
            raw_segs.append(
                {
                    "startSec": sec,
                    "endSec": sec,
                    "title": title,
                    "category": category,
                    "categoryType": cat_type,
                }
            )

    if raw_segs:
        raw_segs[-1]["endSec"] = max(raw_segs[-1]["endSec"], duration_sec)

    # 20초 미만 깜빡임 구간은 인접 구간에 병합
    merged: list[dict[str, Any]] = []
    for seg in raw_segs:
        if merged and (seg["endSec"] - seg["startSec"]) < 20:
            merged[-1]["endSec"] = seg["endSec"]
            continue
        merged.append(seg)

    segments: list[dict[str, Any]] = []
    for seg in merged:
        s_start = int(seg["startSec"])
        s_end = int(seg["endSec"])
        seg_viewers = [
            viewers[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end and viewers[i] > 0
        ]
        seg_chats = [
            chats_total[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end
        ]
        seg_hl_count = sum(1 for h in highlights if s_start <= h["peakSec"] <= s_end)

        segments.append(
            {
                "startSec": s_start,
                "endSec": s_end,
                "durationSec": max(0, s_end - s_start),
                "title": seg["title"],
                "category": seg["category"],
                "categoryType": seg["categoryType"],
                "avgViewers": int(round(sum(seg_viewers) / len(seg_viewers))) if seg_viewers else 0,
                "peakViewers": max(seg_viewers) if seg_viewers else 0,
                "avgChatsPerMin": round(sum(seg_chats) / len(seg_chats), 1) if seg_chats else 0.0,
                "peakChatsPerMin": max(seg_chats) if seg_chats else 0,
                "highlightCount": seg_hl_count,
            }
        )
    return segments


def _build_age_changes(
    meta_rows: list[dict[str, Any]],
    duration_sec: int,
    started_kst: datetime,
    elapsed_sec: list[int],
    viewers: list[int],
    chats_total: list[int],
    highlights: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """meta.jsonl에서 연령 제한(adult) 변경 이력을 제목·카테고리 구간과 별도로 집계합니다."""
    adult_rows = [r for r in meta_rows if "adult" in r and r.get("adult") is not None]
    if not adult_rows:
        return []

    raw_runs: list[dict[str, Any]] = []
    for row in adult_rows:
        sec = max(0, int(row.get("elapsedSec", 0)))
        is_adult = bool(row.get("adult", False))
        title = str(row.get("title") or "").strip() or "제목 없음"
        category = str(row.get("category") or "").strip() or "카테고리 없음"
        real_time = str(row.get("realTime") or "").strip()

        if not raw_runs:
            raw_runs.append(
                {
                    "startSec": sec,
                    "endSec": sec,
                    "adult": is_adult,
                    "title": title,
                    "category": category,
                    "realTime": real_time,
                }
            )
            continue

        prev = raw_runs[-1]
        if prev["adult"] == is_adult:
            prev["endSec"] = sec
        else:
            prev["endSec"] = sec
            raw_runs.append(
                {
                    "startSec": sec,
                    "endSec": sec,
                    "adult": is_adult,
                    "title": title,
                    "category": category,
                    "realTime": real_time,
                }
            )

    if raw_runs:
        raw_runs[-1]["endSec"] = max(raw_runs[-1]["endSec"], duration_sec)

    # 20초 미만 깜빡임 병합 후 동일 상태 연속 구간 재병합
    deduped: list[dict[str, Any]] = []
    for run in raw_runs:
        if deduped and (run["endSec"] - run["startSec"]) < 20:
            deduped[-1]["endSec"] = run["endSec"]
            continue
        if deduped and deduped[-1]["adult"] == run["adult"]:
            deduped[-1]["endSec"] = run["endSec"]
            continue
        deduped.append(run)

    # 방송 내내 연령 제한이 없었던 경우 빈 목록 반환
    if not deduped or (len(deduped) == 1 and not deduped[0]["adult"]):
        return []

    # 시작 시점이 전체(False)였다면 첫 구간은 제외하고 실제 변경 시점부터 기록
    kept_runs = deduped[1:] if not deduped[0]["adult"] else deduped

    age_changes: list[dict[str, Any]] = []
    for idx, run in enumerate(kept_runs):
        s_start = int(run["startSec"])
        s_end = int(run["endSec"])
        is_adult = bool(run["adult"])
        seg_viewers = [
            viewers[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end and viewers[i] > 0
        ]
        seg_chats = [
            chats_total[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end
        ]
        seg_hl_count = sum(1 for h in highlights if s_start <= h["peakSec"] <= s_end)
        rt = run["realTime"] or (started_kst + timedelta(seconds=s_start)).strftime("%H:%M")
        if is_adult and idx == 0 and s_start == 0:
            label = "방송 시작부터 연령 제한 (19+)"
        elif is_adult:
            label = "연령 제한 설정 (19+)"
        else:
            label = "연령 제한 해제"

        age_changes.append(
            {
                "startSec": s_start,
                "endSec": s_end,
                "durationSec": max(0, s_end - s_start),
                "realTime": rt,
                "adult": is_adult,
                "label": label,
                "title": run["title"],
                "category": run["category"],
                "avgViewers": int(round(sum(seg_viewers) / len(seg_viewers))) if seg_viewers else 0,
                "peakViewers": max(seg_viewers) if seg_viewers else 0,
                "avgChatsPerMin": round(sum(seg_chats) / len(seg_chats), 1) if seg_chats else 0.0,
                "peakChatsPerMin": max(seg_chats) if seg_chats else 0,
                "highlightCount": seg_hl_count,
            }
        )
    return age_changes


def analyze_session_data(
    *,
    broadcast_id: str,
    started_at: datetime,
    source: str,
    settings: CollectorSettings,
    meta_rows: list[dict[str, Any]],
    chat_events: list[tuple[float, str, str | None]],
    video_no: str | None = None,
    vod_parts: list[dict[str, Any]] | None = None,
    min_duration_sec: int = 0,
    fallback_title: str = "",
    fallback_category: str = "카테고리 없음",
    source_note: str = "",
    emote_urls: dict[str, str] | None = None,
) -> dict[str, Any]:
    """메타 시계열과 채팅 이벤트를 schemaVersion 2 방송 JSON 객체로 집계합니다.

    반응 단어 매칭은 단순 포함(pattern in text) 기준이며,
    한 채팅당 각 반응 항목은 최대 1회 카운트합니다.
    시계열은 30초 이동 창 내 채팅 수 x 2(분당 환산)를 10초 간격으로 산출합니다.
    """
    started_kst = started_at.astimezone(KST)
    date_str = started_kst.strftime("%Y-%m-%d")
    start_time_str = started_kst.strftime("%H:%M:%S")

    # 1. 채팅 이벤트 정렬
    chat_events_sorted = sorted(chat_events, key=lambda x: x[0])
    max_meta_sec = max((int(r.get("elapsedSec", 0)) for r in meta_rows), default=0)
    max_chat_sec = int(chat_events_sorted[-1][0]) if chat_events_sorted else 0
    max_vod_sec = 0
    if vod_parts:
        for part in vod_parts:
            if not isinstance(part, dict):
                continue
            p_start = max(0, int(part.get("startOffsetSec") or 0))
            p_dur = max(0, int(part.get("durationSec") or 0))
            max_vod_sec = max(max_vod_sec, p_start + p_dur)
    duration_sec = max(max_meta_sec, max_chat_sec, max_vod_sec, max(0, int(min_duration_sec or 0)), 10)

    # 2. 10초 그리드 생성
    interval_sec = 10
    grid_count = (duration_sec // interval_sec) + 1
    elapsed_sec = [i * interval_sec for i in range(grid_count)]
    real_times = [_format_hhmm(started_kst, sec) for sec in elapsed_sec]

    # 시청자 수 배열 (meta_rows를 10초 그리드에 매핑, 누락 구간은 직전 값 보간)
    viewers = [0] * grid_count
    if meta_rows:
        meta_by_bucket: dict[int, int] = {}
        for r in meta_rows:
            b = max(0, min(grid_count - 1, int(round(int(r.get("elapsedSec", 0)) / interval_sec))))
            meta_by_bucket[b] = max(0, int(r.get("viewers", 0)))
        last_v = 0
        for i in range(grid_count):
            if i in meta_by_bucket:
                last_v = meta_by_bucket[i]
            viewers[i] = last_v

    # 3. 10초 버킷별 채팅/반응/참여자 사전 집계 (30초 이동 창 = 인접 3개 10초 버킷 합 x 2)
    rx_rules: list[ReactionRule] = settings.reactions
    bucket_total = [0] * grid_count
    bucket_rx: dict[str, list[int]] = {r.key: [0] * grid_count for r in rx_rules}
    bucket_users: list[set[str]] = [set() for _ in range(grid_count)] if settings.enable_participant_count else []
    all_users: set[str] = set()

    for ev_sec, text, uhash in chat_events_sorted:
        b = max(0, min(grid_count - 1, int(ev_sec // interval_sec)))
        bucket_total[b] += 1
        if settings.enable_participant_count and uhash:
            bucket_users[b].add(uhash)
            all_users.add(uhash)
        for rule in rx_rules:
            # 단순 포함(substring), exclude 키워드 포함 시 제외, 메시지당 최대 1회
            if any(pat in text for pat in rule.patterns):
                if rule.exclude and any(ex in text for ex in rule.exclude):
                    continue
                bucket_rx[rule.key][b] += 1

    # 30초 이동 창 (현재 버킷 기준 [b-1, b, b+1] 합산 -> 분당 환산 x2)
    chats_total = [0] * grid_count
    reactions_series: dict[str, list[int]] = {r.key: [0] * grid_count for r in rx_rules}
    active_chatters: list[int] | None = [0] * grid_count if settings.enable_participant_count else None

    for i in range(grid_count):
        lo = max(0, i - 1)
        hi = min(grid_count - 1, i + 1)
        span_buckets = hi - lo + 1
        scale = 60.0 / (span_buckets * interval_sec)  # 정상 3버킷(30초)일 때 정확히 2.0

        chats_total[i] = int(round(sum(bucket_total[lo : hi + 1]) * scale))
        for rule in rx_rules:
            reactions_series[rule.key][i] = int(round(sum(bucket_rx[rule.key][lo : hi + 1]) * scale))

        if active_chatters is not None:
            merged_u: set[str] = set()
            for j in range(lo, hi + 1):
                merged_u.update(bucket_users[j])
            active_chatters[i] = len(merged_u)

    # 4. 하이라이트 추출
    highlights = _extract_highlights(
        elapsed_sec=elapsed_sec,
        chats_total=chats_total,
        real_times=real_times,
        chat_events=chat_events_sorted,
        enable_participant_count=settings.enable_participant_count,
        rx_rules=rx_rules,
    )

    # 5. 구간별 요약 (제목·카테고리 구간과 연령 제한 변경 이력 분리 집계)
    if meta_rows:
        segments = _build_segments(meta_rows, duration_sec, elapsed_sec, viewers, chats_total, highlights)
        age_changes = _build_age_changes(
            meta_rows, duration_sec, started_kst, elapsed_sec, viewers, chats_total, highlights
        )
    else:
        age_changes = []
        seg_title = fallback_title or f"{date_str} 방송"
        segments = [
            {
                "startSec": 0,
                "endSec": duration_sec,
                "durationSec": duration_sec,
                "title": seg_title,
                "category": fallback_category or "카테고리 없음",
                "categoryType": "ETC",
                "avgViewers": 0,
                "peakViewers": 0,
                "avgChatsPerMin": round(sum(chats_total) / max(1, len(chats_total)), 1),
                "peakChatsPerMin": max(chats_total) if chats_total else 0,
                "highlightCount": len(highlights),
            }
        ]

    # 대표 방송 제목 (가장 긴 구간 제목 또는 마지막 방제)
    main_title = fallback_title
    if segments:
        longest_seg = max(segments, key=lambda s: s["durationSec"])
        main_title = longest_seg["title"] or main_title
    if not main_title:
        main_title = f"{date_str} {settings.channel_name} 방송"

    # 6. 전체 요약 통계
    pos_viewers = [v for v in viewers if v > 0]
    avg_viewers = int(round(sum(pos_viewers) / len(pos_viewers))) if pos_viewers else 0
    median_viewers = int(round(calc_median(pos_viewers))) if pos_viewers else 0
    peak_viewers = max(viewers) if viewers else 0
    peak_viewers_idx = viewers.index(peak_viewers) if peak_viewers > 0 else 0

    total_chats = len(chat_events_sorted)
    # 중간 합류 녹화(방송 시작 2분 이후 기록 시작) 시 실제 기록 구간 기준으로 분당 평균 계산
    first_candidates: list[int] = []
    if meta_rows:
        first_candidates.append(min(max(0, int(r.get("elapsedSec", 0))) for r in meta_rows))
    if chat_events_sorted:
        first_candidates.append(int(max(0.0, chat_events_sorted[0][0])))
    recorded_start_sec = min(first_candidates) if first_candidates else 0
    is_mid_join = source == "live" and recorded_start_sec >= 120
    effective_duration_sec = max(duration_sec - recorded_start_sec, 10) if is_mid_join else duration_sec

    avg_chats_per_min = round(total_chats / max(effective_duration_sec / 60.0, 1.0 / 6.0), 1)
    pos_chats = [c for c in chats_total if c > 0]
    peak_chat = max(chats_total) if chats_total else 0
    peak_chat_idx = chats_total.index(peak_chat) if peak_chat > 0 else 0

    if is_mid_join and not source_note:
        hh = recorded_start_sec // 3600
        mm = (recorded_start_sec % 3600) // 60
        source_note = (
            f"방송 시작 후 {hh}:{mm:02d} 시점부터 중간 합류하여 기록된 자료입니다. "
            "(평균 시청자·분당 평균 채팅은 실제 기록 구간 기준으로 계산)"
        )

    top_tokens, top_emotes = _extract_top_words_and_emotes(highlights)

    # 이 방송의 하이라이트/상위 이모티콘에 실제 쓰인 치지직 이모지 URL만 방송 JSON에 동봉
    referenced_emote_ids: set[str] = {e["id"] for e in top_emotes}
    for h in highlights:
        for s in h.get("samples", []):
            for tok in s.get("tokens", []):
                if tok.get("type") == "emote":
                    referenced_emote_ids.add(tok["id"])
    broadcast_emote_urls: dict[str, str] = {}
    if emote_urls:
        for eid in sorted(referenced_emote_ids):
            if eid in emote_urls:
                broadcast_emote_urls[eid] = emote_urls[eid]

    vod_obj: dict[str, Any] = {
        "videoNo": str(video_no) if video_no else None,
        "available": bool(video_no or (vod_parts and len(vod_parts) > 0)),
    }
    if vod_parts and len(vod_parts) > 1:
        vod_obj["parts"] = vod_parts
        if not vod_obj["videoNo"]:
            first_vno = vod_parts[0].get("videoNo")
            vod_obj["videoNo"] = str(first_vno) if first_vno else None

    doc: dict[str, Any] = {
        "schemaVersion": 2,
        "broadcastId": broadcast_id,
        "date": date_str,
        "source": source,
        "channel": {
            "id": settings.channel_id,
            "name": settings.channel_name,
        },
        "vod": vod_obj,
        "startedAt": started_kst.isoformat(timespec="seconds"),
        "startTime": start_time_str,
        "durationSec": duration_sec,
        "title": main_title,
        "summary": {
            "viewers": {
                "avg": avg_viewers,
                "median": median_viewers,
                "peak": peak_viewers,
                "peakAtSec": elapsed_sec[peak_viewers_idx] if peak_viewers > 0 else None,
                "peakAtRealTime": real_times[peak_viewers_idx] if peak_viewers > 0 else "",
            },
            "chat": {
                "total": total_chats,
                "totalIsEstimated": False,
                "uniqueChatters": len(all_users) if settings.enable_participant_count else None,
                "avgPerMin": avg_chats_per_min,
                "medianPerMin": calc_median(pos_chats),
                "peakPerMin": peak_chat,
                "peakAtSec": elapsed_sec[peak_chat_idx] if peak_chat > 0 else None,
                "peakAtRealTime": real_times[peak_chat_idx] if peak_chat > 0 else "",
                "highlightCount": len(highlights),
            },
        },
        "segments": segments,
        "timeline": {
            "intervalSec": interval_sec,
            "elapsedSec": elapsed_sec,
            "realTime": real_times,
            "viewers": viewers,
            "chatsTotal": chats_total,
            "activeChatters": active_chatters,
            "reactionRulesVersion": 2,
            "reactions": reactions_series,
            "reactionNotes": {},
        },
        "highlights": highlights,
        "topTokens": top_tokens,
        "topEmotes": top_emotes,
    }
    if age_changes:
        doc["ageChanges"] = age_changes
    if broadcast_emote_urls:
        doc["emoteUrls"] = broadcast_emote_urls
    if source_note:
        doc["sourceNote"] = source_note
    return doc


def analyze_recording_dir(
    session_dir: Path,
    settings: CollectorSettings,
    video_no_override: str | None = None,
    apply_saved_patch: bool = True,
) -> dict[str, Any]:
    """recordings/<session_id> 폴더의 session.json, meta.jsonl, chat.jsonl을 분석합니다."""
    session_file = session_dir / "session.json"
    meta_file = session_dir / "meta.jsonl"
    chat_file = session_dir / "chat.jsonl"

    session_info: dict[str, Any] = {}
    if session_file.exists():
        session_info = json.loads(session_file.read_text(encoding="utf-8"))

    broadcast_id = str(session_info.get("broadcastId") or session_dir.name)
    started_at_str = session_info.get("startedAt")
    if started_at_str:
        started_at = datetime.fromisoformat(started_at_str)
    else:
        started_at = datetime.now(KST)
    start_ms = int(session_info.get("startedAtMs") or int(started_at.timestamp() * 1000))

    meta_rows: list[dict[str, Any]] = []
    if meta_file.exists():
        for line in meta_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                meta_rows.append(json.loads(s))
            except Exception:
                continue

    chat_events: list[tuple[float, str, str | None]] = []
    if chat_file.exists():
        for line in chat_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                item = json.loads(s)
            except Exception:
                continue
            text = str(item.get("t") or "")
            if not text:
                continue
            if "e" in item and item["e"] is not None:
                el = max(0.0, float(item["e"]))
            else:
                ts_ms = int(item.get("ms") or start_ms)
                el = max(0.0, (ts_ms - start_ms) / 1000.0)
            uhash = item.get("u")
            chat_events.append((el, text, str(uhash) if uhash else None))

    emotes_file = session_dir / "emotes.json"
    session_emotes: dict[str, str] = {}
    if emotes_file.exists():
        try:
            loaded_em = json.loads(emotes_file.read_text(encoding="utf-8"))
            if isinstance(loaded_em, dict):
                session_emotes = {str(k): str(v) for k, v in loaded_em.items()}
        except Exception:
            pass

    video_no = video_no_override or session_info.get("videoNo")
    raw_vod_parts = session_info.get("vodParts")
    vod_parts = raw_vod_parts if isinstance(raw_vod_parts, list) else None
    min_duration_sec = int(session_info.get("durationSec") or 0)
    doc = analyze_session_data(
        broadcast_id=broadcast_id,
        started_at=started_at,
        source=str(session_info.get("source") or "live"),
        settings=settings,
        meta_rows=meta_rows,
        chat_events=chat_events,
        video_no=str(video_no) if video_no else None,
        vod_parts=vod_parts,
        min_duration_sec=min_duration_sec,
        fallback_title=str(session_info.get("title") or ""),
        fallback_category=str(session_info.get("category") or "카테고리 없음"),
        source_note=str(session_info.get("sourceNote") or ""),
        emote_urls=session_emotes,
    )
    # session_dir/patch.json 이 있으면 재분석 시 수동 보정도 자동 유지
    if apply_saved_patch:
        saved_patch_file = session_dir / "patch.json"
        if saved_patch_file.exists():
            from .patcher import apply_manual_patch, load_patch_file
            doc = apply_manual_patch(doc, load_patch_file(saved_patch_file))
    return doc


def build_catalog_entry(doc: dict[str, Any]) -> dict[str, Any]:
    categories: list[str] = []
    for seg in doc.get("segments", []):
        cat = str(seg.get("category") or "").strip()
        if cat and cat not in categories:
            categories.append(cat)

    v = doc.get("summary", {}).get("viewers", {})
    ch = doc.get("summary", {}).get("chat", {})
    vod = doc.get("vod", {})

    return {
        "broadcastId": doc["broadcastId"],
        "file": f"data/broadcasts/{doc['broadcastId']}.json",
        "date": doc["date"],
        "startTime": doc["startTime"],
        "durationSec": doc["durationSec"],
        "title": doc["title"],
        "categories": categories,
        "source": doc["source"],
        "videoNo": vod.get("videoNo"),
        "summary": {
            "avgViewers": v.get("avg", 0),
            "peakViewers": v.get("peak", 0),
            "totalChats": ch.get("total", 0),
            "totalIsEstimated": bool(ch.get("totalIsEstimated", False)),
            "peakChatsPerMin": ch.get("peakPerMin", 0),
            "avgChatsPerMin": ch.get("avgPerMin", 0),
            "highlightCount": ch.get("highlightCount", 0),
            "uniqueChatters": ch.get("uniqueChatters"),
        },
    }


def save_broadcast_and_update_catalog(
    doc: dict[str, Any],
    settings: CollectorSettings,
    rebuild_local_bundle: bool | None = None,
    extra_emote_urls: dict[str, str] | None = None,
) -> list[Path]:
    """방송 JSON 저장 + catalog.json upsert + 공용 emotes.json 갱신 + (선택) local-bundle.js 재생성."""
    data_dir = settings.root_dir / "data"
    broadcasts_dir = data_dir / "broadcasts"
    broadcasts_dir.mkdir(parents=True, exist_ok=True)

    broadcast_id = doc["broadcastId"]
    broadcast_path = broadcasts_dir / f"{broadcast_id}.json"
    broadcast_text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    broadcast_path.write_text(broadcast_text, encoding="utf-8")

    catalog_path = data_dir / "catalog.json"
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    else:
        catalog = {
            "schemaVersion": 2,
            "channel": {"id": settings.channel_id, "name": settings.channel_name},
            "updatedAt": "",
            "broadcasts": [],
        }

    entry = build_catalog_entry(doc)
    existing: list[dict[str, Any]] = [
        b for b in catalog.get("broadcasts", []) if b.get("broadcastId") != broadcast_id
    ]
    existing.append(entry)
    existing.sort(key=lambda b: f"{b.get('date', '')} {b.get('startTime', '')}", reverse=True)

    catalog["schemaVersion"] = 2
    catalog["channel"] = {"id": settings.channel_id, "name": settings.channel_name}
    catalog["updatedAt"] = datetime.now(KST).isoformat(timespec="seconds")
    catalog["broadcasts"] = existing

    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    touched = [broadcast_path, catalog_path]

    # 공용 치지직 이모지 URL 사전(data/emotes.json) 누적 갱신
    emotes_path = data_dir / "emotes.json"
    merged_emotes: dict[str, str] = {}
    if emotes_path.exists():
        try:
            loaded = json.loads(emotes_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                merged_emotes.update({str(k): str(v) for k, v in loaded.items()})
        except Exception:
            pass
    if isinstance(doc.get("emoteUrls"), dict):
        merged_emotes.update({str(k): str(v) for k, v in doc["emoteUrls"].items()})
    if extra_emote_urls:
        merged_emotes.update({str(k): str(v) for k, v in extra_emote_urls.items()})
    if merged_emotes:
        emotes_path.write_text(
            json.dumps(merged_emotes, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        touched.append(emotes_path)

    should_bundle = settings.rebuild_local_bundle if rebuild_local_bundle is None else rebuild_local_bundle
    if should_bundle:
        bundle_path = data_dir / "local-bundle.js"
        lines = [
            "// 자동 생성 파일 (녹차트 2 분석기)",
            "// 서버 없이 index.html을 직접 열 때도 최근 기록을 볼 수 있게 합니다.",
            f"window.NOKCHART_LOCAL_CATALOG = {json.dumps(catalog, ensure_ascii=False)};",
            f"window.NOKCHART_LOCAL_EMOTES = {json.dumps(merged_emotes, ensure_ascii=False)};",
            "window.NOKCHART_LOCAL_BROADCASTS = window.NOKCHART_LOCAL_BROADCASTS || {};",
        ]
        # 용량 폭증을 막기 위해 최근 5건만 local-bundle.js에 임베드 (GitHub Pages는 개별 JSON fetch 사용)
        for item in existing[:5]:
            bid = item["broadcastId"]
            f_path = settings.root_dir / item["file"]
            if f_path.exists():
                b_raw = f_path.read_text(encoding="utf-8")
                lines.append(f"window.NOKCHART_LOCAL_BROADCASTS[{json.dumps(bid)}] = {b_raw};")
        bundle_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        touched.append(bundle_path)

    return touched
