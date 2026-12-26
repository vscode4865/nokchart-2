# -*- coding: utf-8 -*-
"""이메일(SMTP / Gmail 앱 비밀번호) 장애·복구 알림 발송 모듈.

표준 라이브러리(smtplib, email.message)만 사용하며,
SMTP 설정이 비어 있거나 메일 발송이 실패해도 수집기 동작을 절대 중단시키지 않습니다.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import time
from email.message import EmailMessage

from .config_loader import CollectorSettings

logger = logging.getLogger("nokchart.notifier")


class AlertThrottler:
    """동일 유형 경보 메일의 반복 스팸을 막는 쿨다운 관리기 (기본 12시간)."""

    def __init__(self, cooldown_sec: float = 12 * 3600.0) -> None:
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self._last_sent: dict[str, float] = {}

    def can_send(self, category: str, cooldown_sec: float | None = None) -> bool:
        prev = self._last_sent.get(category)
        if prev is None:
            return True
        limit = self.cooldown_sec if cooldown_sec is None else max(0.0, float(cooldown_sec))
        return (time.monotonic() - prev) >= limit

    def send(
        self,
        settings: CollectorSettings,
        category: str,
        subject: str,
        body: str,
        *,
        cooldown_sec: float | None = None,
    ) -> bool:
        if not self.can_send(category, cooldown_sec=cooldown_sec):
            logger.debug("경보 쿨다운 중(category=%s) - 이메일 발송 생략", category)
            return False
        ok = send_alert_email(settings, subject, body)
        if ok:
            self._last_sent[category] = time.monotonic()
        return ok


def is_email_configured(settings: CollectorSettings) -> bool:
    return bool(settings.alert_email_to and settings.smtp_password)


def send_alert_email(
    settings: CollectorSettings,
    subject: str,
    body: str,
    *,
    timeout_sec: float = 15.0,
) -> bool:
    """설정된 SMTP 서버(기본 Gmail 465 SSL / 587 STARTTLS)로 텍스트 알림 메일을 보냅니다."""
    to_addr = (settings.alert_email_to or "").strip()
    password = (settings.smtp_password or "").replace(" ", "").strip()
    if not to_addr or not password:
        logger.debug("이메일 알림 미설정(ALERT_EMAIL_TO 또는 SMTP_PASSWORD 비어 있음) - 발송 생략")
        return False

    host = (settings.smtp_host or "smtp.gmail.com").strip()
    port = int(settings.smtp_port or 465)
    user = (settings.smtp_user or to_addr).strip()
    from_addr = (settings.smtp_from or user).strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(body)

    try:
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=timeout_sec, context=ctx) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout_sec) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(user, password)
                server.send_message(msg)
        logger.info("이메일 알림 발송 완료: to=%s | subject=%s", to_addr, subject)
        return True
    except Exception as exc:
        logger.warning("이메일 알림 발송 실패 (수집기는 계속 동작합니다): %s", exc)
        return False
