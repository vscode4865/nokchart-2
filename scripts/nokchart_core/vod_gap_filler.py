# -*- coding: utf-8 -*-
"""실시간 방송의 19+ 연령 제한 또는 통신 장애로 생긴 채팅 공백을 감지하고
다시보기(VOD) 채팅으로 해당 구간만 자동 보충하는 모듈."""

from __future__ import annotations

from typing import Any


def _fmt_hhmm(sec: float) -> str:
    s = max(0, int(round(sec)))
    h = s // 3600
    m = (s % 3600) // 60
    return f"{h:02d}:{m:02d}"


def _fmt_dur(sec: float) -> str:
    s = max(0, int(round(sec)))
    h = s // 3600
    m = (s % 3600) // 60
    if h > 0:
        return f"{h}시간 {m}분"
    return f"{m}분"


def format_gaps_korean(gaps: list[tuple[float, float]]) -> str:
    if not gaps:
        return "없음"
    return ", ".join(f"{_fmt_hhmm(a)}~{_fmt_hhmm(b)} ({_fmt_dur(b - a)})" for a, b in gaps)


def detect_chat_gaps(
    meta_rows: list[dict[str, Any]],
    chat_times: list[float],
    *,
    gap_sec: float = 180.0,
    min_viewers: int = 30,
) -> tuple[list[tuple[float, float]], bool]:
    """실시간 메타/채팅 타임라인에서 VOD 보충이 필요한 채팅 공백 구간을 찾습니다.

    반환: (공백 구간 리스트[(start_sec, end_sec), ...], 성인 제한 구간 포함 여부)
    """
    had_adult = any(bool(r.get("adult")) for r in meta_rows)

    max_meta = max((float(r.get("elapsedSec", 0)) for r in meta_rows), default=0.0)
    max_chat = max(chat_times, default=0.0)
    duration = max(max_meta, max_chat)
    if duration <= 0:
        return [], had_adult

    times = sorted(max(0.0, float(t)) for t in chat_times)
    raw_gaps: list[tuple[float, float]] = []

    if not times:
        # 채팅이 아예 0건일 때는 방송 길이가 60초 이상이면 전체를 공백으로 판단
        if duration >= min(60.0, gap_sec):
            raw_gaps.append((0.0, duration))
    else:
        if times[0] >= gap_sec:
            raw_gaps.append((0.0, times[0]))
        for i in range(len(times) - 1):
            if (times[i + 1] - times[i]) >= gap_sec:
                raw_gaps.append((times[i], times[i + 1]))
        if (duration - times[-1]) >= gap_sec:
            raw_gaps.append((times[-1], duration))

    if not raw_gaps:
        return [], had_adult

    # 메타 정보가 있으면 시청자가 거의 없던 구간(테스트 방 등)은 제외하되, adult=True 구간은 항상 포함
    if not meta_rows:
        return raw_gaps, had_adult

    filtered: list[tuple[float, float]] = []
    for a, b in raw_gaps:
        in_window = [r for r in meta_rows if a - 15.0 <= float(r.get("elapsedSec", 0)) <= b + 15.0]
        if not in_window:
            continue
        has_adult_in_gap = any(bool(r.get("adult")) for r in in_window)
        max_v = max(int(r.get("viewers") or 0) for r in in_window)
        if has_adult_in_gap or max_v >= min_viewers:
            filtered.append((a, b))

    return filtered, had_adult


def merge_live_and_vod_gap_chats(
    live_recs: list[dict[str, Any]],
    vod_chats: list[dict[str, Any]],
    gaps: list[tuple[float, float]],
    *,
    boundary_pad_sec: float = 2.0,
) -> tuple[list[dict[str, Any]], int]:
    """실시간 채팅 목록의 공백 구간(gaps)에만 VOD 채팅을 삽입하고 경계 중복을 제거합니다."""
    if not gaps or not vod_chats:
        return list(live_recs), 0

    # 기존 실시간 채팅의 (정수 초, 텍스트) 인덱스 구축 (경계 +-1초 중복 방지)
    existing_keys: set[tuple[int, str]] = set()
    for rec in live_recs:
        sec_i = int(round(float(rec.get("e", 0.0))))
        txt = str(rec.get("t") or "")
        if txt:
            existing_keys.add((sec_i, txt))

    def _in_any_gap(sec: float) -> bool:
        for a, b in gaps:
            if (a - boundary_pad_sec) <= sec <= (b + boundary_pad_sec):
                return True
        return False

    added: list[dict[str, Any]] = []
    for vc in vod_chats:
        sec = max(0.0, float(vc.get("offsetMs", 0)) / 1000.0)
        if not _in_any_gap(sec):
            continue
        txt = str(vc.get("text") or "")
        if not txt:
            continue
        sec_i = int(round(sec))
        if (
            (sec_i, txt) in existing_keys
            or (sec_i - 1, txt) in existing_keys
            or (sec_i + 1, txt) in existing_keys
        ):
            continue
        rec: dict[str, Any] = {"e": round(sec, 2), "t": txt}
        if vc.get("u"):
            rec["u"] = vc["u"]
        added.append(rec)

    if not added:
        return list(live_recs), 0

    merged = list(live_recs) + added
    merged.sort(key=lambda r: float(r.get("e", 0.0)))
    return merged, len(added)
