# -*- coding: utf-8 -*-
"""방송 JSON에 수동 보정(시청자 수 요약/시계열 보간, 게임·방제 구간, 메타 수정)을 적용하는 모듈."""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .analyzer import KST, calc_median


def parse_elapsed_seconds(value: int | float | str) -> int:
    """경과 시간('HH:MM', 'HH:MM:SS', 또는 초 단위 숫자)을 초(int)로 변환합니다."""
    if isinstance(value, (int, float)):
        return max(0, int(round(value)))
    s = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return max(0, int(round(float(s))))
    parts = s.split(":")
    if len(parts) == 2:
        h, m = int(parts[0]), int(parts[1])
        return max(0, h * 3600 + m * 60)
    if len(parts) == 3:
        h, m, sec = int(parts[0]), int(parts[1]), int(float(parts[2]))
        return max(0, h * 3600 + m * 60 + sec)
    raise ValueError(f"해석할 수 없는 시간 형식입니다 (예: '01:30', '01:30:00', 또는 초): {value}")


def _elapsed_to_realtime(doc: dict[str, Any], sec: int) -> str:
    started_at_str = doc.get("startedAt")
    if started_at_str:
        try:
            dt = datetime.fromisoformat(str(started_at_str)).astimezone(KST)
            return (dt + timedelta(seconds=int(sec))).strftime("%H:%M")
        except ValueError:
            pass
    start_time = str(doc.get("startTime") or "00:00:00").split(":")
    h = int(start_time[0]) if len(start_time) > 0 and start_time[0].isdigit() else 0
    m = int(start_time[1]) if len(start_time) > 1 and start_time[1].isdigit() else 0
    s = int(start_time[2]) if len(start_time) > 2 and start_time[2].isdigit() else 0
    total = h * 3600 + m * 60 + s + int(sec)
    return f"{(total // 3600) % 24:02d}:{(total % 3600) // 60:02d}"


def _interpolate_viewers(elapsed_sec: list[int], raw_points: list[Any]) -> list[int]:
    """[[경과시간, 시청자수], ...] 지점 사이를 10초 그리드로 선형 보간합니다."""
    parsed: list[tuple[int, float]] = []
    for pt in raw_points:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            t_sec = parse_elapsed_seconds(pt[0])
            val = max(0.0, float(pt[1]))
            parsed.append((t_sec, val))
        elif isinstance(pt, dict) and ("at" in pt or "time" in pt) and "viewers" in pt:
            t_sec = parse_elapsed_seconds(pt.get("at", pt.get("time")))
            val = max(0.0, float(pt["viewers"]))
            parsed.append((t_sec, val))

    if not parsed:
        return [0] * len(elapsed_sec)

    # 동일 시각이 있으면 마지막 값 유지 후 시간순 정렬
    by_sec: dict[int, float] = {}
    for t_sec, val in parsed:
        by_sec[t_sec] = val
    pts = sorted(by_sec.items(), key=lambda x: x[0])

    out: list[int] = []
    idx = 0
    n_pts = len(pts)
    for sec in elapsed_sec:
        if sec <= pts[0][0]:
            out.append(int(round(pts[0][1])))
            continue
        if sec >= pts[-1][0]:
            out.append(int(round(pts[-1][1])))
            continue
        while idx + 1 < n_pts and pts[idx + 1][0] < sec:
            idx += 1
        t0, v0 = pts[idx]
        t1, v1 = pts[idx + 1]
        if t1 == t0:
            out.append(int(round(v1)))
        else:
            ratio = (sec - t0) / float(t1 - t0)
            out.append(int(round(v0 + (v1 - v0) * ratio)))
    return out


def _recalc_segment_stats(doc: dict[str, Any], segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tl = doc.get("timeline", {})
    elapsed_sec: list[int] = tl.get("elapsedSec", [])
    viewers: list[int] = tl.get("viewers", [])
    chats_total: list[int] = tl.get("chatsTotal", [])
    highlights: list[dict[str, Any]] = doc.get("highlights", [])

    rebuilt: list[dict[str, Any]] = []
    for seg in segments:
        s_start = int(seg["startSec"])
        s_end = int(seg["endSec"])
        seg_viewers = [
            viewers[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end and i < len(viewers) and viewers[i] > 0
        ]
        seg_chats = [
            chats_total[i]
            for i, sec in enumerate(elapsed_sec)
            if s_start <= sec <= s_end and i < len(chats_total)
        ]
        seg_hl_count = sum(1 for h in highlights if s_start <= int(h.get("peakSec", -1)) <= s_end)

        rebuilt.append(
            {
                "startSec": s_start,
                "endSec": s_end,
                "durationSec": max(0, s_end - s_start),
                "title": str(seg.get("title") or doc.get("title") or "제목 없음"),
                "category": str(seg.get("category") or "카테고리 없음"),
                "categoryType": str(seg.get("categoryType") or "ETC"),
                "avgViewers": int(round(sum(seg_viewers) / len(seg_viewers))) if seg_viewers else 0,
                "peakViewers": max(seg_viewers) if seg_viewers else 0,
                "avgChatsPerMin": round(sum(seg_chats) / len(seg_chats), 1) if seg_chats else 0.0,
                "peakChatsPerMin": max(seg_chats) if seg_chats else 0,
                "highlightCount": seg_hl_count,
            }
        )
    return rebuilt


def load_patch_file(patch_path: Path) -> dict[str, Any]:
    raw = json.loads(patch_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("보정 파일의 최상위 구조는 JSON 객체({ ... })여야 합니다.")
    return raw


def apply_manual_patch(doc: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """방송 JSON 문서에 수동 보정 내용을 적용한 새 문서를 반환합니다."""
    out = copy.deepcopy(doc)
    tl = out.setdefault("timeline", {})
    elapsed_sec: list[int] = tl.get("elapsedSec", [])
    duration_sec = int(out.get("durationSec") or (elapsed_sec[-1] if elapsed_sec else 0))

    if patch.get("title"):
        out["title"] = str(patch["title"]).strip()

    if patch.get("videoNo") is not None:
        vno = str(patch["videoNo"]).strip()
        out["vod"] = {"videoNo": vno or None, "available": bool(vno)}

    notes: list[str] = []
    if out.get("sourceNote"):
        notes.append(str(out["sourceNote"]).strip())

    # 1. 시청자 수 수동 보정
    v_patch = patch.get("viewers")
    if isinstance(v_patch, dict):
        v_sum = out.setdefault("summary", {}).setdefault("viewers", {})
        points = v_patch.get("points")
        if isinstance(points, list) and len(points) > 0 and elapsed_sec:
            interp = _interpolate_viewers(elapsed_sec, points)
            tl["viewers"] = interp
            pos = [v for v in interp if v > 0]
            if pos:
                peak_v = max(interp)
                peak_idx = interp.index(peak_v)
                v_sum["avg"] = int(round(sum(pos) / len(pos)))
                v_sum["median"] = int(round(calc_median(pos)))
                v_sum["peak"] = int(peak_v)
                v_sum["peakAtSec"] = int(elapsed_sec[peak_idx])
                v_sum["peakAtRealTime"] = _elapsed_to_realtime(out, int(elapsed_sec[peak_idx]))

        # 명시적 요약 수치 덮어쓰기 (points 없이 avg/peak만 입력해도 동작)
        if v_patch.get("avg") is not None:
            v_sum["avg"] = max(0, int(round(float(v_patch["avg"]))))
        if v_patch.get("median") is not None:
            v_sum["median"] = max(0, int(round(float(v_patch["median"]))))
        elif v_patch.get("avg") is not None and not v_sum.get("median"):
            v_sum["median"] = v_sum["avg"]
        if v_patch.get("peak") is not None:
            v_sum["peak"] = max(0, int(round(float(v_patch["peak"]))))
        if v_patch.get("peakAt") is not None:
            p_sec = parse_elapsed_seconds(v_patch["peakAt"])
            v_sum["peakAtSec"] = p_sec
            v_sum["peakAtRealTime"] = _elapsed_to_realtime(out, p_sec)
        if v_patch.get("peakAtRealTime"):
            v_sum["peakAtRealTime"] = str(v_patch["peakAtRealTime"]).strip()

        v_sum["isEstimated"] = True
        v_note = str(v_patch.get("sourceNote") or "시청자 수는 외부 통계 참고 수동 보정(추정) 값입니다.").strip()
        if v_note and v_note not in notes:
            notes.append(v_note)

    # 2. 게임 · 방제 구간 수동 보정
    seg_patch = patch.get("segments")
    if isinstance(seg_patch, list) and len(seg_patch) > 0:
        parsed_segs: list[dict[str, Any]] = []
        for raw_seg in seg_patch:
            if not isinstance(raw_seg, dict):
                continue
            start_val = raw_seg.get("start", raw_seg.get("startSec", 0))
            s_sec = parse_elapsed_seconds(start_val)
            e_val = raw_seg.get("end", raw_seg.get("endSec"))
            e_sec = parse_elapsed_seconds(e_val) if e_val is not None else None
            parsed_segs.append(
                {
                    "startSec": s_sec,
                    "endSec": e_sec,
                    "category": str(raw_seg.get("category") or "카테고리 없음").strip(),
                    "title": str(raw_seg.get("title") or out.get("title") or "제목 없음").strip(),
                    "categoryType": str(raw_seg.get("categoryType") or ("TALK" if str(raw_seg.get("category", "")).lower() == "talk" else "GAME")).strip(),
                }
            )
        parsed_segs.sort(key=lambda s: s["startSec"])
        for i, seg in enumerate(parsed_segs):
            if seg["endSec"] is None:
                if i + 1 < len(parsed_segs):
                    seg["endSec"] = max(seg["startSec"], parsed_segs[i + 1]["startSec"])
                else:
                    seg["endSec"] = max(seg["startSec"], duration_sec)
        out["segments"] = _recalc_segment_stats(out, parsed_segs)
    elif isinstance(v_patch, dict) and isinstance(v_patch.get("points"), list) and out.get("segments"):
        # 시청자 시계열만 보정했더라도 기존 구간의 평균/최고 시청자 통계 자동 재계산
        out["segments"] = _recalc_segment_stats(out, out["segments"])

    if patch.get("sourceNote"):
        top_note = str(patch["sourceNote"]).strip()
        if top_note and top_note not in notes:
            notes.append(top_note)

    if notes:
        out["sourceNote"] = " · ".join(notes)

    return out
