# -*- coding: utf-8 -*-
"""치지직 공개 웹 API 및 채팅 WebSocket 어댑터 (비로그인 읽기 전용).

수집 계층을 분석·차트 계층과 완전히 분리하여,
추후 치지직 엔드포인트 버전이나 규격이 바뀌어도 이 파일만 수정하면 됩니다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx
import websockets

logger = logging.getLogger("nokchart.chzzk")

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://chzzk.naver.com",
    "Referer": "https://chzzk.naver.com/",
}

EMOTE_CURLY_RE = re.compile(r"\{:([a-zA-Z0-9_]+):\}")


@dataclass
class LiveStatus:
    status: str  # "OPEN" | "CLOSE" | "UNKNOWN"
    live_id: str | None
    title: str
    category: str
    category_type: str
    concurrent_viewers: int
    chat_channel_id: str | None
    open_date: str | None = None
    adult: bool = False


class ChzzkApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def normalize_chzzk_chat_text(raw_msg: str) -> str:
    """치지직 채팅 이모티콘 표기 {:code:} 를 대시보드 표준 :code: 로 정규화합니다."""
    if not raw_msg:
        return ""
    return EMOTE_CURLY_RE.sub(r":\1:", raw_msg).strip()


def extract_emojis_from_extras(raw_extras: Any) -> dict[str, str]:
    """치지직 채팅/VOD 패킷의 extras.emojis 맵({코드: 이미지URL})을 안전하게 추출합니다."""
    if not raw_extras:
        return {}
    data: Any = raw_extras
    if isinstance(raw_extras, str):
        s = raw_extras.strip()
        if not s or "emojis" not in s:
            return {}
        try:
            data = json.loads(s)
        except Exception:
            return {}
    if not isinstance(data, dict):
        return {}
    emojis = data.get("emojis")
    if not isinstance(emojis, dict):
        return {}
    out: dict[str, str] = {}
    for code, url in emojis.items():
        if not isinstance(code, str) or not isinstance(url, str):
            continue
        c = code.strip()
        u = url.strip()
        if c and (u.startswith("https://") or u.startswith("http://")):
            out[c] = u
    return out


def make_ephemeral_user_hash(uid: str | None, session_salt: str) -> str | None:
    """닉네임·ID 원문을 저장하지 않고 세션 내부 인원수 집계용 단방향 해시만 생성합니다."""
    if not uid:
        return None
    digest = hashlib.blake2b(f"{session_salt}:{uid}".encode("utf-8"), digest_size=8).hexdigest()
    return digest


async def _get_json_with_fallback(
    client: httpx.AsyncClient,
    urls: list[str],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    last_err: Exception | None = None
    for url in urls:
        try:
            resp = await client.get(url, params=params, headers=DEFAULT_HEADERS, timeout=12.0)
            if resp.status_code in (429, 403):
                raise ChzzkApiError(f"HTTP {resp.status_code} ({url})", status_code=resp.status_code)
            if resp.status_code == 404:
                last_err = ChzzkApiError(f"HTTP 404 ({url})", status_code=404)
                continue
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, dict):
                return payload
        except ChzzkApiError:
            raise
        except Exception as exc:
            last_err = exc
            continue
    if last_err:
        raise ChzzkApiError(f"치지직 API 요청 실패: {last_err}")
    raise ChzzkApiError("치지직 API 응답을 받지 못했습니다.")


async def fetch_live_status(client: httpx.AsyncClient, channel_id: str) -> LiveStatus:
    """채널의 현재 방송 상태, 시청자 수, 방제, 카테고리, chatChannelId를 조회합니다."""
    urls = [
        f"https://api.chzzk.naver.com/polling/v3.1/channels/{channel_id}/live-status",
        f"https://api.chzzk.naver.com/polling/v2/channels/{channel_id}/live-status",
    ]
    data = await _get_json_with_fallback(client, urls)
    content = data.get("content") or {}

    status = str(content.get("status") or "CLOSE").upper()
    title = str(content.get("liveTitle") or "").strip()
    category = str(
        content.get("liveCategoryValue") or content.get("liveCategory") or ""
    ).strip() or "카테고리 없음"
    category_type = str(content.get("categoryType") or "ETC").strip() or "ETC"
    viewers = int(content.get("concurrentUserCount") or 0)
    chat_channel_id = content.get("chatChannelId")
    live_id = content.get("liveId")
    adult = bool(content.get("adult", False))

    return LiveStatus(
        status=status,
        live_id=str(live_id) if live_id is not None else None,
        title=title,
        category=category,
        category_type=category_type,
        concurrent_viewers=max(0, viewers),
        chat_channel_id=str(chat_channel_id) if chat_channel_id else None,
        adult=adult,
    )


async def fetch_live_detail(client: httpx.AsyncClient, channel_id: str) -> LiveStatus:
    """openDate 등 상세 정보가 필요할 때 live-detail 엔드포인트를 조회합니다."""
    urls = [
        f"https://api.chzzk.naver.com/service/v3/channels/{channel_id}/live-detail",
        f"https://api.chzzk.naver.com/service/v2/channels/{channel_id}/live-detail",
    ]
    data = await _get_json_with_fallback(client, urls)
    content = data.get("content") or {}

    status = str(content.get("status") or "CLOSE").upper()
    title = str(content.get("liveTitle") or "").strip()
    category = str(
        content.get("liveCategoryValue") or content.get("liveCategory") or ""
    ).strip() or "카테고리 없음"
    category_type = str(content.get("categoryType") or "ETC").strip() or "ETC"
    viewers = int(content.get("concurrentUserCount") or 0)
    chat_channel_id = content.get("chatChannelId")
    live_id = content.get("liveId")
    open_date = content.get("openDate")
    adult = bool(content.get("adult", False))

    return LiveStatus(
        status=status,
        live_id=str(live_id) if live_id is not None else None,
        title=title,
        category=category,
        category_type=category_type,
        concurrent_viewers=max(0, viewers),
        chat_channel_id=str(chat_channel_id) if chat_channel_id else None,
        open_date=str(open_date) if open_date else None,
        adult=adult,
    )


async def fetch_chat_access_token(client: httpx.AsyncClient, chat_channel_id: str) -> str:
    """비로그인 읽기 전용 채팅 WebSocket 접속 토큰을 발급받습니다."""
    url = "https://comm-api.game.naver.com/nng_main/v1/chats/access-token"
    data = await _get_json_with_fallback(
        client,
        [url],
        params={"channelId": chat_channel_id, "chatType": "STREAMING"},
    )
    content = data.get("content") or {}
    token = content.get("accessToken")
    if not token:
        raise ChzzkApiError("채팅 accessToken이 응답에 없습니다 (성인 제한 또는 비공개 방송일 수 있음).")
    return str(token)


async def fetch_recent_videos(
    client: httpx.AsyncClient,
    channel_id: str,
    size: int = 10,
) -> list[dict[str, Any]]:
    """채널의 최근 다시보기(VOD) 목록을 조회합니다."""
    url = f"https://api.chzzk.naver.com/service/v1/channels/{channel_id}/videos"
    data = await _get_json_with_fallback(
        client,
        [url],
        params={"sortType": "LATEST", "pagingType": "PAGE", "page": 0, "size": size},
    )
    content = data.get("content") or {}
    items = content.get("data") or []
    return items if isinstance(items, list) else []


async def fetch_video_detail(client: httpx.AsyncClient, video_no: str | int) -> dict[str, Any]:
    """특정 다시보기(VOD)의 메타데이터(제목, 날짜, 길이, 카테고리 등)를 조회합니다."""
    urls = [
        f"https://api.chzzk.naver.com/service/v3/videos/{video_no}",
        f"https://api.chzzk.naver.com/service/v2/videos/{video_no}",
    ]
    data = await _get_json_with_fallback(client, urls)
    content = data.get("content")
    if not isinstance(content, dict):
        raise ChzzkApiError(f"VOD({video_no}) 정보를 찾지 못했습니다.")
    return content


async def fetch_vod_chats(
    client: httpx.AsyncClient,
    video_no: str | int,
    session_salt: str,
    enable_participant_count: bool = True,
    progress_cb: Callable[[int, int], None] | None = None,
    emote_urls_out: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """다시보기(VOD) 전체 일반 채팅을 시간순으로 수집합니다(닉네임·ID·후원 제외)."""
    url = f"https://api.chzzk.naver.com/service/v1/videos/{video_no}/chats"
    chats: list[dict[str, Any]] = []
    next_offset: int | None = 0
    seen_offsets: set[int] = set()
    page = 0

    while next_offset is not None:
        if next_offset in seen_offsets:
            break
        seen_offsets.add(next_offset)

        data = await _get_json_with_fallback(
            client,
            [url],
            params={"playerMessageTime": next_offset},
        )
        content = data.get("content") or {}
        batch = content.get("videoChats") or []

        for item in batch:
            # messageTypeCode == 1: 일반 채팅만 수집 (10=후원 등 제외)
            msg_type = item.get("messageTypeCode")
            if msg_type is not None and int(msg_type) != 1:
                continue
            raw_text = str(item.get("content") or "")
            text = normalize_chzzk_chat_text(raw_text)
            if not text:
                continue
            if emote_urls_out is not None:
                found_emojis = extract_emojis_from_extras(item.get("extras"))
                if found_emojis:
                    emote_urls_out.update(found_emojis)
            offset_ms = int(item.get("playerMessageTime") or 0)
            uid = item.get("userIdHash")
            uh = make_ephemeral_user_hash(str(uid), session_salt) if (enable_participant_count and uid) else None
            chats.append(
                {
                    "offsetMs": max(0, offset_ms),
                    "text": text,
                    "u": uh,
                }
            )

        page += 1
        if progress_cb and page % 10 == 0:
            progress_cb(page, len(chats))

        next_val = content.get("nextPlayerMessageTime")
        if next_val is None or int(next_val) <= next_offset:
            break
        next_offset = int(next_val)
        # 서버 부하 방지를 위한 짧은 간격
        await asyncio.sleep(0.15)

    return chats


class ChzzkChatClient:
    """치지직 실시간 채팅 WebSocket 클라이언트 (읽기 전용, 자동 재접속)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        chat_channel_id: str,
        session_salt: str,
        enable_participant_count: bool,
        on_chat: Callable[[int, str, str | None], Awaitable[None]],
        stop_event: asyncio.Event,
        on_emojis: Callable[[dict[str, str]], Awaitable[None]] | None = None,
    ) -> None:
        self.client = client
        self.chat_channel_id = chat_channel_id
        self.session_salt = session_salt
        self.enable_participant_count = enable_participant_count
        self.on_chat = on_chat
        self.on_emojis = on_emojis
        self.stop_event = stop_event
        self._server_index = random.randint(1, 10)

    def _next_ws_url(self) -> str:
        self._server_index = (self._server_index % 10) + 1
        return f"wss://kr-ss{self._server_index}.chat.naver.com/chat"

    async def run(self) -> None:
        backoff = 3.0
        while not self.stop_event.is_set():
            try:
                token = await fetch_chat_access_token(self.client, self.chat_channel_id)
                ws_url = self._next_ws_url()
                logger.info("채팅 WebSocket 연결 시도: %s (cid=%s)", ws_url, self.chat_channel_id)

                connect_kwargs: dict[str, Any] = {
                    "ping_interval": None,
                    "close_timeout": 5,
                    "max_size": 2 * 1024 * 1024,
                }
                # websockets 13+ uses additional_headers, 12 uses extra_headers
                try:
                    ws_ctx = websockets.connect(
                        ws_url,
                        additional_headers={"User-Agent": DEFAULT_HEADERS["User-Agent"], "Origin": "https://chzzk.naver.com"},
                        **connect_kwargs,
                    )
                except TypeError:
                    ws_ctx = websockets.connect(
                        ws_url,
                        extra_headers={"User-Agent": DEFAULT_HEADERS["User-Agent"], "Origin": "https://chzzk.naver.com"},
                        **connect_kwargs,
                    )

                async with ws_ctx as ws:
                    handshake = {
                        "ver": "3",
                        "cmd": 100,
                        "svcid": "game",
                        "cid": self.chat_channel_id,
                        "tid": 1,
                        "bdy": {
                            "uid": None,
                            "devType": 2001,
                            "accTkn": token,
                            "auth": "READ",
                            "libVer": "4.9.3",
                            "osVer": "Windows/10",
                            "devName": "Google Chrome/131.0.0.0",
                            "locale": "ko-KR",
                            "timezone": "Asia/Seoul",
                        },
                    }
                    await ws.send(json.dumps(handshake, ensure_ascii=False))
                    backoff = 3.0
                    logger.info("채팅 WebSocket 연결 완료.")

                    ping_task = asyncio.create_task(self._keepalive_loop(ws))
                    try:
                        await self._recv_loop(ws)
                    finally:
                        ping_task.cancel()
                        try:
                            await ping_task
                        except asyncio.CancelledError:
                            pass

            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self.stop_event.is_set():
                    break
                logger.warning("채팅 연결 중단 (%s) - %.0f초 후 재접속합니다.", exc, backoff)
                try:
                    await asyncio.wait_for(self.stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 1.8, 60.0)

    async def _keepalive_loop(self, ws: Any) -> None:
        while not self.stop_event.is_set():
            await asyncio.sleep(20.0)
            if self.stop_event.is_set():
                break
            try:
                await ws.send(json.dumps({"ver": "3", "cmd": 0}))
            except Exception:
                break

    async def _recv_loop(self, ws: Any) -> None:
        while not self.stop_event.is_set():
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            except asyncio.TimeoutError:
                continue
            except websockets.ConnectionClosed:
                break

            try:
                packet = json.loads(raw)
            except Exception:
                continue

            cmd = packet.get("cmd")
            if cmd == 0:
                await ws.send(json.dumps({"ver": "3", "cmd": 10000}))
                continue

            # 93101: 일반 채팅만 처리 (93102 후원/시스템 메시지는 무시)
            if cmd != 93101:
                continue

            body = packet.get("bdy")
            if not isinstance(body, list):
                continue

            now_ms = int(time.time() * 1000)
            for item in body:
                if not isinstance(item, dict):
                    continue
                # msgTypeCode == 1: 일반 채팅만 허용
                msg_type = item.get("msgTypeCode")
                if msg_type is not None and int(msg_type) != 1:
                    continue
                text = normalize_chzzk_chat_text(str(item.get("msg") or ""))
                if not text:
                    continue
                if self.on_emojis is not None:
                    found_emojis = extract_emojis_from_extras(item.get("extras"))
                    if found_emojis:
                        await self.on_emojis(found_emojis)
                msg_time = int(item.get("msgTime") or now_ms)
                uid = item.get("uid")
                user_hash = (
                    make_ephemeral_user_hash(str(uid), self.session_salt)
                    if (self.enable_participant_count and uid)
                    else None
                )
                await self.on_chat(msg_time, text, user_hash)
