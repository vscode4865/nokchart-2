# -*- coding: utf-8 -*-
"""녹차트 2 실시간 방송 수집·분석·자동 게시 스크립트.

사용 예시:
  # PC에서 방송 볼 때 1회 기록 후 자동 분석 (기본)
  python scripts/record_live.py --once

  # 방송 종료 후 자동으로 GitHub Pages에 푸시까지 수행
  python scripts/record_live.py --once --push

  # 24시간 클라우드 서버용 상시 감시 데몬 모드
  python scripts/record_live.py --daemon --push
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import secrets
import shutil
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.nokchart_core.analyzer import (
    KST,
    analyze_recording_dir,
    save_broadcast_and_update_catalog,
)
from scripts.nokchart_core.chzzk_api import (
    ChzzkApiError,
    ChzzkChatClient,
    LiveStatus,
    fetch_live_detail,
    fetch_live_status,
    fetch_recent_videos,
)
from scripts.nokchart_core.config_loader import CollectorSettings, load_settings
from scripts.nokchart_core.publisher import publish_data_to_git

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("nokchart.record")


def _parse_open_date(open_date_str: str | None) -> datetime | None:
    if not open_date_str:
        return None
    s = open_date_str.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s)
        return dt.astimezone(KST) if dt.tzinfo else dt.replace(tzinfo=KST)
    except ValueError:
        return None


def _is_quiet_hour(now_kst: datetime, quiet_hours: tuple[int, int] | None) -> bool:
    if not quiet_hours:
        return False
    start_h, end_h = quiet_hours
    h = now_kst.hour
    if start_h < end_h:
        return start_h <= h < end_h
    return h >= start_h or h < end_h


def _compute_idle_sleep(settings: CollectorSettings) -> float:
    now_kst = datetime.now(KST)
    base = settings.quiet_poll_sec if _is_quiet_hour(now_kst, settings.quiet_hours) else settings.idle_poll_sec
    jitter = random.uniform(-settings.idle_jitter_sec, settings.idle_jitter_sec) if settings.idle_jitter_sec > 0 else 0.0
    return max(30.0, base + jitter)


async def _find_matching_vod(
    client: httpx.AsyncClient,
    channel_id: str,
    started_at: datetime,
    live_title: str,
) -> str | None:
    """방송 종료 후 최근 다시보기 목록에서 해당 방송의 videoNo를 찾습니다."""
    try:
        videos = await fetch_recent_videos(client, channel_id, size=10)
    except Exception as exc:
        logger.warning("다시보기(VOD) 목록 조회 실패: %s", exc)
        return None

    target_date = started_at.astimezone(KST).strftime("%Y-%m-%d")
    for v in videos:
        pub = str(v.get("publishDate") or v.get("liveOpenDate") or "")
        title = str(v.get("videoTitle") or "")
        vno = v.get("videoNo")
        if not vno:
            continue
        if target_date in pub or (live_title and live_title in title):
            return str(vno)
    return None


async def _sleep_or_stop(stop_event: asyncio.Event, seconds: float) -> bool:
    """stop_event가 울리면 True, 시간 만료면 False를 반환합니다."""
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=max(0.1, seconds))
        return True
    except asyncio.TimeoutError:
        return False


async def record_one_broadcast(
    client: httpx.AsyncClient,
    settings: CollectorSettings,
    initial_status: LiveStatus,
    global_stop: asyncio.Event,
    enable_push: bool,
    dry_run_push: bool = False,
) -> Path | None:
    """열린 방송 1건을 종료될 때까지 기록하고 JSON 생성 및 선택적 GitHub 푸시를 수행합니다."""
    # live-detail로 정확한 방송 시작 시각(openDate) 보강 시도
    detail = initial_status
    try:
        detail = await fetch_live_detail(client, settings.channel_id)
    except Exception as exc:
        logger.debug("live-detail 조회 생략(live-status 사용): %s", exc)

    now_kst = datetime.now(KST)
    started_at = _parse_open_date(detail.open_date) or now_kst
    # openDate가 현재보다 24시간 이상 과거면 비정상 값으로 보고 현재 시각 사용
    if abs((now_kst - started_at).total_seconds()) > 86400:
        started_at = now_kst

    started_ms = int(started_at.timestamp() * 1000)
    broadcast_id = started_at.strftime("%Y-%m-%d_%H-%M-%S")
    session_dir = settings.log_dir / broadcast_id
    session_dir.mkdir(parents=True, exist_ok=True)

    session_salt = secrets.token_hex(16)
    session_info: dict[str, Any] = {
        "broadcastId": broadcast_id,
        "channelId": settings.channel_id,
        "channelName": settings.channel_name,
        "liveId": detail.live_id or initial_status.live_id,
        "startedAt": started_at.isoformat(timespec="seconds"),
        "startedAtMs": started_ms,
        "title": detail.title or initial_status.title,
        "category": detail.category or initial_status.category,
        "adult": bool(detail.adult),
        "source": "live",
        "videoNo": None,
    }
    session_file = session_dir / "session.json"
    meta_file = session_dir / "meta.jsonl"
    chat_file = session_dir / "chat.jsonl"
    session_file.write_text(json.dumps(session_info, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info(
        "방송 기록 시작: [%s] %s (%s) | 시청자 %d명",
        broadcast_id,
        session_info["title"] or "제목 없음",
        session_info["category"],
        detail.concurrent_viewers,
    )
    if detail.adult:
        logger.warning("성인 제한 방송으로 감지되었습니다. 비로그인 채팅 수신이 제한될 수 있습니다.")

    chat_stop = asyncio.Event()
    chat_count = 0
    meta_count = 0
    session_emote_urls: dict[str, str] = {}
    emotes_file = session_dir / "emotes.json"
    if emotes_file.exists():
        try:
            loaded_em = json.loads(emotes_file.read_text(encoding="utf-8"))
            if isinstance(loaded_em, dict):
                session_emote_urls.update({str(k): str(v) for k, v in loaded_em.items()})
        except Exception:
            pass
    meta_fh = meta_file.open("a", encoding="utf-8")
    chat_fh = chat_file.open("a", encoding="utf-8")
    write_lock = asyncio.Lock()

    async def on_chat(msg_time_ms: int, text: str, user_hash: str | None) -> None:
        nonlocal chat_count
        elapsed_s = max(0.0, round((msg_time_ms - started_ms) / 1000.0, 2))
        rec: dict[str, Any] = {"ms": msg_time_ms, "e": elapsed_s, "t": text}
        if user_hash:
            rec["u"] = user_hash
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
        async with write_lock:
            chat_fh.write(line)
            chat_count += 1
            if chat_count % 25 == 0:
                chat_fh.flush()

    async def on_emojis(found: dict[str, str]) -> None:
        changed = False
        for code, url in found.items():
            if session_emote_urls.get(code) != url:
                session_emote_urls[code] = url
                changed = True
        if changed:
            async with write_lock:
                emotes_file.write_text(
                    json.dumps(session_emote_urls, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8",
                )

    active_chat_cid: str | None = detail.chat_channel_id or initial_status.chat_channel_id
    active_chat_client: ChzzkChatClient | None = None
    chat_task: asyncio.Task[None] | None = None

    # 3단계: 시청자 수 기반 "논리적 좀비" 감시 기준
    logical_zombie_min_viewers = 100
    logical_zombie_silence_sec = 180.0
    logical_zombie_cooldown_sec = 240.0
    last_forced_reconnect = 0.0

    def start_chat_task(cid: str) -> None:
        nonlocal chat_task, chat_stop, active_chat_client
        chat_stop = asyncio.Event()
        ws_client = ChzzkChatClient(
            client=client,
            chat_channel_id=cid,
            session_salt=session_salt,
            enable_participant_count=settings.enable_participant_count,
            on_chat=on_chat,
            on_emojis=on_emojis,
            stop_event=chat_stop,
        )
        active_chat_client = ws_client
        chat_task = asyncio.create_task(ws_client.run())

    if active_chat_cid:
        start_chat_task(active_chat_cid)
    else:
        logger.warning("초기 chatChannelId가 비어 있어 폴링 중 획득을 대기합니다.")

    closed_since: float | None = None
    last_title = session_info["title"]
    last_adult = bool(detail.adult)
    error_backoff = float(settings.live_poll_sec)
    ended_naturally = False

    try:
        while not global_stop.is_set():
            poll_started = time.monotonic()
            try:
                st = await fetch_live_status(client, settings.channel_id)
                error_backoff = float(settings.live_poll_sec)

                if st.status == "OPEN":
                    closed_since = None
                    now_s = int(max(0.0, time.time() - started_at.timestamp()))
                    meta_row = {
                        "elapsedSec": now_s,
                        "realTime": datetime.now(KST).strftime("%H:%M"),
                        "viewers": st.concurrent_viewers,
                        "title": st.title,
                        "category": st.category,
                        "categoryType": st.category_type,
                        "adult": bool(st.adult),
                    }
                    meta_fh.write(json.dumps(meta_row, ensure_ascii=False, separators=(",", ":")) + "\n")
                    meta_fh.flush()
                    meta_count += 1
                    if st.title:
                        last_title = st.title
                    if bool(st.adult) != last_adult:
                        was_adult = last_adult
                        logger.info(
                            "연령 제한 상태 변경 감지 [%s] 경과 %d분: %s -> %s",
                            broadcast_id,
                            now_s // 60,
                            "연령 제한(19+)" if was_adult else "전체",
                            "연령 제한(19+)" if st.adult else "전체",
                        )
                        last_adult = bool(st.adult)
                        # 연령 제한이 해제되면 대기 중인 채팅 재접속을 즉시 재시도
                        if was_adult and not st.adult and active_chat_client is not None:
                            active_chat_client.request_reconnect("adult_disabled")

                    if meta_count % 30 == 1:  # 약 5분마다 진행 로그
                        logger.info(
                            "기록 중 [%s] 경과 %d분 | 시청자 %d명 | 누적 채팅 %d건 | %s (%s)",
                            broadcast_id,
                            now_s // 60,
                            st.concurrent_viewers,
                            chat_count,
                            st.title,
                            st.category,
                        )

                    # 방폭 후 재방 등으로 chatChannelId가 바뀌었으면 채팅 소켓 재연결
                    if st.chat_channel_id and st.chat_channel_id != active_chat_cid:
                        logger.info("chatChannelId 변경 감지 (%s -> %s), 채팅 재연결", active_chat_cid, st.chat_channel_id)
                        active_chat_cid = st.chat_channel_id
                        chat_stop.set()
                        if chat_task:
                            chat_task.cancel()
                            try:
                                await chat_task
                            except asyncio.CancelledError:
                                pass
                        start_chat_task(active_chat_cid)
                    # 4단계 Watchdog: chat_task가 예기치 않게 종료되었으면 즉시 자동 재기동
                    elif active_chat_cid and (chat_task is None or chat_task.done()):
                        dead_err = None
                        if chat_task is not None and not chat_task.cancelled():
                            try:
                                dead_err = chat_task.exception()
                            except Exception:
                                pass
                        logger.warning(
                            "채팅 수집 태스크 중단 감지 (오류=%s) - 즉시 재기동합니다.",
                            dead_err,
                        )
                        start_chat_task(active_chat_cid)
                    # 3단계: 시청자 수 기반 논리적 좀비 감지 (PONG은 오는데 채팅만 멈춘 상태)
                    elif (
                        active_chat_client is not None
                        and active_chat_client.is_connected
                        and not st.adult
                        and st.concurrent_viewers >= logical_zombie_min_viewers
                    ):
                        now_mono = time.monotonic()
                        chat_silence = now_mono - active_chat_client.last_chat_monotonic
                        if (
                            chat_silence >= logical_zombie_silence_sec
                            and (now_mono - last_forced_reconnect) >= logical_zombie_cooldown_sec
                        ):
                            logger.warning(
                                "논리적 좀비 의심 감지 (시청자 %d명, %.0f초간 일반 채팅 수신 없음) - 새 토큰으로 강제 재접속합니다.",
                                st.concurrent_viewers,
                                chat_silence,
                            )
                            last_forced_reconnect = now_mono
                            active_chat_client.request_reconnect("logical_zombie")
                else:
                    if closed_since is None:
                        closed_since = time.monotonic()
                        logger.info(
                            "방송 종료(CLOSE) 감지 - 재방 여부 확인을 위해 %d초 유예 대기합니다.",
                            settings.close_grace_sec,
                        )
                    else:
                        waited = time.monotonic() - closed_since
                        if waited >= settings.close_grace_sec:
                            logger.info("유예 시간(%d초) 경과 - 방송 종료로 확정합니다.", settings.close_grace_sec)
                            ended_naturally = True
                            break

            except ChzzkApiError as exc:
                if exc.status_code in (429, 403):
                    error_backoff = min(max(error_backoff * 2.0, 60.0), 600.0)
                    logger.warning("API 제한 응답(%s) - %.0f초 대기 후 재시도", exc, error_backoff)
                else:
                    error_backoff = min(max(error_backoff * 1.5, 20.0), 180.0)
                    logger.warning("폴링 일시 오류(%s) - %.0f초 후 재시도", exc, error_backoff)
                if await _sleep_or_stop(global_stop, error_backoff):
                    break
                continue
            except Exception as exc:
                error_backoff = min(max(error_backoff * 1.5, 20.0), 180.0)
                logger.warning("예기치 않은 폴링 오류(%s) - %.0f초 후 재시도", exc, error_backoff)
                if await _sleep_or_stop(global_stop, error_backoff):
                    break
                continue

            elapsed_loop = time.monotonic() - poll_started
            sleep_sec = max(1.0, settings.live_poll_sec - elapsed_loop)
            if await _sleep_or_stop(global_stop, sleep_sec):
                break
    finally:
        chat_stop.set()
        if chat_task:
            chat_task.cancel()
            try:
                await chat_task
            except asyncio.CancelledError:
                pass
        meta_fh.flush()
        chat_fh.flush()
        meta_fh.close()
        chat_fh.close()

    if meta_count == 0 and chat_count == 0:
        logger.warning("기록된 데이터가 없어 분석을 건너뜁니다.")
        return None

    # 정상 종료 시 잠시 대기 후 다시보기(VOD) videoNo 자동 매칭 시도
    video_no: str | None = None
    if ended_naturally and settings.vod_lookup_delay_sec > 0 and not global_stop.is_set():
        logger.info("다시보기(VOD) 생성 확인을 위해 %d초 대기합니다...", settings.vod_lookup_delay_sec)
        await _sleep_or_stop(global_stop, settings.vod_lookup_delay_sec)
    if not global_stop.is_set():
        video_no = await _find_matching_vod(client, settings.channel_id, started_at, last_title)
        if video_no:
            session_info["videoNo"] = video_no
            session_file.write_text(json.dumps(session_info, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info("다시보기(VOD) 자동 연결 완료: videoNo=%s", video_no)

    if session_emote_urls:
        emotes_file.write_text(
            json.dumps(session_emote_urls, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    logger.info("수집 종료 (메타 %d건, 채팅 %d건, 이모지 %d종). 차트 JSON 분석을 시작합니다...", meta_count, chat_count, len(session_emote_urls))
    doc = analyze_recording_dir(session_dir, settings, video_no_override=video_no)
    touched = save_broadcast_and_update_catalog(doc, settings, extra_emote_urls=session_emote_urls)
    logger.info(
        "차트 생성 완료: %s (하이라이트 %d개, 평균 시청자 %d명, 총 채팅 %d건)",
        touched[0].name,
        doc["summary"]["chat"]["highlightCount"],
        doc["summary"]["viewers"]["avg"],
        doc["summary"]["chat"]["total"],
    )

    if enable_push:
        msg = f"data: {doc['date']} 방송 기록 추가 ({doc['title'][:40]})"
        publish_data_to_git(settings, touched, msg, dry_run=dry_run_push)

    if settings.delete_raw_after_analyze:
        shutil.rmtree(session_dir, ignore_errors=True)
        logger.info("임시 원시 로그 폴더 삭제 완료: %s", session_dir)

    return touched[0]


async def run_collector(
    settings: CollectorSettings,
    daemon: bool,
    enable_push: bool,
    dry_run_push: bool,
) -> None:
    if not settings.channel_id:
        raise RuntimeError("CHANNEL_ID가 비어 있습니다. assets/js/config.js 또는 collector.env를 확인하세요.")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _handle_stop() -> None:
        if not stop_event.is_set():
            logger.info("종료 신호 수신 - 현재까지 기록된 데이터를 안전하게 저장하고 종료합니다...")
            stop_event.set()

    def _win_sigint_handler(_signum: int, _frame: Any) -> None:
        if stop_event.is_set():
            raise KeyboardInterrupt
        loop.call_soon_threadsafe(_handle_stop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_stop)
        except NotImplementedError:
            if sig == signal.SIGINT:
                signal.signal(signal.SIGINT, _win_sigint_handler)

    mode_label = "24시간 상시 감시(daemon)" if daemon else "1회 기록(once)"
    logger.info(
        "녹차트 2 수집기 시작 | 채널: %s (%s) | 모드: %s | 대기 폴링: %ds (±%ds) | 방송 중: %ds | 자동 푸시: %s",
        settings.channel_name,
        settings.channel_id,
        mode_label,
        settings.idle_poll_sec,
        settings.idle_jitter_sec,
        settings.live_poll_sec,
        "ON" if enable_push else "OFF",
    )

    error_backoff = 60.0
    async with httpx.AsyncClient(follow_redirects=True) as client:
        try:
            while not stop_event.is_set():
                try:
                    st = await fetch_live_status(client, settings.channel_id)
                    error_backoff = 60.0
                except ChzzkApiError as exc:
                    wait_s = min(error_backoff, 900.0)
                    logger.warning("방송 상태 확인 오류(%s) - %.0f초 후 재시도", exc, wait_s)
                    error_backoff = min(error_backoff * 2.0, 900.0)
                    if await _sleep_or_stop(stop_event, wait_s):
                        break
                    continue
                except Exception as exc:
                    wait_s = min(error_backoff, 900.0)
                    logger.warning("네트워크 오류(%s) - %.0f초 후 재시도", exc, wait_s)
                    error_backoff = min(error_backoff * 2.0, 900.0)
                    if await _sleep_or_stop(stop_event, wait_s):
                        break
                    continue

                if st.status == "OPEN":
                    await record_one_broadcast(
                        client=client,
                        settings=settings,
                        initial_status=st,
                        global_stop=stop_event,
                        enable_push=enable_push,
                        dry_run_push=dry_run_push,
                    )
                    if not daemon or stop_event.is_set():
                        break
                    # 방송 종료 직후 과도한 재조회 방지
                    if await _sleep_or_stop(stop_event, 60.0):
                        break
                else:
                    sleep_s = _compute_idle_sleep(settings)
                    logger.info("방송 오프라인 상태 - %.0f초 후 다시 확인합니다. (중지: Ctrl+C)", sleep_s)
                    if await _sleep_or_stop(stop_event, sleep_s):
                        break
        except KeyboardInterrupt:
            stop_event.set()


def main() -> None:
    parser = argparse.ArgumentParser(description="녹차트 2 치지직 실시간 방송 수집·분석기")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="방송 1회 기록·분석 후 종료 (PC 기본 모드)")
    mode.add_argument("--daemon", action="store_true", help="24시간 상시 감시 모드 (클라우드 서버용)")
    parser.add_argument("--push", action="store_true", help="방송 종료·분석 후 GitHub에 자동 커밋/푸시")
    parser.add_argument("--no-push", action="store_true", help="collector.env의 AUTO_GIT_PUSH를 무시하고 푸시 끄기")
    parser.add_argument("--dry-run-push", action="store_true", help="실제 git push 대신 대상 파일만 로그로 확인")
    parser.add_argument("--channel", type=str, default=None, help="임시 테스트용 치지직 채널 ID (config.js를 건드리지 않음)")
    parser.add_argument("--name", type=str, default=None, help="임시 테스트용 채널 표시 이름")
    parser.add_argument("--env", type=Path, default=None, help="사용자 지정 collector.env 경로")
    args = parser.parse_args()

    settings = load_settings(env_path=args.env) if args.env else load_settings()
    if args.channel:
        settings.channel_id = args.channel.strip()
    if args.name:
        settings.channel_name = args.name.strip()
    daemon_mode = bool(args.daemon)
    enable_push = (settings.auto_git_push or args.push) and not args.no_push

    try:
        asyncio.run(
            run_collector(
                settings=settings,
                daemon=daemon_mode,
                enable_push=enable_push,
                dry_run_push=args.dry_run_push,
            )
        )
    except KeyboardInterrupt:
        logger.info("사용자 요청으로 종료했습니다.")


if __name__ == "__main__":
    main()
