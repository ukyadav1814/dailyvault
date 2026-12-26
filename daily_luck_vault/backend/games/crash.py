"""Module 3: Crash (Rocket Flight) weighted multiplier engine.

Probability distribution:
- 35%: Instant bust (1.01x - 1.15x, strictly < 1.20x)
- 50%: Normal flight (1.20x - 1.99x)
- 15%: High/Mega flight (5.01x - 15.00x, skewed toward 5x-9x)
"""

from __future__ import annotations

import math
import secrets
from datetime import datetime, timezone
from typing import Any

from backend.games.engine import rng_float, rng_uniform

GROWTH_RATE = 0.18  # multiplier(t) = exp(0.18 * t) -> 2x at ~3.85s, 5x at ~8.94s
INSTANT_BUST_PROB = 0.35
NORMAL_FLIGHT_PROB = 0.50  # remaining 0.15 is high flight
NEAR_MISS_OFFSET = 0.05
MAX_CASH_OUT_GRACE_SECONDS = 0.45


def generate_crash_point() -> tuple[float, str]:
    """Return (crash_point, tier) using the GDD weighted probability distribution."""
    roll = rng_float()
    if roll < INSTANT_BUST_PROB:
        # Instant bust: 1.01x .. 1.15x (< 1.20x)
        return round(rng_uniform(1.01, 1.15), 2), "instant_bust"
    if roll < INSTANT_BUST_PROB + NORMAL_FLIGHT_PROB:
        # Normal flight: 1.20x .. 1.99x
        return round(rng_uniform(1.20, 1.99), 2), "normal"
    # High/Mega flight (> 5.00x): skew towards 5.01..9.5x with rare spikes up to 15.00x
    tail = rng_float() ** 1.65
    crash_point = 5.01 + tail * (15.00 - 5.01)
    return round(crash_point, 2), "mega_flight"


def multiplier_at_elapsed(elapsed_seconds: float, growth_rate: float = GROWTH_RATE) -> float:
    """Compute rocket multiplier from elapsed flight time in seconds."""
    if elapsed_seconds <= 0:
        return 1.00
    return round(max(1.00, math.exp(growth_rate * elapsed_seconds)), 2)


def time_for_multiplier(target_multiplier: float, growth_rate: float = GROWTH_RATE) -> float:
    if target_multiplier <= 1.0:
        return 0.0
    return math.log(target_multiplier) / growth_rate


def compute_near_miss_tip(crash_point: float) -> float:
    """Return the psychological Near-Miss optimal cashout hint (e.g., 1.45x -> 1.40x)."""
    return round(max(1.01, crash_point - NEAR_MISS_OFFSET), 2)


def start_crash_round(bet: int) -> dict[str, Any]:
    """Create a fresh server-authoritative Crash round (hides crash_point)."""
    crash_point, tier = generate_crash_point()
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "round_id": secrets.token_hex(8),
        "status": "active",
        "bet": int(bet),
        "crash_point": crash_point,  # Server-secret until round ends
        "tier": tier,
        "started_at": now_iso,
        "growth_rate": GROWTH_RATE,
    }


def evaluate_crash_tick(state: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Evaluate current live multiplier against hidden crash_point."""
    ref = now or datetime.now(timezone.utc)
    started = datetime.fromisoformat(state["started_at"])
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (ref - started).total_seconds())
    current_mult = multiplier_at_elapsed(elapsed, state.get("growth_rate", GROWTH_RATE))
    crash_point = float(state["crash_point"])

    if current_mult >= crash_point:
        tip = compute_near_miss_tip(crash_point)
        return {
            "crashed": True,
            "multiplier": crash_point,
            "crash_point": crash_point,
            "tier": state.get("tier"),
            "elapsed_seconds": round(elapsed, 2),
            "near_miss_tip": tip,
            "near_miss_message": (
                f"Crashed at {crash_point:.2f}x! Ideal cashout tip was {tip:.2f}x."
            ),
        }
    return {
        "crashed": False,
        "multiplier": current_mult,
        "elapsed_seconds": round(elapsed, 2),
    }


def play_crash_instant(bet: int, auto_cashout: float) -> dict[str, Any]:
    """Single-shot Crash round for automated/quick API calls."""
    crash_point, tier = generate_crash_point()
    target = round(max(1.01, float(auto_cashout)), 2)
    won = target < crash_point
    payout = round(bet * target) if won else 0
    tip = compute_near_miss_tip(crash_point)
    return {
        "game_name": "crash",
        "bet": bet,
        "target_cashout": target,
        "crash_point": crash_point,
        "tier": tier,
        "won": won,
        "multiplier": target if won else 0.0,
        "payout": payout,
        "net_delta": payout - bet,
        "near_miss_tip": None if won else tip,
        "message": (
            f"Cashed out at {target:.2f}x before {crash_point:.2f}x crash — Won +{payout} VC!"
            if won
            else f"Rocket crashed at {crash_point:.2f}x! Optimal cashout tip was {tip:.2f}x."
        ),
    }
