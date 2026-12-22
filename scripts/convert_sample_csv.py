# -*- coding: utf-8 -*-
"""
첨부해주신 기존 녹차트 CSV 3종(시청자수, 전체채팅, 하이라이트)을
새 녹차트(v2) JSON 스키마로 변환하는 스크립트입니다.

실행 방법:
  python scripts/convert_sample_csv.py
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPLOAD_DIR = Path(
    r"C:\Users\write\.gemini\antigravity\brain\9c318e48-891b-4990-9adc-a890a6859517\.user_uploaded"
)

VIEWER_CSV = UPLOAD_DIR / "media_1797851748138_0fba1b3e.csv"
CHAT_CSV = UPLOAD_DIR / "media_1797851748138_44693e19.csv"
HIGHLIGHT_CSV = UPLOAD_DIR / "media_1797851748138_83b936a3.csv"

BROADCAST_ID = "sample-touhou-ufo"
BROADCAST_DATE = "2026-10-13"  # 동방협회 인정받기 ㅇㅅㅇ;;; 실제 방송 날짜
START_TIME_STR = "19:20:00"
STARTED_AT = f"{BROADCAST_DATE}T{START_TIME_STR}+09:00"

# u-0.png 이미지에서 확인한 방송 제목/카테고리 전환 시각
RAW_SEGMENTS = [
    {
        "startSec": 17,
        "endSec": 2468,
        "title": "치하 반갑습니다 ㅇㅅㅇ;;",
        "category": "talk",
        "categoryType": "TALK",
    },
    {
        "startSec": 2468,
        "endSec": 21925,
        "title": "동방협회 인정받기 ㅇㅅㅇ;;;",
        "category": "동방성련선 ~ Undefined Fantastic Object.",
        "categoryType": "GAME",
    },
]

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


def parse_tokens(text: str) -> list[dict]:
    """채팅 텍스트를 일반 텍스트와 이모티콘 토큰으로 분리합니다."""
    tokens = []
    parts = TOKEN_SPLIT_RE.split(text)
    for part in parts:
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


def extract_word_and_emote_counts(highlights: list[dict]) -> tuple[list[dict], list[dict]]:
    """하이라이트 대표 문구 기준 상위 단어/이모티콘을 가볍게 집계합니다."""
    word_counter: Counter[str] = Counter()
    emote_counter: Counter[str] = Counter()

    for h in highlights:
        for sample in h["samples"]:
            for tok in sample["tokens"]:
                if tok["type"] == "emote":
                    emote_counter[tok["id"]] += 1
                else:
                    cleaned = re.sub(r"[^가-힣a-zA-Z0-9\s]", " ", tok["value"])
                    for w in cleaned.split():
                        if len(w) < 2:
                            continue
                        if w in STOPWORDS:
                            continue
                        if re.fullmatch(r"[ㅋㅎㅠㅜㄷㄱㄴㅇㅈㅂ]+", w):
                            continue
                        word_counter[w] += 1

    top_tokens = [{"token": k, "count": v} for k, v in word_counter.most_common(20)]
    top_emotes = [{"id": k, "count": v} for k, v in emote_counter.most_common(20)]
    return top_tokens, top_emotes


def calc_median(values: list[int | float]) -> float:
    if not values:
        return 0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return round(float(s[mid]), 1)
    return round((s[mid - 1] + s[mid]) / 2.0, 1)


def main() -> None:
    # 1. 시청자 수 CSV 읽기
    viewers: list[int] = []
    elapsed_sec: list[int] = []
    real_times: list[str] = []
    with VIEWER_CSV.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            elapsed_sec.append(int(float(row["경과시간(초)"])))
            real_times.append(row["실제시간"].strip())
            viewers.append(int(float(row["시청자수"])))

    # 2. 채팅 및 반응 단어 CSV 읽기
    chats_total: list[int] = []
    rx_laugh: list[int] = []
    rx_question: list[int] = []
    rx_sorry: list[int] = []
    rx_hype: list[int] = []
    rx_shock: list[int] = []

    with CHAT_CSV.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            chats_total.append(int(float(row["전체채팅"])))
            rx_laugh.append(int(float(row["ㅋㅋ"])))
            rx_question.append(int(float(row["?"])))
            rx_sorry.append(int(float(row["ㅈㅅ"])))
            rx_hype.append(int(float(row["캬"])))
            rx_shock.append(int(float(row["ㄷㄷ/헉"])))

    assert len(elapsed_sec) == len(chats_total), "시청자수/채팅 CSV 길이가 다릅니다."

    reactions = {
        "laugh": rx_laugh,
        "question": rx_question,
        "sorry": rx_sorry,  # 원본 CSV의 기존 'ㅈㅅ' 시계열
        "hype": rx_hype,
        "shock": rx_shock,
        "gguk_sorry": None,  # 꺼억/아죄송 신설 항목 (샘플 CSV에는 10초 시계열 미기록)
        "stay": None,  # ㅇㅆㅂㅅㅇ 신설 항목 (샘플 CSV에는 10초 시계열 미기록)
    }

    # 방송 전체 평균 채팅 (분당)
    positive_chats = [c for c in chats_total if c > 0]
    avg_chat_per_min = round(sum(chats_total) / max(len(chats_total), 1), 1)
    # 10초당 분당 채팅 환산값의 합을 6으로 나누면 근사 전체 채팅 수
    estimated_total_chats = int(round(sum(chats_total) / 6.0))

    positive_viewers = [v for v in viewers if v > 0]
    avg_viewers = int(round(sum(positive_viewers) / max(len(positive_viewers), 1)))
    median_viewers = int(round(calc_median(positive_viewers)))
    peak_viewers = max(viewers) if viewers else 0
    peak_viewers_idx = viewers.index(peak_viewers) if viewers else 0
    peak_viewers_at_sec = elapsed_sec[peak_viewers_idx] if elapsed_sec else 0

    peak_chat = max(chats_total) if chats_total else 0
    peak_chat_idx = chats_total.index(peak_chat) if chats_total else 0
    peak_chat_at_sec = elapsed_sec[peak_chat_idx] if elapsed_sec else 0

    # 3. 하이라이트 CSV 읽기
    highlights: list[dict] = []
    with HIGHLIGHT_CSV.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=1):
            start_s = round(float(row["시작시간(초)"]), 3)
            end_s = round(float(row["종료시간(초)"]), 3)
            peak_score = int(round(float(row["피크점수"])))
            real_time = row["실제시간"].strip()
            raw_content = row["채팅내용"]

            # 구간 내 정점 시각 찾기
            best_i = None
            best_c = -1
            for i, sec in enumerate(elapsed_sec):
                if start_s <= sec <= end_s and chats_total[i] >= best_c:
                    best_c = chats_total[i]
                    best_i = i
            peak_sec = elapsed_sec[best_i] if best_i is not None else int(round((start_s + end_s) / 2))

            # " / "로 대표 문구 분리
            raw_msgs = [m.strip() for m in raw_content.split(" / ") if m.strip()]
            samples = [
                {
                    "text": m,
                    "count": None,  # 샘플 CSV에는 문구별 횟수 미포함
                    "tokens": parse_tokens(m),
                }
                for m in raw_msgs
            ]
            highlights.append(
                {
                    "id": f"h-{idx:03d}",
                    "startSec": start_s,
                    "endSec": end_s,
                    "peakSec": peak_sec,
                    "realTime": real_time,
                    "peakScore": peak_score,
                    "uniqueChatters": None,  # 옵션 기능 (샘플 CSV 미포함)
                    "origin": "auto",
                    "samples": samples,
                    "memo": "",
                    "clipUrl": "",
                }
            )

    # 4. 게임/방제 구간별 요약 계산
    segments: list[dict] = []
    for seg in RAW_SEGMENTS:
        s_start = seg["startSec"]
        s_end = seg["endSec"]
        seg_viewers = [
            viewers[i] for i, sec in enumerate(elapsed_sec) if s_start <= sec <= s_end and viewers[i] > 0
        ]
        seg_chats = [
            chats_total[i] for i, sec in enumerate(elapsed_sec) if s_start <= sec <= s_end
        ]
        seg_hl_count = sum(1 for h in highlights if s_start <= h["peakSec"] <= s_end)

        segments.append(
            {
                "startSec": s_start,
                "endSec": s_end,
                "durationSec": s_end - s_start,
                "title": seg["title"],
                "category": seg["category"],
                "categoryType": seg["categoryType"],
                "avgViewers": int(round(sum(seg_viewers) / len(seg_viewers))) if seg_viewers else 0,
                "peakViewers": max(seg_viewers) if seg_viewers else 0,
                "avgChatsPerMin": round(sum(seg_chats) / len(seg_chats), 1) if seg_chats else 0,
                "peakChatsPerMin": max(seg_chats) if seg_chats else 0,
                "highlightCount": seg_hl_count,
            }
        )

    top_tokens, top_emotes = extract_word_and_emote_counts(highlights)

    duration_sec = max(elapsed_sec[-1] + 5 if elapsed_sec else 0, RAW_SEGMENTS[-1]["endSec"])

    broadcast_doc = {
        "schemaVersion": 2,
        "broadcastId": BROADCAST_ID,
        "date": BROADCAST_DATE,
        "source": "sample_csv",
        "channel": {
            "id": "6e06f5e1907f17eff543abd06cb62891",
            "name": "녹두로",
        },
        "vod": {
            "videoNo": None,
            "available": False,
        },
        "startedAt": STARTED_AT,
        "startTime": START_TIME_STR,
        "durationSec": duration_sec,
        "title": "동방협회 인정받기 ㅇㅅㅇ;;;",
        "summary": {
            "viewers": {
                "avg": avg_viewers,
                "median": median_viewers,
                "peak": peak_viewers,
                "peakAtSec": peak_viewers_at_sec,
                "peakAtRealTime": real_times[peak_viewers_idx] if real_times else "",
            },
            "chat": {
                "total": estimated_total_chats,
                "totalIsEstimated": True,
                "uniqueChatters": None,  # 옵션 기능: 닉네임 없이 인원수만 저장 (샘플 CSV 미포함)
                "avgPerMin": avg_chat_per_min,
                "medianPerMin": calc_median(positive_chats),
                "peakPerMin": peak_chat,
                "peakAtSec": peak_chat_at_sec,
                "peakAtRealTime": real_times[peak_chat_idx] if real_times else "",
                "highlightCount": len(highlights),
            },
        },
        "segments": segments,
        "timeline": {
            "intervalSec": 10,
            "elapsedSec": elapsed_sec,
            "realTime": real_times,
            "viewers": viewers,
            "chatsTotal": chats_total,
            "activeChatters": None,  # 옵션 기능: 10초별 참여 인원수 (샘플 CSV 미포함)
            "reactionRulesVersion": 1,
            "reactions": reactions,
            "reactionNotes": {
                "gguk_sorry": "샘플 CSV에는 10초별 수치가 없습니다.",
                "stay": "샘플 CSV에는 10초별 수치가 없습니다.",
            },
        },
        "highlights": highlights,
        "topTokens": top_tokens,
        "topEmotes": top_emotes,
    }

    catalog_doc = {
        "schemaVersion": 2,
        "channel": {
            "id": "6e06f5e1907f17eff543abd06cb62891",
            "name": "녹두로",
        },
        "updatedAt": "2026-12-22T00:45:00+09:00",
        "broadcasts": [
            {
                "broadcastId": BROADCAST_ID,
                "file": f"data/broadcasts/{BROADCAST_ID}.json",
                "date": BROADCAST_DATE,
                "startTime": START_TIME_STR,
                "durationSec": duration_sec,
                "title": "동방협회 인정받기 ㅇㅅㅇ;;;",
                "categories": [s["category"] for s in segments],
                "source": "sample_csv",
                "videoNo": None,
                "summary": {
                    "avgViewers": avg_viewers,
                    "peakViewers": peak_viewers,
                    "totalChats": estimated_total_chats,
                    "totalIsEstimated": True,
                    "peakChatsPerMin": peak_chat,
                    "avgChatsPerMin": avg_chat_per_min,
                    "highlightCount": len(highlights),
                    "uniqueChatters": None,
                },
            }
        ],
    }

    # 출력 폴더 생성 및 저장
    out_broadcasts = ROOT / "data" / "broadcasts"
    out_broadcasts.mkdir(parents=True, exist_ok=True)

    b_path = out_broadcasts / f"{BROADCAST_ID}.json"
    c_path = ROOT / "data" / "catalog.json"
    bundle_path = ROOT / "data" / "local-bundle.js"

    b_text = json.dumps(broadcast_doc, ensure_ascii=False, separators=(",", ":"))
    c_text = json.dumps(catalog_doc, ensure_ascii=False, indent=2)

    b_path.write_text(b_text, encoding="utf-8")
    c_path.write_text(c_text, encoding="utf-8")

    # file:// 환경(index.html 더블클릭 실행)에서도 오류 없이 열리도록 번들 JS 함께 생성
    bundle_js = (
        "// 자동 생성 파일 (scripts/convert_sample_csv.py)\n"
        "// index.html을 서버 없이 직접 열 때도 샘플 데이터를 볼 수 있게 합니다.\n"
        f"window.NOKCHART_LOCAL_CATALOG = {json.dumps(catalog_doc, ensure_ascii=False)};\n"
        "window.NOKCHART_LOCAL_BROADCASTS = window.NOKCHART_LOCAL_BROADCASTS || {};\n"
        f"window.NOKCHART_LOCAL_BROADCASTS[{json.dumps(BROADCAST_ID)}] = {b_text};\n"
    )
    bundle_path.write_text(bundle_js, encoding="utf-8")

    print(f"저장 완료: {c_path}")
    print(f"저장 완료: {b_path} ({b_path.stat().st_size:,} bytes)")
    print(f"저장 완료: {bundle_path} ({bundle_path.stat().st_size:,} bytes)")
    print(
        f"요약: 구간 {len(elapsed_sec)}개 / 하이라이트 {len(highlights)}개 / "
        f"평균 시청자 {avg_viewers} / 최고 시청자 {peak_viewers} / 최고 채팅 {peak_chat}/분"
    )


if __name__ == "__main__":
    main()
