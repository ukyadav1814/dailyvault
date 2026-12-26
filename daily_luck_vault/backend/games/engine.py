"""Shared game engine utilities, canonical game names, and CSPRNG wrapper."""

from __future__ import annotations

import secrets
from typing import Optional

_RNG = secrets.SystemRandom()

CANONICAL_GAMES = ("big_small", "mines", "crash", "plinko", "spin_wheel")

GAME_LIMIT_FIELD_MAP: dict[str, str] = {
    "big_small": "big_small_turns",
    "mines": "mines_turns",
    "crash": "crash_turns",
    "plinko": "plinko_turns",
    "spin_wheel": "spin_wheel_turns",
    "spin": "spin_wheel_turns",
}

GAME_DISPLAY_NAMES: dict[str, str] = {
    "big_small": "Big / Small",
    "mines": "Mines 5x5",
    "crash": "Crash Rocket",
    "plinko": "Plinko",
    "spin_wheel": "Lucky Spin Wheel",
}


def normalize_game_name(name: str) -> Optional[str]:
    """Normalize aliases (e.g. 'spin', 'big-small') to canonical game keys."""
    cleaned = name.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "spin": "spin_wheel",
        "lucky_spin": "spin_wheel",
        "lucky_spin_wheel": "spin_wheel",
        "bigsmall": "big_small",
        "rocket": "crash",
    }
    cleaned = aliases.get(cleaned, cleaned)
    return cleaned if cleaned in CANONICAL_GAMES else None


def get_limit_field(canonical_game: str) -> str:
    return GAME_LIMIT_FIELD_MAP[canonical_game]


def rng_float() -> float:
    """Return cryptographically strong uniform float in [0.0, 1.0)."""
    return _RNG.random()


def rng_uniform(low: float, high: float) -> float:
    """Return cryptographically strong uniform float in [low, high]."""
    return _RNG.uniform(low, high)


def rng_randint(low: int, high: int) -> int:
    """Return cryptographically strong integer in [low, high] inclusive."""
    return _RNG.randint(low, high)


def rng_choice(seq):
    return _RNG.choice(seq)


def rng_sample(population, k: int):
    return _RNG.sample(population, k)
