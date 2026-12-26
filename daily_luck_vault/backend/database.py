"""Asynchronous MongoDB Atlas connection layer using Motor."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import PyMongoError

from backend.config import Settings, get_settings

logger = logging.getLogger("daily_luck_vault.database")

POOL_DOC_ID = "central_pool"


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def utc_today_str(now: Optional[datetime] = None) -> str:
    """Return current UTC date string in YYYY-MM-DD format."""
    ref = now or utc_now()
    return ref.astimezone(timezone.utc).strftime("%Y-%m-%d")


class DatabaseManager:
    """Manages the Motor MongoDB client lifecycle and collections."""

    def __init__(self) -> None:
        self.client: Optional[AsyncIOMotorClient] = None
        self.db: Optional[AsyncIOMotorDatabase] = None

    async def connect(self, settings: Optional[Settings] = None) -> None:
        cfg = settings or get_settings()
        logger.info("Connecting to MongoDB database '%s'...", cfg.mongodb_db_name)
        self.client = AsyncIOMotorClient(
            cfg.mongodb_uri,
            serverSelectionTimeoutMS=8000,
            uuidRepresentation="standard",
        )
        self.db = self.client[cfg.mongodb_db_name]

        # Ping to fail fast if Atlas URI / network is misconfigured
        await self.client.admin.command("ping")
        await self.ensure_indexes()
        await self.ensure_reward_pool(cfg)
        logger.info("MongoDB connection established and indexes ensured.")

    async def disconnect(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
            self.db = None
            logger.info("MongoDB connection closed.")

    def require_db(self) -> AsyncIOMotorDatabase:
        if self.db is None:
            raise RuntimeError("Database connection is not initialized.")
        return self.db

    @property
    def users(self):
        return self.require_db()["users"]

    @property
    def game_logs(self):
        return self.require_db()["game_logs"]

    @property
    def transactions(self):
        return self.require_db()["transactions"]

    @property
    def ad_logs(self):
        return self.require_db()["ad_logs"]

    @property
    def withdrawals(self):
        return self.require_db()["withdrawals"]

    @property
    def reward_pool(self):
        return self.require_db()["reward_pool"]

    async def ensure_indexes(self) -> None:
        """Create indexes required for performance, uniqueness, and anti-cheat."""
        await self.users.create_indexes(
            [
                IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user_id"),
                IndexModel([("referred_by", ASCENDING)], name="idx_referred_by"),
                IndexModel([("coins_balance", DESCENDING)], name="idx_leaderboard_vc"),
            ]
        )
        await self.game_logs.create_indexes(
            [
                IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_game_logs_user"),
                IndexModel([("game_name", ASCENDING), ("created_at", DESCENDING)], name="idx_game_logs_game"),
            ]
        )
        await self.transactions.create_indexes(
            [
                IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_tx_user"),
            ]
        )
        await self.ad_logs.create_indexes(
            [
                IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_ad_logs_user"),
                IndexModel(
                    [("ad_tx_id", ASCENDING)],
                    unique=True,
                    sparse=True,
                    name="uniq_ad_tx_id",
                ),
            ]
        )
        await self.withdrawals.create_indexes(
            [
                IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_withdraw_user"),
                IndexModel([("status", ASCENDING)], name="idx_withdraw_status"),
            ]
        )

    async def ensure_reward_pool(self, cfg: Settings) -> None:
        """Initialize central reward pool document if missing."""
        now = utc_now()
        try:
            await self.reward_pool.update_one(
                {"_id": POOL_DOC_ID},
                {
                    "$setOnInsert": {
                        "_id": POOL_DOC_ID,
                        "balance_usd": round(float(cfg.initial_reward_pool_usd), 6),
                        "gross_ad_revenue_usd": 0.0,
                        "weekly_ad_revenue_usd": 0.0,
                        "total_paid_usd": 0.0,
                        "total_ad_impressions": 0,
                        "updated_at": now.isoformat(),
                    }
                },
                upsert=True,
            )
        except PyMongoError as exc:
            logger.warning("Could not initialize reward_pool document: %s", exc)


db_manager = DatabaseManager()


def get_db_manager() -> DatabaseManager:
    """FastAPI dependency returning the singleton DatabaseManager."""
    return db_manager


def build_default_game_limits(cfg: Settings, today: Optional[str] = None) -> dict[str, Any]:
    """Build a fresh daily game limits dictionary."""
    limits = cfg.daily_limits_map()
    return {
        "big_small_turns": limits["big_small_turns"],
        "mines_turns": limits["mines_turns"],
        "crash_turns": limits["crash_turns"],
        "plinko_turns": limits["plinko_turns"],
        "spin_wheel_turns": limits["spin_wheel_turns"],
        "ad_extra_chances_used": 0,
        "last_reset_date": today or utc_today_str(),
    }


def serialize_user_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Strip MongoDB internal _id and never leak active secret game states."""
    limits = dict(doc.get("game_limits") or {})
    # Keep public alias `spin_turns` alongside `spin_wheel_turns` for GDD compatibility
    if "spin_wheel_turns" in limits:
        limits.setdefault("spin_turns", limits["spin_wheel_turns"])

    active_mines = doc.get("active_mines_game")
    public_mines = None
    if active_mines and active_mines.get("status") in {"active", "pending_rescue"}:
        public_mines = {
            "round_id": active_mines["round_id"],
            "status": active_mines["status"],
            "bet": active_mines["bet"],
            "mines_count": active_mines["mines_count"],
            "revealed_tiles": active_mines.get("revealed_tiles", []),
            "defused_tiles": active_mines.get("defused_tiles", []),
            "safe_clicks": active_mines.get("safe_clicks", 0),
            "current_multiplier": active_mines.get("current_multiplier", 1.0),
            "potential_payout": round(active_mines["bet"] * active_mines.get("current_multiplier", 1.0)),
            "rescue_used": active_mines.get("rescue_used", False),
            "pending_bomb_tile": active_mines.get("pending_bomb_tile"),
            "near_miss_jackpot_tile": active_mines.get("near_miss_jackpot_tile"),
        }

    active_crash = doc.get("active_crash_game")
    public_crash = None
    if active_crash and active_crash.get("status") == "active":
        public_crash = {
            "round_id": active_crash["round_id"],
            "status": "active",
            "bet": active_crash["bet"],
            "started_at": active_crash["started_at"],
            "growth_rate": active_crash["growth_rate"],
        }

    return {
        "user_id": int(doc["user_id"]),
        "username": doc.get("username") or f"player_{doc['user_id']}",
        "coins_balance": int(doc.get("coins_balance", 0)),
        "streak_days": int(doc.get("streak_days", 0)),
        "last_login_date": doc.get("last_login_date"),
        "last_checkin_date": doc.get("last_checkin_date"),
        "total_ads_watched": int(doc.get("total_ads_watched", 0)),
        "daily_ads_watched": int(doc.get("daily_ads_watched", 0)),
        "referred_by": doc.get("referred_by"),
        "verified_referrals_count": int(doc.get("verified_referrals_count", 0)),
        "is_verified_user": bool(doc.get("is_verified_user", False)),
        "game_limits": limits,
        "big_small_consecutive_wins": int(doc.get("big_small_consecutive_wins", 0)),
        "total_turns_played": int(doc.get("total_turns_played", 0)),
        "pending_ad_spin": bool(doc.get("pending_ad_spin", False)),
        "ton_wallet": doc.get("ton_wallet"),
        "date_created": doc.get("date_created"),
        "active_mines_game": public_mines,
        "active_crash_game": public_crash,
    }
