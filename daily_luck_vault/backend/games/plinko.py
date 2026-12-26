"""Module 5: Plinko with Center-Gravity Drift Algorithm.

Board layout:
- 8 peg rows -> 9 bottom multiplier slots:
  [10.0x, 5.0x, 2.0x, 0.5x, 0.2x, 0.5x, 2.0x, 5.0x, 10.0x]
- Center-gravity drift ensures 95% of drops land inside the central low-multiplier
  zone (indices 3, 4, 5 -> 0.5x / 0.2x / 0.5x).
- Bounce path construction applies an 85% dampening bias pulling the ball back
  toward the target center trajectory so the client animation matches the server
  result smoothly.
"""

from __future__ import annotations

from typing import Any

from backend.games.engine import rng_float

PLINKO_ROWS = 8
PLINKO_SLOTS: list[float] = [10.0, 5.0, 2.0, 0.5, 0.2, 0.5, 2.0, 5.0, 10.0]
CENTER_SLOT_INDICES = {3, 4, 5}
CENTER_GRAVITY_DAMPENING = 0.85

# Sum = 1.000 (Center slots 3,4,5 sum to 0.950 = 95%)
SLOT_PROBABILITIES: list[tuple[int, float]] = [
    (0, 0.0025),  # 10.0x
    (1, 0.0065),  # 5.0x
    (2, 0.0160),  # 2.0x
    (3, 0.2000),  # 0.5x
    (4, 0.5500),  # 0.2x
    (5, 0.2000),  # 0.5x
    (6, 0.0160),  # 2.0x
    (7, 0.0065),  # 5.0x
    (8, 0.0025),  # 10.0x
]


def _choose_target_slot() -> int:
    roll = rng_float()
    cumulative = 0.0
    for slot_idx, prob in SLOT_PROBABILITIES:
        cumulative += prob
        if roll < cumulative:
            return slot_idx
    return 4


def _build_drift_path(target_slot: int, rows: int = PLINKO_ROWS) -> list[str]:
    """Generate an authentic Left/Right bounce sequence summing to `target_slot`.

    At each row, prefers moves that keep the ball pulled toward the center
    axis using the 85% dampening factor while guaranteeing exact landing in
    `target_slot`.
    """
    rights_needed = target_slot
    path: list[str] = []
    pos = 0.0

    for row in range(rows):
        steps_left = rows - row
        lefts_needed = steps_left - rights_needed

        if rights_needed <= 0:
            move = "L"
        elif lefts_needed <= 0:
            move = "R"
        else:
            # Bias toward center (index = row / 2) by dampening factor 0.85
            center = row / 2.0
            if pos > center:
                move = "L" if rng_float() < CENTER_GRAVITY_DAMPENING else "R"
            elif pos < center:
                move = "R" if rng_float() < CENTER_GRAVITY_DAMPENING else "L"
            else:
                move = "R" if rng_float() < (rights_needed / steps_left) else "L"

        path.append(move)
        if move == "R":
            rights_needed -= 1
            pos += 1.0

    return path


def drop_plinko_ball(bet: int) -> dict[str, Any]:
    """Execute one server-authoritative Plinko drop."""
    slot_index = _choose_target_slot()
    multiplier = PLINKO_SLOTS[slot_index]
    path = _build_drift_path(slot_index, PLINKO_ROWS)
    payout = int(round(bet * multiplier))
    net_delta = payout - bet
    landed_center = slot_index in CENTER_SLOT_INDICES

    return {
        "game_name": "plinko",
        "bet": bet,
        "rows": PLINKO_ROWS,
        "slots": PLINKO_SLOTS,
        "slot_index": slot_index,
        "path": path,
        "multiplier": multiplier,
        "payout": payout,
        "net_delta": net_delta,
        "landed_center": landed_center,
        "gravity_dampening": CENTER_GRAVITY_DAMPENING,
        "message": (
            f"Ball hit {multiplier}x slot — Won {payout} VC!"
            if multiplier >= 1.0
            else f"Ball drifted into {multiplier}x slot — Returned {payout} VC."
        ),
    }
