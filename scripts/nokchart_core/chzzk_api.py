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
import socket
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
    schema_warning: str = ""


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
    if "content" not in data:
        raise ChzzkApiError(
            f"live-status 응답 구조 이상 ('content' 키 없음, top_keys={list(data.keys())[:10]})"
        )
    raw_content = data.get("content")
    if raw_content is None:
        return LiveStatus(
            status="CLOSE",
            live_id=None,
            title="",
            category="카테고리 없음",
            category_type="ETC",
            concurrent_viewers=0,
            chat_channel_id=None,
            adult=False,
        )
    if not isinstance(raw_content, dict):
        raise ChzzkApiError(
            f"live-status 응답 구조 이상 (content 타입={type(raw_content).__name__})"
        )
    content = raw_content

    raw_status = content.get("status")
    status = str(raw_status or "").upper()
    if status not in ("OPEN", "CLOSE"):
        raise ChzzkApiError(
            f"live-status 예상 외 status 값 (status={raw_status!r}, content_keys={list(content.keys())[:15]})"
        )

    schema_warning = ""
    if status == "OPEN" and "concurrentUserCount" not in content:
        schema_warning = (
            f"live-status(OPEN) 응답에 'concurrentUserCount' 필드가 없습니다. "
            f"(content_keys={list(content.keys())[:20]})"
        )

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
        schema_warning=schema_warning,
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


def _enable_tcp_keepalive(ws: Any) -> bool:
    """WebSocket 하위 TCP 소켓에 OS 레벨 Keepalive를 활성화합니다."""
    sock = None
    transport = getattr(ws, "transport", None)
    if transport is not None and hasattr(transport, "get_extra_info"):
        sock = transport.get_extra_info("socket")
    if sock is None:
        sock = getattr(ws, "socket", None)
    if sock is None:
        return False
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
        return True
    except OSError:
        return False


KNOWN_CHAT_CMDS = {0, 100, 10000, 10100, 15101, 93006, 93101, 93102, 94008, 94201}


class ChzzkChatClient:
    """치지직 실시간 채팅 WebSocket 클라이언트 (읽기 전용, 다층 좀비 감지 및 자동 재접속)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        chat_channel_id: str,
        session_salt: str,
        enable_participant_count: bool,
        on_chat: Callable[[int, str, str | None], Awaitable[None]],
        stop_event: asyncio.Event,
        on_emojis: Callable[[dict[str, str]], Awaitable[None]] | None = None,
        *,
        open_timeout_sec: float = 15.0,
        send_timeout_sec: float = 10.0,
        handshake_timeout_sec: float = 10.0,
        ping_interval_sec: float = 20.0,
        liveness_timeout_sec: float = 55.0,
        on_protocol_error: Callable[[str, int], None] | None = None,
        on_unknown_cmd: Callable[[int, list[str]], None] | None = None,
    ) -> None:
        self.client = client
        self.chat_channel_id = chat_channel_id
        self.session_salt = session_salt
        self.enable_participant_count = enable_participant_count
        self.on_chat = on_chat
        self.on_emojis = on_emojis
        self.stop_event = stop_event
        self.open_timeout_sec = open_timeout_sec
        self.send_timeout_sec = send_timeout_sec
        self.handshake_timeout_sec = handshake_timeout_sec
        self.ping_interval_sec = ping_interval_sec
        self.liveness_timeout_sec = liveness_timeout_sec
        self.on_protocol_error = on_protocol_error
        self.on_unknown_cmd = on_unknown_cmd
        self._server_index = random.randint(1, 10)

        # 연결 생존·좀비 감시용 상태
        self.is_connected: bool = False
        self.connected_monotonic: float = 0.0
        self.last_rx_monotonic: float = 0.0
        self.last_chat_monotonic: float = 0.0
        self.reconnect_count: int = 0
        self.consecutive_failures: int = 0
        self._conn_chat_count: int = 0
        self._unknown_cmd_counts: dict[int, int] = {}
        self._unknown_cmd_reported: set[int] = set()
        self._reconnect_event = asyncio.Event()
        self._reconnect_reason: str = ""

    def _next_ws_url(self) -> str:
        self._server_index = (self._server_index % 10) + 1
        return f"wss://kr-ss{self._server_index}.chat.naver.com/chat"

    def request_reconnect(self, reason: str = "external") -> None:
        """외부 감시기(예: 논리적 좀비 감지, 연령 제한 해제)가 즉시 재접속을 요청합니다."""
        self._reconnect_reason = reason
        self._reconnect_event.set()

    async def _send_json(self, ws: Any, payload: dict[str, Any]) -> None:
        await asyncio.wait_for(
            ws.send(json.dumps(payload, ensure_ascii=False)),
            timeout=self.send_timeout_sec,
        )

    async def _wait_stop_or_reconnect(self) -> str:
        stop_waiter = asyncio.create_task(self.stop_event.wait())
        recon_waiter = asyncio.create_task(self._reconnect_event.wait())
        try:
            done, pending = await asyncio.wait(
                {stop_waiter, recon_waiter},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if stop_waiter in done and self.stop_event.is_set():
                return "stop"
            return "reconnect"
        except asyncio.CancelledError:
            for t in (stop_waiter, recon_waiter):
                if not t.done():
                    t.cancel()
            await asyncio.gather(stop_waiter, recon_waiter, return_exceptions=True)
            raise

    async def _wait_handshake_ack(self, ws: Any) -> str:
        """cmd=100 전송 후 cmd=10100 접속 승인 응답을 제한 시간 내에 검증합니다."""
        deadline = time.monotonic() + self.handshake_timeout_sec
        while not self.stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"채팅 핸드셰이크 응답(cmd=10100) {self.handshake_timeout_sec:.0f}초 초과"
                )
            raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            self.last_rx_monotonic = time.monotonic()
            try:
                packet = json.loads(raw)
            except Exception:
                continue

            cmd = packet.get("cmd")
            if cmd == 0:
                await self._send_json(ws, {"ver": "3", "cmd": 10000})
                continue
            if cmd == 10100:
                ret_code = packet.get("retCode")
                if ret_code is not None and int(ret_code) != 0:
                    raise ChzzkApiError(
                        f"채팅 핸드셰이크 거절 (retCode={ret_code}, retMsg={packet.get('retMsg')})"
                    )
                bdy = packet.get("bdy")
                sid = str(bdy.get("sid") or "") if isinstance(bdy, dict) else ""
                return sid
            if cmd == 93101:
                await self._handle_chat_packet(packet)
        return ""

    async def _handle_chat_packet(self, packet: dict[str, Any]) -> None:
        body = packet.get("bdy")
        if not isinstance(body, list):
            return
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
            self._conn_chat_count += 1
            self.last_chat_monotonic = time.monotonic()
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

    def _connect_ws(self, ws_url: str) -> Any:
        connect_kwargs: dict[str, Any] = {
            "open_timeout": self.open_timeout_sec,
            "ping_interval": None,
            "close_timeout": 5,
            "max_size": 2 * 1024 * 1024,
        }
        headers = {
            "User-Agent": DEFAULT_HEADERS["User-Agent"],
            "Origin": "https://chzzk.naver.com",
        }
        # websockets 13+ uses additional_headers, 12 uses extra_headers
        try:
            return websockets.connect(ws_url, additional_headers=headers, **connect_kwargs)
        except TypeError:
            return websockets.connect(ws_url, extra_headers=headers, **connect_kwargs)

    async def run(self) -> None:
        backoff = 3.0
        while not self.stop_event.is_set():
            self._reconnect_event.clear()
            self._reconnect_reason = ""
            fast_reconnect = False
            try:
                token = await fetch_chat_access_token(self.client, self.chat_channel_id)
                ws_url = self._next_ws_url()
                logger.info("채팅 WebSocket 연결 시도: %s (cid=%s)", ws_url, self.chat_channel_id)

                ws_ctx = self._connect_ws(ws_url)
                async with ws_ctx as ws:
                    ka_ok = _enable_tcp_keepalive(ws)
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
                    await self._send_json(ws, handshake)
                    sid = await self._wait_handshake_ack(ws)

                    now_mono = time.monotonic()
                    self.is_connected = True
                    self.connected_monotonic = now_mono
                    self.last_rx_monotonic = now_mono
                    self.last_chat_monotonic = now_mono
                    self.consecutive_failures = 0
                    self._conn_chat_count = 0
                    self._unknown_cmd_counts.clear()
                    backoff = 3.0
                    logger.info(
                        "채팅 WebSocket 연결 및 핸드셰이크 완료 (sid=%s, tcp_keepalive=%s)",
                        sid or "-",
                        "ON" if ka_ok else "N/A",
                    )

                    ping_task = asyncio.create_task(self._keepalive_loop(ws))
                    recv_task = asyncio.create_task(self._recv_loop(ws))
                    ctrl_task = asyncio.create_task(self._wait_stop_or_reconnect())
                    all_tasks = {ping_task, recv_task, ctrl_task}
                    try:
                        done, pending = await asyncio.wait(
                            all_tasks,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for t in pending:
                            t.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)

                        # 종료·강제 재접속·오류 원인 판별
                        if self.stop_event.is_set():
                            break
                        if self._reconnect_event.is_set():
                            reason = self._reconnect_reason or "external"
                            logger.warning("채팅 WebSocket 강제 재접속 수행 (사유=%s)", reason)
                            fast_reconnect = True
                            self.reconnect_count += 1
                        else:
                            for t in done:
                                if t is ctrl_task:
                                    continue
                                exc = t.exception() if not t.cancelled() else None
                                if exc is not None:
                                    raise exc
                            logger.warning("채팅 WebSocket 연결이 종료되어 재접속을 준비합니다.")
                            self.reconnect_count += 1
                    finally:
                        self.is_connected = False
                        for t in all_tasks:
                            if not t.done():
                                t.cancel()
                        await asyncio.gather(*all_tasks, return_exceptions=True)
                        try:
                            await asyncio.wait_for(ws.close(), timeout=3.0)
                        except Exception:
                            pass

            except asyncio.CancelledError:
                self.is_connected = False
                break
            except Exception as exc:
                self.is_connected = False
                if self.stop_event.is_set():
                    break
                self.reconnect_count += 1
                self.consecutive_failures += 1
                logger.warning("채팅 연결 중단 (%s) - %.0f초 후 재접속합니다.", exc, backoff)
                if self.on_protocol_error is not None:
                    try:
                        self.on_protocol_error(str(exc), self.consecutive_failures)
                    except Exception:
                        pass
                try:
                    await asyncio.wait_for(self._wait_stop_or_reconnect(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                if self._reconnect_event.is_set():
                    backoff = 3.0
                else:
                    backoff = min(backoff * 1.8, 60.0)
                continue

            if self.stop_event.is_set():
                break
            if fast_reconnect:
                backoff = 3.0
                try:
                    await asyncio.wait_for(self.stop_event.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
            else:
                try:
                    await asyncio.wait_for(self._wait_stop_or_reconnect(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 1.8, 60.0)

    async def _keepalive_loop(self, ws: Any) -> None:
        while not self.stop_event.is_set():
            await asyncio.sleep(self.ping_interval_sec)
            if self.stop_event.is_set():
                break
            rx_age = time.monotonic() - self.last_rx_monotonic
            if rx_age > self.liveness_timeout_sec:
                raise TimeoutError(
                    f"채팅 WebSocket 무응답 좀비 감지 ({rx_age:.0f}초간 수신 패킷 없음)"
                )
            await self._send_json(ws, {"ver": "3", "cmd": 0})

    async def _recv_loop(self, ws: Any) -> None:
        while not self.stop_event.is_set():
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            except asyncio.TimeoutError:
                rx_age = time.monotonic() - self.last_rx_monotonic
                if rx_age > self.liveness_timeout_sec:
                    raise TimeoutError(
                        f"채팅 WebSocket 무응답 좀비 감지 ({rx_age:.0f}초간 수신 패킷 없음)"
                    )
                continue
            except websockets.ConnectionClosed as exc:
                raise ConnectionError(f"서버가 WebSocket 연결을 닫음 (code={exc.code})") from exc

            self.last_rx_monotonic = time.monotonic()
            try:
                packet = json.loads(raw)
            except Exception:
                continue

            cmd = packet.get("cmd")
            if cmd == 0:
                await self._send_json(ws, {"ver": "3", "cmd": 10000})
                continue
            if cmd == 10000:
                # 클라이언트 PING(cmd=0)에 대한 서버 PONG 수신 확인 (last_rx_monotonic 갱신 완료)
                continue

            # 93101: 일반 채팅만 처리 (93102 후원/시스템 메시지는 무시)
            if cmd != 93101:
                if isinstance(cmd, int) and cmd not in KNOWN_CHAT_CMDS:
                    cnt = self._unknown_cmd_counts.get(cmd, 0) + 1
                    self._unknown_cmd_counts[cmd] = cnt
                    if (
                        cnt >= 10
                        and self._conn_chat_count == 0
                        and cmd not in self._unknown_cmd_reported
                    ):
                        self._unknown_cmd_reported.add(cmd)
                        pkt_keys = list(packet.keys())[:15]
                        logger.warning(
                            "알 수 없는 채팅 패킷 cmd=%s 가 %d회 수신됨(일반 채팅 0건, keys=%s)",
                            cmd,
                            cnt,
                            pkt_keys,
                        )
                        if self.on_unknown_cmd is not None:
                            try:
                                self.on_unknown_cmd(cmd, pkt_keys)
                            except Exception:
                                pass
                continue

            await self._handle_chat_packet(packet)
