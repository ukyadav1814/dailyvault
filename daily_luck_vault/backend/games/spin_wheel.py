"""Module 4: Lucky Spin Wheel (8 slices, weighted probability table).

Slice distribution table:
- 70.0%: Small win   (+5 VC)              -> slices [0, 2, 4, 6]
- 20.0%: Medium win  (+25 VC)             -> slices [1, 5]
-  8.0%: Spin Again  (via ad, 0 VC)       -> slice  [3]
-  2.0%: Jackpot     (+1000 VC)           -> slice  [7]
"""

from __future__ import annotations

from typing import Any

from backend.games.engine import rng_choice, rng_float

WHEEL_SLICES: list[dict[str, Any]] = [
    {"index": 0, "tier": "small", "label": "+5 VC", "coins": 5, "color": "#1e293b"},
    {"index": 1, "tier": "medium", "label": "+25 VC", "coins": 25, "color": "#4f46e5"},
    {"index": 2, "tier": "small", "label": "+5 VC", "coins": 5, "color": "#1e293b"},
    {"index": 3, "tier": "ad_spin", "label": "Ad Spin", "coins": 0, "color": "#0d9488"},
    {"index": 4, "tier": "small", "label": "+5 VC", "coins": 5, "color": "#1e293b"},
    {"index": 5, "tier": "medium", "label": "+25 VC", "coins": 25, "color": "#4f46e5"},
    {"index": 6, "tier": "small", "label": "+5 VC", "coins": 5, "color": "#1e293b"},
    {"index": 7, "tier": "jackpot", "label": "1000 VC", "coins": 1000, "color": "#d97706"},
]

TIER_WEIGHTS: list[tuple[str, float]] = [
    ("small", 0.70),
    ("medium", 0.20),
    ("ad_spin", 0.08),
    ("jackpot", 0.02),
]

TIER_TO_SLICES: dict[str, list[dict[str, Any]]] = {
    "small": [s for s in WHEEL_SLICES if s["tier"] == "small"],
    "medium": [s for s in WHEEL_SLICES if s["tier"] == "medium"],
    "ad_spin": [s for s in WHEEL_SLICES if s["tier"] == "ad_spin"],
    "jackpot": [s for s in WHEEL_SLICES if s["tier"] == "jackpot"],
}


def spin_lucky_wheel() -> dict[str, Any]:
    """Execute one weighted spin across the 8 visual slices."""
    roll = rng_float()
    cumulative = 0.0
    chosen_tier = "small"
    for tier, weight in TIER_WEIGHTS:
        cumulative += weight
        if roll < cumulative:
            chosen_tier = tier
            break

    slice_obj = rng_choice(TIER_TO_SLICES[chosen_tier])
    coins_won = int(slice_obj["coins"])
    grants_ad_spin = chosen_tier == "ad_spin"

    if chosen_tier == "jackpot":
        msg = "JACKPOT!! You won +1,000 VC on the Lucky Spin Wheel!"
    elif grants_ad_spin:
        msg = "Bonus Slice! Watch a quick ad to unlock a free Spin Again!"
    else:
        msg = f"Wheel landed on {slice_obj['label']}! Credited +{coins_won} VC."

    return {
        "game_name": "spin_wheel",
        "slice_index": slice_obj["index"],
        "tier": chosen_tier,
        "label": slice_obj["label"],
        "payout": coins_won,
        "net_delta": coins_won,
        "grants_ad_spin": grants_ad_spin,
        "is_jackpot": chosen_tier == "jackpot",
        "slices": WHEEL_SLICES,
        "message": msg,
    }
