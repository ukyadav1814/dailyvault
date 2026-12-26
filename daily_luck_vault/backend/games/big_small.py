"""Module 1: Big / Small game logic.

Rules:
- Player predicts Big (8-14) or Small (1-7).
- Payout: 2x placed bet (net profit +bet).
- Honeymoon Stage: First-ever Big/Small turn is a forced win (positive onboarding).
- Normal win probability: 50%.
- Streak-breaker: After 2 consecutive wins, win probability drops to 35%.
"""

from __future__ import annotations

from typing import Any, Literal

from backend.games.engine import rng_float, rng_randint

SMALL_RANGE = (1, 7)
BIG_RANGE = (8, 14)

BASE_WIN_PROB = 0.50
STREAK_BREAKER_WIN_PROB = 0.35
STREAK_BREAKER_THRESHOLD = 2
PAYOUT_MULTIPLIER = 2.0


def play_big_small(
    choice: Literal["big", "small"],
    bet: int,
    consecutive_wins: int = 0,
    turns_played: int = 0,
) -> dict[str, Any]:
    """Execute one Big/Small round and return the authoritative result."""
    honeymoon_triggered = turns_played == 0
    streak_breaker_triggered = (not honeymoon_triggered) and (
        consecutive_wins >= STREAK_BREAKER_THRESHOLD
    )

    if honeymoon_triggered:
        win_prob = 1.0
    elif streak_breaker_triggered:
        win_prob = STREAK_BREAKER_WIN_PROB
    else:
        win_prob = BASE_WIN_PROB

    won = rng_float() < win_prob

    # Determine rolled value consistent with the authoritative outcome
    target_range = BIG_RANGE if choice == "big" else SMALL_RANGE
    other_range = SMALL_RANGE if choice == "big" else BIG_RANGE
    chosen_range = target_range if won else other_range
    rolled_value = rng_randint(chosen_range[0], chosen_range[1])
    rolled_side = "big" if rolled_value >= BIG_RANGE[0] else "small"

    payout = int(round(bet * PAYOUT_MULTIPLIER)) if won else 0
    net_delta = payout - bet
    new_streak = consecutive_wins + 1 if won else 0

    return {
        "game_name": "big_small",
        "choice": choice,
        "bet": bet,
        "rolled_value": rolled_value,
        "rolled_side": rolled_side,
        "won": won,
        "multiplier": PAYOUT_MULTIPLIER if won else 0.0,
        "payout": payout,
        "net_delta": net_delta,
        "new_consecutive_wins": new_streak,
        "honeymoon_active": honeymoon_triggered,
        "streak_breaker_active": streak_breaker_triggered,
        "applied_win_probability": win_prob,
        "message": (
            f"Rolled {rolled_value} ({rolled_side.upper()}) — You WON +{payout} VC!"
            if won
            else f"Rolled {rolled_value} ({rolled_side.upper()}) — Better luck next turn!"
        ),
    }
