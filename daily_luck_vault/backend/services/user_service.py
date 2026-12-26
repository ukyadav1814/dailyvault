"""User management, atomic daily resets, streak check-ins, and referral Verification Lock."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.config import Settings
from backend.database import (
    DatabaseManager,
    build_default_game_limits,
    serialize_user_doc,
    utc_now,
    utc_today_str,
)
from backend.security import parse_referral_code

logger = logging.getLogger("daily_luck_vault.user_service")


async def log_transaction(
    db: DatabaseManager,
    user_id: int,
    tx_type: str,
    amount_vc: int,
    meta: Optional[dict[str, Any]] = None,
) -> None:
    """Append an immutable VC ledger record."""
    await db.transactions.insert_one(
        {
            "user_id": int(user_id),
            "tx_type": tx_type,
            "amount_vc": int(amount_vc),
            "meta": meta or {},
            "created_at": utc_now().isoformat(),
        }
    )


async def log_game_round(
    db: DatabaseManager,
    user_id: int,
    game_name: str,
    bet: int,
    payout: int,
    multiplier: float,
    outcome: str,
    meta: Optional[dict[str, Any]] = None,
) -> None:
    """Append a completed game round record for auditability."""
    await db.game_logs.insert_one(
        {
            "user_id": int(user_id),
            "game_name": game_name,
            "bet": int(bet),
            "payout": int(payout),
            "net_delta": int(payout) - int(bet),
            "multiplier": float(multiplier),
            "outcome": outcome,
            "meta": meta or {},
            "created_at": utc_now().isoformat(),
        }
    )


async def register_user(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
    username: Optional[str] = None,
    referred_by_raw: Optional[str | int] = None,
) -> dict[str, Any]:
    """Create a new user or return the existing user (with referral protection)."""
    now = utc_now()
    today = utc_today_str(now)
    existing = await db.users.find_one({"user_id": int(user_id)})
    if existing:
        existing = await ensure_daily_reset(db, cfg, existing, now)
        # Keep username fresh if changed inside Telegram
        if username and username != existing.get("username"):
            updated = await db.users.find_one_and_update(
                {"user_id": int(user_id)},
                {"$set": {"username": username, "last_login_date": now.isoformat()}},
                return_document=ReturnDocument.AFTER,
            )
            if updated:
                existing = updated
        else:
            await db.users.update_one(
                {"user_id": int(user_id)},
                {"$set": {"last_login_date": now.isoformat()}},
            )
            existing["last_login_date"] = now.isoformat()
        return {
            "ok": True,
            "created": False,
            "message": "Welcome back to Daily Luck Vault!",
            "welcome_bonus_vc": 0,
            "referral_linked": False,
            "user": serialize_user_doc(existing),
        }

    # Parse & validate referral (block self-referrals and non-existent referrers)
    referred_by: Optional[int] = None
    parsed_ref = parse_referral_code(referred_by_raw)
    if parsed_ref and parsed_ref != int(user_id):
        referrer_doc = await db.users.find_one({"user_id": parsed_ref}, {"user_id": 1})
        if referrer_doc:
            referred_by = parsed_ref

    new_doc: dict[str, Any] = {
        "user_id": int(user_id),
        "username": username or f"player_{user_id}",
        "coins_balance": int(cfg.welcome_bonus_vc),
        "streak_days": 0,
        "last_login_date": now.isoformat(),
        "last_checkin_date": None,
        "total_ads_watched": 0,
        "daily_ads_watched": 0,
        "last_ad_watched_at": None,
        "referred_by": referred_by,
        "verified_referrals_count": 0,
        "is_verified_user": False,
        "game_limits": build_default_game_limits(cfg, today),
        "big_small_consecutive_wins": 0,
        "big_small_turns_played": 0,
        "mines_turns_played": 0,
        "total_turns_played": 0,
        "pending_ad_spin": False,
        "active_mines_game": None,
        "active_crash_game": None,
        "ton_wallet": None,
        "date_created": now.isoformat(),
    }

    try:
        await db.users.insert_one(new_doc)
    except DuplicateKeyError:
        # Handle simultaneous registration race gracefully
        existing = await db.users.find_one({"user_id": int(user_id)})
        existing = await ensure_daily_reset(db, cfg, existing, now)
        return {
            "ok": True,
            "created": False,
            "message": "Welcome back to Daily Luck Vault!",
            "welcome_bonus_vc": 0,
            "referral_linked": False,
            "user": serialize_user_doc(existing),
        }

    await log_transaction(
        db,
        user_id=user_id,
        tx_type="welcome_bonus",
        amount_vc=cfg.welcome_bonus_vc,
        meta={"referred_by": referred_by},
    )

    msg = f"Account created! You received +{cfg.welcome_bonus_vc} VC welcome bonus."
    if referred_by:
        msg += " Play 1 game turn to verify your account and reward your referrer!"

    return {
        "ok": True,
        "created": True,
        "message": msg,
        "welcome_bonus_vc": int(cfg.welcome_bonus_vc),
        "referral_linked": referred_by is not None,
        "user": serialize_user_doc(new_doc),
    }


async def ensure_daily_reset(
    db: DatabaseManager,
    cfg: Settings,
    user_doc: dict[str, Any],
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Reset daily game turn limits and ad refill counters once per UTC day."""
    ref = now or utc_now()
    today = utc_today_str(ref)
    limits = user_doc.get("game_limits") or {}
    if limits.get("last_reset_date") == today:
        return user_doc

    fresh_limits = build_default_game_limits(cfg, today)
    updated = await db.users.find_one_and_update(
        {
            "user_id": int(user_doc["user_id"]),
            "game_limits.last_reset_date": {"$ne": today},
        },
        {
            "$set": {
                "game_limits": fresh_limits,
                "daily_ads_watched": 0,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated:
        logger.info("Daily limits reset for user_id=%s (%s)", user_doc["user_id"], today)
        return updated

    # Another concurrent request already performed the reset; re-read fresh doc.
    refreshed = await db.users.find_one({"user_id": int(user_doc["user_id"])})
    return refreshed or user_doc


async def get_user_or_none(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
) -> Optional[dict[str, Any]]:
    doc = await db.users.find_one({"user_id": int(user_id)})
    if not doc:
        return None
    return await ensure_daily_reset(db, cfg, doc)


async def trigger_verification_lock(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
) -> Optional[dict[str, Any]]:
    """Verify user after their first game turn and pay referrer bonus once.

    Implements the GDD 'Verification Lock': referrers only receive +500 VC and
    +1 verified_referrals_count AFTER the invited friend plays at least 1 turn.
    """
    flipped = await db.users.find_one_and_update(
        {"user_id": int(user_id), "is_verified_user": False},
        {"$set": {"is_verified_user": True}},
        return_document=ReturnDocument.AFTER,
    )
    if not flipped:
        return None

    referrer_id = flipped.get("referred_by")
    if not referrer_id or int(referrer_id) == int(user_id):
        return {"verified": True, "referrer_rewarded": False}

    bonus = int(cfg.referral_bonus_vc)
    updated_ref = await db.users.find_one_and_update(
        {"user_id": int(referrer_id)},
        {
            "$inc": {
                "coins_balance": bonus,
                "verified_referrals_count": 1,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated_ref:
        await log_transaction(
            db,
            user_id=int(referrer_id),
            tx_type="referral_bonus",
            amount_vc=bonus,
            meta={"verified_friend_id": int(user_id)},
        )
        logger.info(
            "Verification Lock unlocked: referrer=%s received +%s VC for friend=%s",
            referrer_id,
            bonus,
            user_id,
        )
        return {"verified": True, "referrer_rewarded": True, "referrer_id": int(referrer_id), "bonus_vc": bonus}
    return {"verified": True, "referrer_rewarded": False}


async def claim_daily_streak(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
) -> dict[str, Any]:
    """Process daily check-in, increment/reset streak, and award daily VC bonus."""
    user = await get_user_or_none(db, cfg, user_id)
    if not user:
        return {"found": False}

    now = utc_now()
    today_date = now.astimezone(timezone.utc).date()
    today_str = today_date.isoformat()

    last_checkin_raw = user.get("last_checkin_date")
    last_checkin_date = None
    if last_checkin_raw:
        try:
            parsed = datetime.fromisoformat(str(last_checkin_raw))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            last_checkin_date = parsed.astimezone(timezone.utc).date()
        except ValueError:
            last_checkin_date = None

    if last_checkin_date == today_date:
        return {
            "found": True,
            "claimed": False,
            "already_claimed": True,
            "streak_days": int(user.get("streak_days", 0)),
            "reward_vc": 0,
            "message": "Daily streak already claimed today! Come back tomorrow (UTC).",
            "user": serialize_user_doc(user),
        }

    # Continue streak if yesterday was checked in, otherwise reset to Day 1
    current_streak = int(user.get("streak_days", 0))
    if last_checkin_date == (today_date - timedelta(days=1)):
        new_streak = current_streak + 1
    else:
        new_streak = 1

    reward_vc = min(
        int(cfg.daily_streak_max_vc),
        int(cfg.daily_streak_base_vc) + (new_streak - 1) * int(cfg.daily_streak_step_vc),
    )

    updated = await db.users.find_one_and_update(
        {
            "user_id": int(user_id),
            "last_checkin_date": last_checkin_raw,  # optimistic guard against double-claims
        },
        {
            "$set": {
                "streak_days": new_streak,
                "last_checkin_date": now.isoformat(),
                "last_login_date": now.isoformat(),
            },
            "$inc": {
                "coins_balance": reward_vc,
            },
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        fresh = await get_user_or_none(db, cfg, user_id)
        return {
            "found": True,
            "claimed": False,
            "already_claimed": True,
            "streak_days": int((fresh or user).get("streak_days", 0)),
            "reward_vc": 0,
            "message": "Daily streak already claimed today!",
            "user": serialize_user_doc(fresh or user),
        }

    await log_transaction(
        db,
        user_id=user_id,
        tx_type="daily_streak",
        amount_vc=reward_vc,
        meta={"streak_days": new_streak, "date": today_str},
    )

    return {
        "found": True,
        "claimed": True,
        "already_claimed": False,
        "streak_days": new_streak,
        "reward_vc": reward_vc,
        "message": f"Day {new_streak} Streak Claimed! +{reward_vc} VC added.",
        "user": serialize_user_doc(updated),
    }


async def get_referral_summary(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
) -> Optional[dict[str, Any]]:
    user = await get_user_or_none(db, cfg, user_id)
    if not user:
        return None

    cursor = db.users.find(
        {"referred_by": int(user_id)},
        {"_id": 0, "user_id": 1, "username": 1, "is_verified_user": 1, "date_created": 1},
    ).sort("date_created", -1).limit(50)
    invitees = await cursor.to_list(length=50)

    bot_username = cfg.bot_username.lstrip("@")
    return {
        "user_id": int(user_id),
        "referral_code": f"ref_{user_id}",
        "referral_link": f"https://t.me/{bot_username}?start=ref_{user_id}",
        "bonus_per_verified_friend_vc": int(cfg.referral_bonus_vc),
        "verified_referrals_count": int(user.get("verified_referrals_count", 0)),
        "pending_referrals_count": sum(1 for inv in invitees if not inv.get("is_verified_user")),
        "total_referrals_count": len(invitees),
        "invitees": invitees,
    }
