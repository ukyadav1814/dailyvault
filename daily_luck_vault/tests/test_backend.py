"""Unit, statistical probability, and security tests for Daily Luck Vault.

Uses only Python's standard library so it runs immediately without external DBs.
Run with:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.games.big_small import play_big_small
from backend.games.crash import (
    compute_near_miss_tip,
    generate_crash_point,
    play_crash_instant,
)
from backend.games.engine import normalize_game_name
from backend.games.mines import (
    apply_mines_ad_rescue,
    calculate_multiplier,
    get_adjacent_tiles,
    reveal_mines_tile,
    start_mines_round,
)
from backend.games.plinko import CENTER_SLOT_INDICES, PLINKO_ROWS, drop_plinko_ball
from backend.games.spin_wheel import spin_lucky_wheel


def _build_signed_init_data(bot_token: str, user_id: int, username: str) -> str:
    payload = {
        "auth_date": str(int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps({"id": user_id, "username": username}),
    }
    check_str = "\n".join(f"{k}={payload[k]}" for k in sorted(payload.keys()))
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    payload["hash"] = hmac.new(secret, check_str.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(payload)


class TestBigSmallGame(unittest.TestCase):
    def test_honeymoon_forced_win(self):
        for _ in range(50):
            res = play_big_small("big", bet=20, consecutive_wins=0, turns_played=0)
            self.assertTrue(res["won"])
            self.assertTrue(res["honeymoon_active"])
            self.assertGreaterEqual(res["rolled_value"], 8)
            self.assertLessEqual(res["rolled_value"], 14)
            self.assertEqual(res["payout"], 40)

            res_s = play_big_small("small", bet=30, consecutive_wins=0, turns_played=0)
            self.assertTrue(res_s["won"])
            self.assertGreaterEqual(res_s["rolled_value"], 1)
            self.assertLessEqual(res_s["rolled_value"], 7)

    def test_streak_breaker_probability_drops_to_35_percent(self):
        trials = 4000
        wins = 0
        for _ in range(trials):
            res = play_big_small("big", bet=10, consecutive_wins=2, turns_played=5)
            self.assertTrue(res["streak_breaker_active"])
            self.assertEqual(res["applied_win_probability"], 0.35)
            if res["won"]:
                wins += 1
        win_rate = wins / trials
        self.assertGreater(win_rate, 0.30)
        self.assertLess(win_rate, 0.40)

    def test_normal_probability_around_50_percent(self):
        trials = 4000
        wins = sum(
            1 for _ in range(trials)
            if play_big_small("small", bet=10, consecutive_wins=1, turns_played=3)["won"]
        )
        win_rate = wins / trials
        self.assertGreater(win_rate, 0.45)
        self.assertLess(win_rate, 0.55)


class TestMinesGame(unittest.TestCase):
    def test_multiplier_strictly_increases_above_one(self):
        for mines_count in range(1, 6):
            prev = 1.0
            for clicks in range(1, 8):
                m = calculate_multiplier(mines_count, clicks)
                self.assertGreater(m, prev, f"mines={mines_count}, clicks={clicks}")
                prev = m

    def test_honeymoon_protects_first_three_clicks(self):
        for _ in range(30):
            state = start_mines_round(bet=25, mines_count=5, turns_played=0)
            for idx in (0, 1, 2):
                state, ev = reveal_mines_tile(state, idx)
                self.assertEqual(ev["event"], "safe_tile")
                self.assertEqual(state["status"], "active")

    def test_bomb_triggers_rescue_and_adjacent_near_miss_then_defuses(self):
        state = start_mines_round(bet=50, mines_count=3, turns_played=5)
        # First reveal one safe tile to earn multiplier
        safe_tile = next(t for t in range(25) if t not in state["mine_positions"])
        state, ev_safe = reveal_mines_tile(state, safe_tile)
        self.assertEqual(ev_safe["event"], "safe_tile")
        mult_before_bomb = state["current_multiplier"]

        # Click a known bomb
        bomb_tile = state["mine_positions"][0]
        state, ev_bomb = reveal_mines_tile(state, bomb_tile)
        self.assertEqual(ev_bomb["event"], "bomb_hit_rescue_available")
        self.assertEqual(state["status"], "pending_rescue")
        self.assertIn(ev_bomb["near_miss_jackpot_tile"], get_adjacent_tiles(bomb_tile))

        # Apply Ad Rescue
        state, ev_rescue = apply_mines_ad_rescue(state)
        self.assertEqual(ev_rescue["event"], "bomb_defused")
        self.assertEqual(state["status"], "active")
        self.assertTrue(state["rescue_used"])
        self.assertEqual(state["current_multiplier"], mult_before_bomb)

        # Second bomb ends the round immediately (no second rescue)
        second_bomb = state["mine_positions"][0]
        state, ev_lost = reveal_mines_tile(state, second_bomb)
        self.assertEqual(ev_lost["event"], "bomb_hit_lost")
        self.assertEqual(state["status"], "lost")
        self.assertEqual(ev_lost["payout"], 0)


class TestCrashGame(unittest.TestCase):
    def test_weighted_crash_distribution(self):
        trials = 6000
        instant = normal = mega = 0
        for _ in range(trials):
            cp, tier = generate_crash_point()
            if tier == "instant_bust":
                self.assertGreaterEqual(cp, 1.01)
                self.assertLess(cp, 1.20)
                instant += 1
            elif tier == "normal":
                self.assertGreaterEqual(cp, 1.20)
                self.assertLessEqual(cp, 1.99)
                normal += 1
            else:
                self.assertGreater(cp, 5.00)
                mega += 1
        self.assertAlmostEqual(instant / trials, 0.35, delta=0.035)
        self.assertAlmostEqual(normal / trials, 0.50, delta=0.035)
        self.assertAlmostEqual(mega / trials, 0.15, delta=0.03)

    def test_near_miss_cashout_tip(self):
        self.assertEqual(compute_near_miss_tip(1.45), 1.40)
        self.assertEqual(compute_near_miss_tip(1.01), 1.01)
        res = play_crash_instant(bet=20, auto_cashout=20.0)
        self.assertFalse(res["won"])
        self.assertIsNotNone(res["near_miss_tip"])


class TestSpinWheelGame(unittest.TestCase):
    def test_weighted_slice_distribution(self):
        trials = 8000
        counts = {"small": 0, "medium": 0, "ad_spin": 0, "jackpot": 0}
        for _ in range(trials):
            res = spin_lucky_wheel()
            self.assertIn(res["slice_index"], range(8))
            counts[res["tier"]] += 1
        self.assertAlmostEqual(counts["small"] / trials, 0.70, delta=0.03)
        self.assertAlmostEqual(counts["medium"] / trials, 0.20, delta=0.03)
        self.assertAlmostEqual(counts["ad_spin"] / trials, 0.08, delta=0.02)
        self.assertAlmostEqual(counts["jackpot"] / trials, 0.02, delta=0.015)


class TestPlinkoGame(unittest.TestCase):
    def test_center_gravity_drift_95_percent_and_valid_path(self):
        trials = 6000
        center_hits = 0
        for _ in range(trials):
            res = drop_plinko_ball(bet=20)
            self.assertEqual(len(res["path"]), PLINKO_ROWS)
            self.assertEqual(res["path"].count("R"), res["slot_index"])
            if res["slot_index"] in CENTER_SLOT_INDICES:
                center_hits += 1
                self.assertIn(res["multiplier"], (0.2, 0.5))
        ratio = center_hits / trials
        self.assertAlmostEqual(ratio, 0.95, delta=0.02)


class TestHelpersAndSecurity(unittest.TestCase):
    def test_normalize_game_names(self):
        self.assertEqual(normalize_game_name("spin"), "spin_wheel")
        self.assertEqual(normalize_game_name("Big-Small"), "big_small")
        self.assertEqual(normalize_game_name("rocket"), "crash")
        self.assertIsNone(normalize_game_name("poker"))

    def test_telegram_init_data_hmac_verification(self):
        try:
            from backend.security import parse_referral_code, verify_telegram_init_data
        except ModuleNotFoundError:
            self.skipTest("fastapi not installed in this Python environment")

        token = "123456:TEST_BOT_TOKEN_FOR_HMAC"
        raw = _build_signed_init_data(token, user_id=777888, username="rahul_gamer")
        parsed = verify_telegram_init_data(raw, token, max_age_seconds=3600)
        self.assertEqual(parsed["user_obj"]["id"], 777888)
        self.assertEqual(parsed["user_obj"]["username"], "rahul_gamer")

        with self.assertRaises(ValueError):
            verify_telegram_init_data(raw + "tamper", token, max_age_seconds=3600)

        self.assertEqual(parse_referral_code("ref_12345"), 12345)
        self.assertEqual(parse_referral_code("987654"), 987654)
        self.assertIsNone(parse_referral_code("invalid"))


if __name__ == "__main__":
    unittest.main()
