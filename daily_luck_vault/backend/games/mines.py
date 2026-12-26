"""Module 2: Mines (5x5 Grid) game logic with Near-Miss and Ad Rescue.

Notes on multiplier math:
The GDD sketch wrote `((25 - m) / (25 - k)) ^ 1.15`, which evaluates to < 1.0x
on early clicks when `m > k` (e.g., 5 mines, 1 click -> (20/24)^1.15 = 0.81x).
To keep multipliers strictly increasing and fair from click #1, this engine
computes the true cumulative safe-pick odds with a mild house edge:
    fair = prod((25 - i) / (25 - m - i) for i in range(safe_clicks))
    mult = round(1.0 + (fair - 1.0) * 0.92, 2)
"""

from __future__ import annotations

import secrets
from typing import Any, Optional

from backend.games.engine import rng_choice, rng_sample

GRID_SIZE = 5
TOTAL_TILES = GRID_SIZE * GRID_SIZE  # 25
MIN_MINES = 1
MAX_MINES = 5
HONEYMOON_SAFE_CLICKS = 3
NEAR_MISS_JACKPOT_VC = 1000
HOUSE_CURVE_FACTOR = 0.92


def calculate_multiplier(mines_count: int, safe_clicks: int) -> float:
    """Calculate strictly increasing cashout multiplier for safe reveals."""
    if safe_clicks <= 0:
        return 1.0
    max_safe = TOTAL_TILES - mines_count
    safe_clicks = min(safe_clicks, max_safe)
    fair = 1.0
    for i in range(safe_clicks):
        fair *= (TOTAL_TILES - i) / (TOTAL_TILES - mines_count - i)
    adjusted = 1.0 + (fair - 1.0) * HOUSE_CURVE_FACTOR
    return round(max(1.01, adjusted), 2)


def get_adjacent_tiles(tile_index: int) -> list[int]:
    """Return orthogonal-first neighboring tile indices on the 5x5 grid."""
    row, col = divmod(tile_index, GRID_SIZE)
    orthogonal: list[int] = []
    diagonal: list[int] = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            nr, nc = row + dr, col + dc
            if 0 <= nr < GRID_SIZE and 0 <= nc < GRID_SIZE:
                idx = nr * GRID_SIZE + nc
                if dr == 0 or dc == 0:
                    orthogonal.append(idx)
                else:
                    diagonal.append(idx)
    return orthogonal + diagonal


def pick_near_miss_jackpot_tile(
    bomb_tile: int,
    mine_positions: list[int],
    revealed_tiles: list[int],
) -> Optional[int]:
    """Select an unrevealed tile adjacent to the bomb for the Near-Miss display."""
    mine_set = set(mine_positions)
    revealed_set = set(revealed_tiles)
    neighbors = get_adjacent_tiles(bomb_tile)
    preferred = [t for t in neighbors if t not in mine_set and t not in revealed_set]
    if preferred:
        return preferred[0]
    fallback_unrevealed = [t for t in neighbors if t not in revealed_set]
    if fallback_unrevealed:
        return fallback_unrevealed[0]
    return neighbors[0] if neighbors else None


def start_mines_round(bet: int, mines_count: int, turns_played: int = 0) -> dict[str, Any]:
    """Create a fresh server-authoritative 5x5 Mines state."""
    mines_count = max(MIN_MINES, min(MAX_MINES, int(mines_count)))
    mine_positions = sorted(rng_sample(range(TOTAL_TILES), mines_count))
    return {
        "round_id": secrets.token_hex(8),
        "status": "active",
        "bet": int(bet),
        "mines_count": mines_count,
        "mine_positions": mine_positions,  # NEVER sent to client until game ends
        "revealed_tiles": [],
        "defused_tiles": [],
        "safe_clicks": 0,
        "current_multiplier": 1.0,
        "rescue_used": False,
        "honeymoon_active": turns_played == 0,
        "pending_bomb_tile": None,
        "near_miss_jackpot_tile": None,
    }


def reveal_mines_tile(state: dict[str, Any], tile_index: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Process one tile reveal on an active Mines round.

    Returns (updated_state, public_event_payload).
    """
    if state.get("status") != "active":
        raise ValueError("No active Mines board ready for tile clicks.")
    if not (0 <= tile_index < TOTAL_TILES):
        raise ValueError("Tile index must be between 0 and 24.")

    revealed = list(state.get("revealed_tiles", []))
    defused = list(state.get("defused_tiles", []))
    if tile_index in revealed or tile_index in defused:
        raise ValueError("Tile was already revealed.")

    mines = list(state["mine_positions"])
    click_number = state.get("safe_clicks", 0) + 1

    # Honeymoon stage: guarantee first 3 clicks are safe on the user's very first Mines game
    if (
        state.get("honeymoon_active")
        and click_number <= HONEYMOON_SAFE_CLICKS
        and tile_index in mines
    ):
        candidates = [
            t for t in range(TOTAL_TILES)
            if t not in mines and t not in revealed and t not in defused and t != tile_index
        ]
        if candidates:
            mines.remove(tile_index)
            mines.append(rng_choice(candidates))
            mines.sort()
            state["mine_positions"] = mines

    if tile_index in mines:
        near_miss_tile = pick_near_miss_jackpot_tile(tile_index, mines, revealed)
        state["near_miss_jackpot_tile"] = near_miss_tile
        state["pending_bomb_tile"] = tile_index

        if not state.get("rescue_used", False):
            # Offer Ad Rescue before finalizing loss
            state["status"] = "pending_rescue"
            return state, {
                "event": "bomb_hit_rescue_available",
                "tile_index": tile_index,
                "can_rescue": True,
                "status": "pending_rescue",
                "current_multiplier": state["current_multiplier"],
                "potential_payout": round(state["bet"] * state["current_multiplier"]),
                "near_miss_jackpot_tile": near_miss_tile,
                "near_miss_message": (
                    f"SO CLOSE! The +{NEAR_MISS_JACKPOT_VC} VC Jackpot box was right next to your click!"
                ),
            }

        # Rescue already spent -> final game over
        state["status"] = "lost"
        return state, {
            "event": "bomb_hit_lost",
            "tile_index": tile_index,
            "can_rescue": False,
            "status": "lost",
            "payout": 0,
            "mine_positions": mines,
            "near_miss_jackpot_tile": near_miss_tile,
            "near_miss_message": (
                f"BOOM! Near-Miss: the +{NEAR_MISS_JACKPOT_VC} VC Jackpot was right next to tile #{tile_index + 1}."
            ),
        }

    # Safe gold coin revealed
    revealed.append(tile_index)
    state["revealed_tiles"] = revealed
    safe_clicks = state.get("safe_clicks", 0) + 1
    state["safe_clicks"] = safe_clicks
    new_mult = calculate_multiplier(state["mines_count"], safe_clicks)
    state["current_multiplier"] = new_mult
    potential_payout = round(state["bet"] * new_mult)

    # Auto-win if all safe tiles cleared
    max_safe = TOTAL_TILES - state["mines_count"]
    if safe_clicks >= max_safe:
        state["status"] = "cashed_out"
        return state, {
            "event": "board_cleared",
            "tile_index": tile_index,
            "status": "cashed_out",
            "safe_clicks": safe_clicks,
            "current_multiplier": new_mult,
            "payout": potential_payout,
            "mine_positions": mines,
            "message": f"INCREDIBLE! You cleared every safe tile and won {potential_payout} VC!",
        }

    return state, {
        "event": "safe_tile",
        "tile_index": tile_index,
        "status": "active",
        "safe_clicks": safe_clicks,
        "current_multiplier": new_mult,
        "potential_payout": potential_payout,
        "next_multiplier": calculate_multiplier(state["mines_count"], safe_clicks + 1),
        "honeymoon_safe_remaining": max(
            0,
            HONEYMOON_SAFE_CLICKS - safe_clicks if state.get("honeymoon_active") else 0,
        ),
    }


def apply_mines_ad_rescue(state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Defuse the pending bomb via Ad Rescue and keep the player's multiplier."""
    if state.get("status") != "pending_rescue":
        raise ValueError("No bomb pending rescue for this Mines game.")
    if state.get("rescue_used", False):
        raise ValueError("Ad Rescue was already used in this Mines game.")

    bomb_tile = state.get("pending_bomb_tile")
    if bomb_tile is not None:
        defused = list(state.get("defused_tiles", []))
        if bomb_tile not in defused:
            defused.append(bomb_tile)
        state["defused_tiles"] = defused
        # Remove defused tile from active mine set so user won't re-hit it
        mines = [m for m in state["mine_positions"] if m != bomb_tile]
        state["mine_positions"] = mines

    state["rescue_used"] = True
    state["pending_bomb_tile"] = None
    state["status"] = "active"

    return state, {
        "event": "bomb_defused",
        "defused_tile": bomb_tile,
        "status": "active",
        "current_multiplier": state["current_multiplier"],
        "potential_payout": round(state["bet"] * state["current_multiplier"]),
        "message": "Bomb defused via Ad Rescue! Continue revealing or Cash Out now.",
    }
