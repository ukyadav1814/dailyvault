"""Pydantic v2 request and response schemas for Daily Luck Vault."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


GameName = Literal["big_small", "mines", "crash", "plinko", "spin_wheel", "spin"]
AdRewardType = Literal["coins", "extra_turn", "mines_rescue", "spin_again"]


class RegisterRequest(BaseModel):
    user_id: int = Field(..., gt=0, description="Unique Telegram numeric user ID.")
    username: Optional[str] = Field(default=None, max_length=64)
    referred_by: Optional[str | int] = Field(
        default=None,
        description="Optional referrer Telegram ID or code like 'ref_12345'.",
    )

    @field_validator("username")
    @classmethod
    def _clean_username(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lstrip("@")
        return cleaned[:64] if cleaned else None


class PlayGameRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    # Shared fields
    bet: Optional[int] = Field(default=None, ge=0, description="Wager in Vault Coins (VC).")
    action: Optional[str] = Field(
        default=None,
        description="Game-specific action (e.g., start/reveal/cashout/give_up for Mines; start/tick/cashout/play for Crash).",
    )
    round_id: Optional[str] = Field(default=None, max_length=64)

    # Big / Small
    choice: Optional[Literal["big", "small"]] = Field(default=None)

    # Mines
    mines_count: Optional[int] = Field(default=3, ge=1, le=5)
    tile_index: Optional[int] = Field(default=None, ge=0, le=24)
    picks: Optional[list[int]] = Field(
        default=None,
        description="Optional list of tile indices for single-shot Mines quick play.",
    )

    # Crash
    auto_cashout: Optional[float] = Field(
        default=None,
        ge=1.01,
        le=100.0,
        description="Target auto-cashout multiplier for single-shot Crash play.",
    )
    client_multiplier: Optional[float] = Field(
        default=None,
        ge=1.0,
        le=100.0,
        description="Optional client-displayed multiplier during cashout (verified server-side).",
    )


class WatchAdRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    reward_type: AdRewardType = Field(default="coins")
    target_game: Optional[GameName] = Field(
        default=None,
        description="Required when reward_type='extra_turn'.",
    )
    ad_tx_id: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Optional unique transaction ID from Adsgram to block replays.",
    )


class ClaimStreakRequest(BaseModel):
    user_id: int = Field(..., gt=0)


class WithdrawRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    ton_wallet: str = Field(..., min_length=16, max_length=128, description="Recipient TON wallet address.")
    vc_amount: Optional[int] = Field(default=None, ge=1)

    @field_validator("ton_wallet")
    @classmethod
    def _clean_wallet(cls, v: str) -> str:
        wallet = v.strip()
        if not wallet or " " in wallet:
            raise ValueError("Please provide a valid TON wallet address without spaces.")
        return wallet


class ApiMessage(BaseModel):
    ok: bool = True
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class GameLimitsResponse(BaseModel):
    big_small_turns: int
    mines_turns: int
    crash_turns: int
    plinko_turns: int
    spin_wheel_turns: int
    spin_turns: Optional[int] = None
    ad_extra_chances_used: int = 0
    last_reset_date: str


class UserResponse(BaseModel):
    user_id: int
    username: str
    coins_balance: int
    streak_days: int
    last_login_date: Optional[str] = None
    last_checkin_date: Optional[str] = None
    total_ads_watched: int
    daily_ads_watched: int = 0
    referred_by: Optional[int] = None
    verified_referrals_count: int
    is_verified_user: bool
    game_limits: dict[str, Any]
    big_small_consecutive_wins: int = 0
    total_turns_played: int = 0
    pending_ad_spin: bool = False
    ton_wallet: Optional[str] = None
    date_created: Optional[str] = None
    active_mines_game: Optional[dict[str, Any]] = None
    active_crash_game: Optional[dict[str, Any]] = None


class RegisterResponse(BaseModel):
    ok: bool = True
    created: bool
    message: str
    welcome_bonus_vc: int = 0
    referral_linked: bool = False
    user: dict[str, Any]
