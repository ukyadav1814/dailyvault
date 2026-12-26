"""Centralized environment configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from `.env` and process environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Environment
    dev_mode: bool = True
    allow_mock_auth: bool = True
    log_level: str = "INFO"

    # MongoDB Atlas
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "daily_luck_vault"

    # Telegram Bot
    bot_token: str = ""
    bot_username: str = "DailyLuckVaultBot"
    webapp_url: str = "https://your-domain.example.com"
    backend_url: str = "http://127.0.0.1:8000"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "*"
    serve_frontend: bool = True

    # Adsgram Monetization
    adsgram_block_id: str = ""
    adsgram_s2s_secret: str = "change-this-adsgram-secret"
    ad_ecpm_usd: float = 1.50
    reward_pool_share: float = 0.50
    ad_reward_coins: int = 50
    ad_cooldown_seconds: int = 5
    max_daily_ad_refills: int = 2

    # Economy & Daily Limits
    welcome_bonus_vc: int = 500
    referral_bonus_vc: int = 500
    daily_streak_base_vc: int = 50
    daily_streak_step_vc: int = 25
    daily_streak_max_vc: int = 250
    min_bet_vc: int = 10
    max_bet_vc: int = 100

    daily_limit_big_small: int = 2
    daily_limit_mines: int = 2
    daily_limit_crash: int = 2
    daily_limit_plinko: int = 2
    daily_limit_spin_wheel: int = 3

    # Tokenomics & Proof-of-Work Withdrawal Lock
    vc_to_usd_rate: float = 0.000003
    ton_price_usd: float = 5.00
    withdraw_min_vc: int = 5000
    withdraw_min_streak_days: int = 5
    withdraw_min_verified_referrals: int = 2
    withdraw_min_ads_watched: int = 15
    enforce_withdraw_window: bool = True
    withdraw_window_weekday: int = 6  # Monday=0 ... Sunday=6
    withdraw_window_start_hour_utc: int = 18
    withdraw_window_end_hour_utc: int = 20
    initial_reward_pool_usd: float = 0.0

    # Security / Anti-Cheat
    verify_telegram_init_data: bool = False
    init_data_max_age_seconds: int = 86400
    rate_limit_requests_per_minute: int = 120

    @field_validator("cors_origins")
    @classmethod
    def _strip_origins(cls, v: str) -> str:
        return v.strip() or "*"

    @property
    def cors_origin_list(self) -> List[str]:
        if self.cors_origins == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def revenue_per_ad_usd(self) -> float:
        return self.ad_ecpm_usd / 1000.0

    @property
    def pool_contribution_per_ad_usd(self) -> float:
        return self.revenue_per_ad_usd * self.reward_pool_share

    @property
    def must_verify_init_data(self) -> bool:
        """Force strict Telegram initData HMAC checks outside dev mode."""
        return (not self.dev_mode) or self.verify_telegram_init_data

    def daily_limits_map(self) -> dict[str, int]:
        return {
            "big_small_turns": self.daily_limit_big_small,
            "mines_turns": self.daily_limit_mines,
            "crash_turns": self.daily_limit_crash,
            "plinko_turns": self.daily_limit_plinko,
            "spin_wheel_turns": self.daily_limit_spin_wheel,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()
