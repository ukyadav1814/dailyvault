"""Telegram WebApp initData HMAC-SHA256 verification, rate limiting, and ad security."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from collections import defaultdict, deque
from typing import Any, Optional
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException, Request, status

from backend.config import Settings, get_settings

logger = logging.getLogger("daily_luck_vault.security")


def parse_referral_code(raw: Optional[str | int]) -> Optional[int]:
    """Parse referral codes like 'ref_12345', 'REF-12345', or plain integer IDs."""
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    text = str(raw).strip()
    if not text:
        return None
    lowered = text.lower()
    for prefix in ("ref_", "ref-", "ref:", "r_"):
        if lowered.startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    if text.isdigit():
        val = int(text)
        return val if val > 0 else None
    return None


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int = 86400,
) -> dict[str, Any]:
    """Verify Telegram Mini App `window.Telegram.WebApp.initData`.

    Spec: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    1. Parse query string pairs excluding `hash`.
    2. Sort alphabetically by key and join as `key=value` with `\\n`.
    3. Compute `secret_key = HMAC_SHA256(key=b"WebAppData", msg=bot_token)`.
    4. Compare `HMAC_SHA256(key=secret_key, msg=data_check_string)` with `hash`.
    5. Verify `auth_date` freshness.
    """
    if not init_data:
        raise ValueError("Missing Telegram initData.")
    if not bot_token or bot_token.startswith("YOUR_"):
        raise ValueError("Server BOT_TOKEN is not configured for initData verification.")

    pairs = parse_qsl(init_data, keep_blank_values=True)
    data_map: dict[str, str] = dict(pairs)
    received_hash = data_map.pop("hash", None)
    if not received_hash:
        raise ValueError("Missing 'hash' field in initData.")

    data_check_string = "\n".join(f"{k}={data_map[k]}" for k in sorted(data_map.keys()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise ValueError("Invalid Telegram initData signature.")

    auth_date_raw = data_map.get("auth_date")
    if auth_date_raw is None or not auth_date_raw.isdigit():
        raise ValueError("Invalid or missing auth_date in initData.")

    auth_date = int(auth_date_raw)
    age = int(time.time()) - auth_date
    if max_age_seconds > 0 and age > max_age_seconds:
        raise ValueError("Telegram initData has expired. Please reopen the Mini App.")
    if age < -300:
        raise ValueError("Telegram initData auth_date is in the future.")

    user_json = data_map.get("user")
    if user_json:
        try:
            data_map["user_obj"] = json.loads(user_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Malformed user JSON inside initData.") from exc

    return data_map


async def get_verified_tg_user_id(
    x_telegram_init_data: Optional[str] = Header(default=None, alias="X-Telegram-Init-Data"),
) -> Optional[int]:
    """Dependency returning authenticated Telegram user_id when initData is enforced/present."""
    cfg = get_settings()
    if x_telegram_init_data:
        try:
            parsed = verify_telegram_init_data(
                x_telegram_init_data,
                cfg.bot_token,
                max_age_seconds=cfg.init_data_max_age_seconds,
            )
            user_obj = parsed.get("user_obj") or {}
            if "id" in user_obj:
                return int(user_obj["id"])
        except ValueError as exc:
            if cfg.must_verify_init_data or not cfg.allow_mock_auth:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=str(exc),
                ) from exc
            logger.debug("Ignored invalid initData in DEV_MODE: %s", exc)
            return None

    if cfg.must_verify_init_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Telegram-Init-Data header. Open inside Telegram Mini App.",
        )
    return None


def assert_actor_matches(requested_user_id: int, verified_user_id: Optional[int]) -> None:
    """Block ID spoofing when Telegram initData auth is active."""
    if verified_user_id is not None and int(verified_user_id) != int(requested_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated Telegram user ID does not match requested user_id.",
        )


def verify_adsgram_secret(provided_secret: Optional[str], cfg: Settings) -> bool:
    """Constant-time check for Adsgram server-to-server callback secret."""
    if not provided_secret or not cfg.adsgram_s2s_secret:
        return False
    return hmac.compare_digest(str(provided_secret), str(cfg.adsgram_s2s_secret))


class SlidingWindowRateLimiter:
    """Lightweight in-memory per-IP sliding window rate limiter.

    Note: For multi-worker horizontal deployments, replace with Redis INCR+EXPIRE.
    """

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0


async def enforce_rate_limit(request: Request, limiter: SlidingWindowRateLimiter) -> None:
    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = limiter.check(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
