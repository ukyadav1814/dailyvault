"""Ad monetization, reward pool accounting, and Proof-of-Work withdrawal lock."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.config import Settings
from backend.database import POOL_DOC_ID, DatabaseManager, serialize_user_doc, utc_now
from backend.games.engine import get_limit_field, normalize_game_name
from backend.games.mines import apply_mines_ad_rescue
from backend.services.user_service import get_user_or_none, log_transaction

logger = logging.getLogger("daily_luck_vault.reward_service")


async def get_reward_pool(db: DatabaseManager, cfg: Settings) -> dict[str, Any]:
    pool = await db.reward_pool.find_one({"_id": POOL_DOC_ID})
    if not pool:
        await db.ensure_reward_pool(cfg)
        pool = await db.reward_pool.find_one({"_id": POOL_DOC_ID}) or {}
    return {
        "balance_usd": round(float(pool.get("balance_usd", 0.0)), 6),
        "gross_ad_revenue_usd": round(float(pool.get("gross_ad_revenue_usd", 0.0)), 6),
        "weekly_ad_revenue_usd": round(float(pool.get("weekly_ad_revenue_usd", 0.0)), 6),
        "total_paid_usd": round(float(pool.get("total_paid_usd", 0.0)), 6),
        "total_ad_impressions": int(pool.get("total_ad_impressions", 0)),
        "revenue_per_ad_usd": round(cfg.revenue_per_ad_usd, 6),
        "pool_share": cfg.reward_pool_share,
    }


async def _credit_reward_pool(db: DatabaseManager, cfg: Settings) -> dict[str, Any]:
    gross = cfg.revenue_per_ad_usd
    share = cfg.pool_contribution_per_ad_usd
    updated = await db.reward_pool.find_one_and_update(
        {"_id": POOL_DOC_ID},
        {
            "$inc": {
                "balance_usd": share,
                "gross_ad_revenue_usd": gross,
                "weekly_ad_revenue_usd": gross,
                "total_ad_impressions": 1,
            },
            "$set": {"updated_at": utc_now().isoformat()},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return updated or {}


async def process_ad_reward(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
    reward_type: str,
    target_game: Optional[str] = None,
    ad_tx_id: Optional[str] = None,
    source: str = "webapp",
) -> tuple[int, dict[str, Any]]:
    """Verify ad cooldown/replay guard, credit reward pool, and grant reward.

    Returns (http_status_code, response_dict).
    """
    user = await get_user_or_none(db, cfg, user_id)
    if not user:
        return 404, {"detail": "User not found. Please register first."}

    now = utc_now()
    last_ad_raw = user.get("last_ad_watched_at")
    if last_ad_raw and cfg.ad_cooldown_seconds > 0:
        try:
            last_dt = datetime.fromisoformat(str(last_ad_raw))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            elapsed = (now - last_dt).total_seconds()
            if elapsed < cfg.ad_cooldown_seconds:
                wait_s = int(cfg.ad_cooldown_seconds - elapsed) + 1
                return 429, {"detail": f"Please wait {wait_s}s before watching another ad."}
        except ValueError:
            pass

    # Record ad log first if ad_tx_id is supplied (prevents duplicate replay attacks)
    log_doc: dict[str, Any] = {
        "user_id": int(user_id),
        "reward_type": reward_type,
        "target_game": target_game,
        "source": source,
        "revenue_usd": round(cfg.revenue_per_ad_usd, 6),
        "created_at": now.isoformat(),
    }
    if ad_tx_id:
        log_doc["ad_tx_id"] = str(ad_tx_id).strip()
        try:
            await db.ad_logs.insert_one(log_doc)
        except DuplicateKeyError:
            return 409, {"detail": "This ad view was already credited."}

    update_set: dict[str, Any] = {
        "last_ad_watched_at": now.isoformat(),
        "last_login_date": now.isoformat(),
    }
    update_inc: dict[str, int] = {
        "total_ads_watched": 1,
        "daily_ads_watched": 1,
    }
    reward_payload: dict[str, Any] = {"reward_type": reward_type}
    msg = ""

    if reward_type == "coins":
        bonus_vc = int(cfg.ad_reward_coins)
        update_inc["coins_balance"] = bonus_vc
        reward_payload["coins_added"] = bonus_vc
        msg = f"Ad completed! +{bonus_vc} VC credited to your vault."

    elif reward_type == "extra_turn":
        canonical = normalize_game_name(target_game or "")
        if not canonical:
            return 400, {"detail": "target_game must be one of: big_small, mines, crash, plinko, spin_wheel."}
        used = int((user.get("game_limits") or {}).get("ad_extra_chances_used", 0))
        if used >= int(cfg.max_daily_ad_refills):
            return 400, {
                "detail": f"Daily ad turn refill limit reached ({cfg.max_daily_ad_refills}/{cfg.max_daily_ad_refills}). Resets at 00:00 UTC."
            }
        limit_field = get_limit_field(canonical)
        update_inc[f"game_limits.{limit_field}"] = 1
        update_inc["game_limits.ad_extra_chances_used"] = 1
        reward_payload["game_name"] = canonical
        reward_payload["turns_added"] = 1
        reward_payload["ad_extra_chances_used"] = used + 1
        reward_payload["max_daily_ad_refills"] = int(cfg.max_daily_ad_refills)
        msg = f"Ad completed! +1 extra turn added to {canonical.replace('_', ' ').title()}."

    elif reward_type == "mines_rescue":
        active_mines = user.get("active_mines_game")
        if not active_mines or active_mines.get("status") != "pending_rescue":
            return 400, {"detail": "No Mines bomb is currently waiting for Ad Rescue."}
        try:
            rescued_state, event = apply_mines_ad_rescue(dict(active_mines))
        except ValueError as exc:
            return 400, {"detail": str(exc)}
        update_set["active_mines_game"] = rescued_state
        reward_payload["mines_event"] = event
        msg = event["message"]

    elif reward_type == "spin_again":
        if not user.get("pending_ad_spin"):
            return 400, {"detail": "No bonus Ad Spin is currently unlocked. Land on 'Ad Spin' first!"}
        update_set["pending_ad_spin"] = False
        update_inc["game_limits.spin_wheel_turns"] = 1
        reward_payload["game_name"] = "spin_wheel"
        reward_payload["turns_added"] = 1
        msg = "Bonus Spin unlocked! +1 free Spin Wheel turn granted."

    else:
        return 400, {"detail": f"Unsupported ad reward_type: {reward_type}"}

    # Build atomic filter matching any precondition
    atomic_filter: dict[str, Any] = {"user_id": int(user_id)}
    if reward_type == "extra_turn":
        atomic_filter["game_limits.ad_extra_chances_used"] = {"$lt": int(cfg.max_daily_ad_refills)}
    elif reward_type == "mines_rescue":
        atomic_filter["active_mines_game.status"] = "pending_rescue"
        atomic_filter["active_mines_game.rescue_used"] = False
    elif reward_type == "spin_again":
        atomic_filter["pending_ad_spin"] = True

    updated_user = await db.users.find_one_and_update(
        atomic_filter,
        {"$set": update_set, "$inc": update_inc},
        return_document=ReturnDocument.AFTER,
    )
    if not updated_user:
        return 409, {"detail": "Could not apply ad reward because state changed. Please refresh and try again."}

    if not ad_tx_id:
        await db.ad_logs.insert_one(log_doc)

    if reward_type == "coins":
        await log_transaction(
            db,
            user_id=user_id,
            tx_type="ad_reward",
            amount_vc=int(cfg.ad_reward_coins),
            meta={"source": source, "ad_tx_id": ad_tx_id},
        )

    pool_doc = await _credit_reward_pool(db, cfg)
    return 200, {
        "ok": True,
        "message": msg,
        "reward": reward_payload,
        "revenue_tracked_usd": round(cfg.revenue_per_ad_usd, 6),
        "reward_pool_balance_usd": round(float(pool_doc.get("balance_usd", 0.0)), 6),
        "user": serialize_user_doc(updated_user),
    }


def is_withdraw_window_open(cfg: Settings, now: Optional[datetime] = None) -> bool:
    if not cfg.enforce_withdraw_window:
        return True
    ref = (now or utc_now()).astimezone(timezone.utc)
    if ref.weekday() != int(cfg.withdraw_window_weekday):
        return False
    return int(cfg.withdraw_window_start_hour_utc) <= ref.hour < int(cfg.withdraw_window_end_hour_utc)


async def evaluate_withdraw_eligibility(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
) -> Optional[dict[str, Any]]:
    """Compute the full Proof-of-Work Security Lock eligibility matrix."""
    user = await get_user_or_none(db, cfg, user_id)
    if not user:
        return None

    pool = await get_reward_pool(db, cfg)
    now = utc_now()

    streak_days = int(user.get("streak_days", 0))
    verified_refs = int(user.get("verified_referrals_count", 0))
    total_ads = int(user.get("total_ads_watched", 0))
    balance_vc = int(user.get("coins_balance", 0))

    min_vc = int(cfg.withdraw_min_vc)
    min_payout_usd = round(min_vc * cfg.vc_to_usd_rate, 6)
    payout_vc = balance_vc if balance_vc >= min_vc else min_vc
    est_usd = round(balance_vc * cfg.vc_to_usd_rate, 6)
    est_ton = round(est_usd / cfg.ton_price_usd, 6) if cfg.ton_price_usd > 0 else 0.0

    time_lock = streak_days >= int(cfg.withdraw_min_streak_days)
    verified_lock = verified_refs >= int(cfg.withdraw_min_verified_referrals)
    monetized_lock = total_ads >= int(cfg.withdraw_min_ads_watched)
    balance_lock = balance_vc >= min_vc
    window_open = is_withdraw_window_open(cfg, now)
    pool_funded = pool["balance_usd"] >= min_payout_usd

    all_pow_passed = time_lock and verified_lock and monetized_lock and balance_lock
    can_withdraw = all_pow_passed and window_open and pool_funded

    lock_reason = None
    if not time_lock:
        lock_reason = f"Need {cfg.withdraw_min_streak_days}-day active streak ({streak_days}/{cfg.withdraw_min_streak_days})."
    elif not verified_lock:
        lock_reason = f"Need {cfg.withdraw_min_verified_referrals} verified referrals ({verified_refs}/{cfg.withdraw_min_verified_referrals})."
    elif not monetized_lock:
        lock_reason = f"Need {cfg.withdraw_min_ads_watched} ads watched ({total_ads}/{cfg.withdraw_min_ads_watched})."
    elif not balance_lock:
        lock_reason = f"Need at least {min_vc:,} VC ({balance_vc:,}/{min_vc:,})."
    elif not window_open:
        lock_reason = (
            f"Withdrawals open Sundays "
            f"{cfg.withdraw_window_start_hour_utc:02d}:00–{cfg.withdraw_window_end_hour_utc:02d}:00 UTC."
        )
    elif not pool_funded:
        lock_reason = "Processing Queue Full - refilling reward pool via ad revenue!"

    return {
        "user_id": int(user_id),
        "eligible": can_withdraw,
        "pow_locks_passed": all_pow_passed,
        "lock_reason": lock_reason,
        "checks": {
            "time_lock": {
                "passed": time_lock,
                "current": streak_days,
                "required": int(cfg.withdraw_min_streak_days),
                "label": "Daily Active Streak",
            },
            "verified_lock": {
                "passed": verified_lock,
                "current": verified_refs,
                "required": int(cfg.withdraw_min_verified_referrals),
                "label": "Verified Referrals",
            },
            "monetized_lock": {
                "passed": monetized_lock,
                "current": total_ads,
                "required": int(cfg.withdraw_min_ads_watched),
                "label": "Lifetime Ads Watched",
            },
            "balance_lock": {
                "passed": balance_lock,
                "current": balance_vc,
                "required": min_vc,
                "label": "Vault Coin Balance",
            },
            "weekly_window": {
                "passed": window_open,
                "enforced": bool(cfg.enforce_withdraw_window),
                "label": f"Sunday {cfg.withdraw_window_start_hour_utc:02d}:00-{cfg.withdraw_window_end_hour_utc:02d}:00 UTC",
            },
            "pool_funded": {
                "passed": pool_funded,
                "current_usd": pool["balance_usd"],
                "required_usd": min_payout_usd,
                "label": "Central Reward Pool",
            },
        },
        "estimate": {
            "vc_balance": balance_vc,
            "usd_value": est_usd,
            "ton_estimate": est_ton,
            "vc_to_usd_rate": cfg.vc_to_usd_rate,
            "min_withdraw_vc": min_vc,
            "min_payout_usd": min_payout_usd,
            "payout_vc_preview": payout_vc,
        },
        "reward_pool": pool,
        "server_time_utc": now.isoformat(),
    }


async def submit_withdrawal(
    db: DatabaseManager,
    cfg: Settings,
    user_id: int,
    ton_wallet: str,
    vc_amount: Optional[int] = None,
) -> tuple[int, dict[str, Any]]:
    """Queue a TON withdrawal only when all PoW, window, and pool locks pass."""
    eligibility = await evaluate_withdraw_eligibility(db, cfg, user_id)
    if eligibility is None:
        return 404, {"detail": "User not found."}
    if not eligibility["eligible"]:
        return 400, {"detail": eligibility["lock_reason"] or "Withdrawal locked.", "eligibility": eligibility}

    min_vc = int(cfg.withdraw_min_vc)
    requested_vc = int(vc_amount) if vc_amount is not None else min_vc
    if requested_vc < min_vc:
        return 400, {"detail": f"Minimum withdrawal is {min_vc:,} VC."}

    usd_value = round(requested_vc * cfg.vc_to_usd_rate, 6)
    ton_value = round(usd_value / cfg.ton_price_usd, 6) if cfg.ton_price_usd > 0 else 0.0

    # Atomically deduct from user's balance first
    updated_user = await db.users.find_one_and_update(
        {"user_id": int(user_id), "coins_balance": {"$gte": requested_vc}},
        {
            "$inc": {"coins_balance": -requested_vc},
            "$set": {"ton_wallet": ton_wallet},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated_user:
        return 400, {"detail": "Insufficient Vault Coins balance."}

    # Atomically reserve USD from central reward pool; refund user if pool depleted
    pool_updated = await db.reward_pool.find_one_and_update(
        {"_id": POOL_DOC_ID, "balance_usd": {"$gte": usd_value}},
        {
            "$inc": {
                "balance_usd": -usd_value,
                "total_paid_usd": usd_value,
            },
            "$set": {"updated_at": utc_now().isoformat()},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not pool_updated:
        await db.users.update_one(
            {"user_id": int(user_id)},
            {"$inc": {"coins_balance": requested_vc}},
        )
        return 409, {"detail": "Processing Queue Full - refilling reward pool via ad revenue!"}

    withdrawal_doc = {
        "user_id": int(user_id),
        "ton_wallet": ton_wallet,
        "vc_amount": requested_vc,
        "usd_value": usd_value,
        "ton_estimate": ton_value,
        "status": "pending_payout",
        "created_at": utc_now().isoformat(),
    }
    res = await db.withdrawals.insert_one(withdrawal_doc)
    await log_transaction(
        db,
        user_id=user_id,
        tx_type="withdrawal_request",
        amount_vc=-requested_vc,
        meta={"usd_value": usd_value, "ton_estimate": ton_value, "ton_wallet": ton_wallet},
    )

    return 200, {
        "ok": True,
        "message": (
            f"Withdrawal queued! {requested_vc:,} VC (~${usd_value:.4f} / {ton_value:.6f} TON) "
            "scheduled for payout to your TON wallet."
        ),
        "withdrawal": {
            "id": str(res.inserted_id),
            "vc_amount": requested_vc,
            "usd_value": usd_value,
            "ton_estimate": ton_value,
            "ton_wallet": ton_wallet,
            "status": "pending_payout",
            "created_at": withdrawal_doc["created_at"],
        },
        "user": serialize_user_doc(updated_user),
    }
