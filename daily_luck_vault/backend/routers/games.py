"""Game play endpoints for all 5 Daily Luck Vault arcade modules."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo import ReturnDocument

from backend.config import Settings, get_settings
from backend.database import DatabaseManager, get_db_manager, serialize_user_doc, utc_now
from backend.games.big_small import play_big_small
from backend.games.crash import (
    MAX_CASH_OUT_GRACE_SECONDS,
    compute_near_miss_tip,
    evaluate_crash_tick,
    multiplier_at_elapsed,
    play_crash_instant,
    start_crash_round,
    time_for_multiplier,
)
from backend.games.engine import get_limit_field, normalize_game_name
from backend.games.mines import (
    apply_mines_ad_rescue,
    reveal_mines_tile,
    start_mines_round,
)
from backend.games.plinko import drop_plinko_ball
from backend.games.spin_wheel import spin_lucky_wheel
from backend.schemas import PlayGameRequest
from backend.security import assert_actor_matches, get_verified_tg_user_id
from backend.services.user_service import (
    get_user_or_none,
    log_game_round,
    log_transaction,
    trigger_verification_lock,
)

router = APIRouter(prefix="/api", tags=["Games"])


def _validate_bet(bet: Optional[int], cfg: Settings) -> int:
    if bet is None:
        raise HTTPException(status_code=400, detail="Bet amount is required for this game.")
    bet_int = int(bet)
    if bet_int < cfg.min_bet_vc or bet_int > cfg.max_bet_vc:
        raise HTTPException(
            status_code=400,
            detail=f"Bet must be between {cfg.min_bet_vc} and {cfg.max_bet_vc} VC.",
        )
    return bet_int


async def _atomic_deduct_turn_and_bet(
    db: DatabaseManager,
    user_id: int,
    canonical_game: str,
    bet: int,
    extra_inc: Optional[dict[str, int]] = None,
    extra_set: Optional[dict] = None,
    extra_filter: Optional[dict] = None,
) -> dict:
    """Atomically verify remaining turn + VC balance and deduct both in one MongoDB op."""
    limit_field = get_limit_field(canonical_game)
    query: dict = {
        "user_id": int(user_id),
        f"game_limits.{limit_field}": {"$gte": 1},
    }
    if bet > 0:
        query["coins_balance"] = {"$gte": int(bet)}
    if extra_filter:
        query.update(extra_filter)

    inc_ops: dict[str, int] = {
        f"game_limits.{limit_field}": -1,
        "total_turns_played": 1,
    }
    if bet > 0:
        inc_ops["coins_balance"] = -int(bet)
    if extra_inc:
        inc_ops.update(extra_inc)

    update_ops: dict = {"$inc": inc_ops}
    set_ops: dict = {"last_login_date": utc_now().isoformat()}
    if extra_set:
        set_ops.update(extra_set)
    update_ops["$set"] = set_ops

    updated = await db.users.find_one_and_update(
        query,
        update_ops,
        return_document=ReturnDocument.AFTER,
    )
    if updated:
        return updated

    # Provide a clear, specific error message when the atomic guard rejects
    latest = await db.users.find_one({"user_id": int(user_id)})
    if not latest:
        raise HTTPException(status_code=404, detail="User not found.")
    if int((latest.get("game_limits") or {}).get(limit_field, 0)) < 1:
        raise HTTPException(
            status_code=400,
            detail=f"No daily turns left for {canonical_game.replace('_', ' ').title()}. Watch an ad to refill!",
        )
    if bet > 0 and int(latest.get("coins_balance", 0)) < bet:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient Vault Coins. You have {latest.get('coins_balance', 0)} VC.",
        )
    raise HTTPException(
        status_code=409,
        detail="An active round is already in progress. Finish or cash it out first.",
    )


@router.get("/games/history/{user_id}")
async def api_game_history(
    user_id: int,
    limit: int = 20,
    db: DatabaseManager = Depends(get_db_manager),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(user_id, verified_uid)
    safe_limit = max(1, min(100, int(limit)))
    cursor = db.game_logs.find(
        {"user_id": int(user_id)},
        {"_id": 0},
    ).sort("created_at", -1).limit(safe_limit)
    rows = await cursor.to_list(length=safe_limit)
    return {"ok": True, "history": rows}


@router.post("/play/{game_name}")
async def api_play_game(
    game_name: str,
    payload: PlayGameRequest,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(payload.user_id, verified_uid)
    canonical = normalize_game_name(game_name)
    if not canonical:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown game '{game_name}'. Valid games: big_small, mines, crash, plinko, spin_wheel.",
        )

    user = await get_user_or_none(db, cfg, payload.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found. Please register first.")

    # ------------------------------------------------------------------
    # MODULE 1: BIG / SMALL
    # ------------------------------------------------------------------
    if canonical == "big_small":
        if payload.choice not in ("big", "small"):
            raise HTTPException(status_code=400, detail="choice must be 'big' or 'small'.")
        bet = _validate_bet(payload.bet, cfg)

        # Deduct bet & turn atomically
        after_deduct = await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="big_small",
            bet=bet,
            extra_inc={"big_small_turns_played": 1},
        )
        prior_wins = int(user.get("big_small_consecutive_wins", 0))
        prior_played = int(user.get("big_small_turns_played", 0))
        result = play_big_small(
            choice=payload.choice,
            bet=bet,
            consecutive_wins=prior_wins,
            turns_played=prior_played,
        )

        updated_user = await db.users.find_one_and_update(
            {"user_id": int(payload.user_id)},
            {
                "$inc": {"coins_balance": int(result["payout"])},
                "$set": {"big_small_consecutive_wins": int(result["new_consecutive_wins"])},
            },
            return_document=ReturnDocument.AFTER,
        ) or after_deduct

        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_game_round(
            db,
            payload.user_id,
            "big_small",
            bet=bet,
            payout=result["payout"],
            multiplier=result["multiplier"],
            outcome="win" if result["won"] else "loss",
            meta={
                "choice": payload.choice,
                "rolled_value": result["rolled_value"],
                "honeymoon": result["honeymoon_active"],
                "streak_breaker": result["streak_breaker_active"],
            },
        )
        await log_transaction(db, payload.user_id, "game_bet", -bet, {"game": "big_small"})
        if result["payout"] > 0:
            await log_transaction(db, payload.user_id, "game_win", result["payout"], {"game": "big_small"})

        return {
            "ok": True,
            "result": result,
            "verification_event": verification,
            "user": serialize_user_doc(updated_user),
        }

    # ------------------------------------------------------------------
    # MODULE 2: MINES (5x5 Grid)
    # ------------------------------------------------------------------
    if canonical == "mines":
        return await _handle_mines(db, cfg, user, payload)

    # ------------------------------------------------------------------
    # MODULE 3: CRASH (Rocket Flight)
    # ------------------------------------------------------------------
    if canonical == "crash":
        return await _handle_crash(db, cfg, user, payload)

    # ------------------------------------------------------------------
    # MODULE 4: LUCKY SPIN WHEEL (Free 3/day)
    # ------------------------------------------------------------------
    if canonical == "spin_wheel":
        await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="spin_wheel",
            bet=0,
        )
        result = spin_lucky_wheel()
        update_doc: dict = {}
        if result["payout"] > 0:
            update_doc["$inc"] = {"coins_balance": int(result["payout"])}
        if result["grants_ad_spin"]:
            update_doc["$set"] = {"pending_ad_spin": True}

        if update_doc:
            updated_user = await db.users.find_one_and_update(
                {"user_id": int(payload.user_id)},
                update_doc,
                return_document=ReturnDocument.AFTER,
            )
        else:
            updated_user = await db.users.find_one({"user_id": int(payload.user_id)})

        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_game_round(
            db,
            payload.user_id,
            "spin_wheel",
            bet=0,
            payout=result["payout"],
            multiplier=0.0,
            outcome=result["tier"],
            meta={"slice_index": result["slice_index"], "grants_ad_spin": result["grants_ad_spin"]},
        )
        if result["payout"] > 0:
            await log_transaction(
                db,
                payload.user_id,
                "game_win",
                result["payout"],
                {"game": "spin_wheel", "tier": result["tier"]},
            )

        return {
            "ok": True,
            "result": result,
            "verification_event": verification,
            "user": serialize_user_doc(updated_user),
        }

    # ------------------------------------------------------------------
    # MODULE 5: PLINKO (Center-Gravity Drift)
    # ------------------------------------------------------------------
    if canonical == "plinko":
        bet = _validate_bet(payload.bet, cfg)
        await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="plinko",
            bet=bet,
        )
        result = drop_plinko_ball(bet)
        updated_user = await db.users.find_one_and_update(
            {"user_id": int(payload.user_id)},
            {"$inc": {"coins_balance": int(result["payout"])}},
            return_document=ReturnDocument.AFTER,
        )

        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_game_round(
            db,
            payload.user_id,
            "plinko",
            bet=bet,
            payout=result["payout"],
            multiplier=result["multiplier"],
            outcome="win" if result["multiplier"] >= 1.0 else "low_return",
            meta={"slot_index": result["slot_index"], "landed_center": result["landed_center"]},
        )
        await log_transaction(db, payload.user_id, "game_bet", -bet, {"game": "plinko"})
        if result["payout"] > 0:
            await log_transaction(db, payload.user_id, "game_win", result["payout"], {"game": "plinko"})

        return {
            "ok": True,
            "result": result,
            "verification_event": verification,
            "user": serialize_user_doc(updated_user),
        }

    raise HTTPException(status_code=400, detail="Unsupported game module.")


async def _handle_mines(
    db: DatabaseManager,
    cfg: Settings,
    user: dict,
    payload: PlayGameRequest,
) -> dict:
    action = (payload.action or ("quick" if payload.picks else "start")).lower()

    if action == "start":
        active = user.get("active_mines_game")
        if active and active.get("status") in ("active", "pending_rescue"):
            raise HTTPException(
                status_code=409,
                detail="You already have an active Mines round. Resume it, cash out, or give up first.",
            )
        bet = _validate_bet(payload.bet, cfg)
        mines_count = int(payload.mines_count or 3)
        if not (1 <= mines_count <= 5):
            raise HTTPException(status_code=400, detail="mines_count must be between 1 and 5.")

        prior_played = int(user.get("mines_turns_played", 0))
        state = start_mines_round(bet=bet, mines_count=mines_count, turns_played=prior_played)

        updated_user = await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="mines",
            bet=bet,
            extra_inc={"mines_turns_played": 1},
            extra_set={"active_mines_game": state},
            extra_filter={
                "$or": [
                    {"active_mines_game": None},
                    {"active_mines_game.status": {"$nin": ["active", "pending_rescue"]}},
                ]
            },
        )
        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_transaction(db, payload.user_id, "game_bet", -bet, {"game": "mines", "mines_count": mines_count})
        public_user = serialize_user_doc(updated_user)
        return {
            "ok": True,
            "result": {
                "game_name": "mines",
                "action": "start",
                "honeymoon_active": state["honeymoon_active"],
                "message": (
                    "Round started! First 3 clicks are protected by your Honeymoon Shield."
                    if state["honeymoon_active"]
                    else f"Round started with {mines_count} hidden mines. Good luck!"
                ),
                "round": public_user["active_mines_game"],
            },
            "verification_event": verification,
            "user": public_user,
        }

    if action == "reveal":
        if payload.tile_index is None:
            raise HTTPException(status_code=400, detail="tile_index (0-24) is required for action='reveal'.")
        active = user.get("active_mines_game")
        if not active or active.get("status") != "active":
            raise HTTPException(status_code=400, detail="No active Mines board ready to reveal.")
        if payload.round_id and payload.round_id != active.get("round_id"):
            raise HTTPException(status_code=409, detail="Round ID mismatch. Refreshing active board.")

        try:
            new_state, event = reveal_mines_tile(dict(active), int(payload.tile_index))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        update_ops: dict = {}
        if new_state["status"] == "cashed_out":
            payout = int(event["payout"])
            update_ops = {
                "$set": {"active_mines_game": None},
                "$inc": {"coins_balance": payout},
            }
            await log_game_round(
                db, payload.user_id, "mines", new_state["bet"], payout,
                new_state["current_multiplier"], "board_cleared",
                {"safe_clicks": new_state["safe_clicks"], "mines_count": new_state["mines_count"]},
            )
            await log_transaction(db, payload.user_id, "game_win", payout, {"game": "mines"})
        elif new_state["status"] == "lost":
            update_ops = {"$set": {"active_mines_game": None}}
            await log_game_round(
                db, payload.user_id, "mines", new_state["bet"], 0, 0.0, "loss",
                {"safe_clicks": new_state["safe_clicks"], "mines_count": new_state["mines_count"]},
            )
        else:
            update_ops = {"$set": {"active_mines_game": new_state}}

        updated_user = await db.users.find_one_and_update(
            {"user_id": int(payload.user_id), "active_mines_game.round_id": active["round_id"]},
            update_ops,
            return_document=ReturnDocument.AFTER,
        )
        if not updated_user:
            raise HTTPException(status_code=409, detail="Mines board state changed. Please refresh.")
        return {
            "ok": True,
            "result": {"game_name": "mines", "action": "reveal", **event},
            "user": serialize_user_doc(updated_user),
        }

    if action == "cashout":
        active = user.get("active_mines_game")
        if not active or active.get("status") != "active":
            raise HTTPException(status_code=400, detail="No active Mines game available to cash out.")
        if active.get("safe_clicks", 0) < 1:
            raise HTTPException(status_code=400, detail="Reveal at least 1 safe tile before cashing out.")

        payout = int(round(active["bet"] * active["current_multiplier"]))
        updated_user = await db.users.find_one_and_update(
            {
                "user_id": int(payload.user_id),
                "active_mines_game.round_id": active["round_id"],
                "active_mines_game.status": "active",
            },
            {
                "$set": {"active_mines_game": None},
                "$inc": {"coins_balance": payout},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not updated_user:
            raise HTTPException(status_code=409, detail="Mines round already finalized.")

        await log_game_round(
            db, payload.user_id, "mines", active["bet"], payout,
            active["current_multiplier"], "cashed_out",
            {"safe_clicks": active["safe_clicks"], "mines_count": active["mines_count"]},
        )
        await log_transaction(db, payload.user_id, "game_win", payout, {"game": "mines"})

        return {
            "ok": True,
            "result": {
                "game_name": "mines",
                "action": "cashout",
                "status": "cashed_out",
                "multiplier": active["current_multiplier"],
                "payout": payout,
                "mine_positions": active["mine_positions"],
                "message": f"Cashed out at {active['current_multiplier']:.2f}x — Won +{payout} VC!",
            },
            "user": serialize_user_doc(updated_user),
        }

    if action == "give_up":
        active = user.get("active_mines_game")
        if not active or active.get("status") not in ("active", "pending_rescue"):
            raise HTTPException(status_code=400, detail="No active Mines game to forfeit.")
        updated_user = await db.users.find_one_and_update(
            {"user_id": int(payload.user_id), "active_mines_game.round_id": active["round_id"]},
            {"$set": {"active_mines_game": None}},
            return_document=ReturnDocument.AFTER,
        )
        if not updated_user:
            raise HTTPException(status_code=409, detail="Mines round already closed.")
        await log_game_round(
            db, payload.user_id, "mines", active["bet"], 0, 0.0, "loss",
            {"forfeit": True, "mines_count": active["mines_count"]},
        )
        return {
            "ok": True,
            "result": {
                "game_name": "mines",
                "action": "give_up",
                "status": "lost",
                "payout": 0,
                "mine_positions": active["mine_positions"],
                "near_miss_jackpot_tile": active.get("near_miss_jackpot_tile"),
                "message": "Round ended. Bomb locations and Near-Miss Jackpot revealed!",
            },
            "user": serialize_user_doc(updated_user),
        }

    if action == "quick":
        bet = _validate_bet(payload.bet, cfg)
        picks = payload.picks or [0, 6, 12]
        mines_count = int(payload.mines_count or 3)
        prior_played = int(user.get("mines_turns_played", 0))
        await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="mines",
            bet=bet,
            extra_inc={"mines_turns_played": 1},
        )
        state = start_mines_round(bet=bet, mines_count=mines_count, turns_played=prior_played)
        events = []
        hit_bomb = False
        for tile in dict.fromkeys(picks):
            state, ev = reveal_mines_tile(state, int(tile))
            events.append(ev)
            if ev["status"] in ("pending_rescue", "lost", "cashed_out"):
                hit_bomb = ev["status"] in ("pending_rescue", "lost")
                break
        payout = 0 if hit_bomb else int(round(bet * state["current_multiplier"]))
        if payout > 0:
            updated_user = await db.users.find_one_and_update(
                {"user_id": int(payload.user_id)},
                {"$inc": {"coins_balance": payout}},
                return_document=ReturnDocument.AFTER,
            )
        else:
            updated_user = await db.users.find_one({"user_id": int(payload.user_id)})
        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified") and updated_user is not None:
            updated_user["is_verified_user"] = True
        await log_game_round(
            db, payload.user_id, "mines", bet, payout,
            0.0 if hit_bomb else state["current_multiplier"],
            "loss" if hit_bomb else "cashed_out",
            {"quick_picks": list(picks), "mines_count": mines_count},
        )
        return {
            "ok": True,
            "result": {
                "game_name": "mines",
                "action": "quick",
                "won": not hit_bomb,
                "payout": payout,
                "multiplier": 0.0 if hit_bomb else state["current_multiplier"],
                "mine_positions": state["mine_positions"],
                "near_miss_jackpot_tile": state.get("near_miss_jackpot_tile"),
                "events": events,
            },
            "verification_event": verification,
            "user": serialize_user_doc(updated_user),
        }

    raise HTTPException(
        status_code=400,
        detail="Invalid Mines action. Use: start, reveal, cashout, give_up, or quick.",
    )


async def _handle_crash(
    db: DatabaseManager,
    cfg: Settings,
    user: dict,
    payload: PlayGameRequest,
) -> dict:
    action = (payload.action or ("play" if payload.auto_cashout is not None else "start")).lower()

    if action == "play":
        bet = _validate_bet(payload.bet, cfg)
        auto_cashout = float(payload.auto_cashout or 1.50)
        await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="crash",
            bet=bet,
        )
        result = play_crash_instant(bet=bet, auto_cashout=auto_cashout)
        if result["payout"] > 0:
            updated_user = await db.users.find_one_and_update(
                {"user_id": int(payload.user_id)},
                {"$inc": {"coins_balance": int(result["payout"])}},
                return_document=ReturnDocument.AFTER,
            )
        else:
            updated_user = await db.users.find_one({"user_id": int(payload.user_id)})

        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_game_round(
            db, payload.user_id, "crash", bet, result["payout"], result["multiplier"],
            "win" if result["won"] else "crash",
            {"crash_point": result["crash_point"], "target": auto_cashout, "tier": result["tier"]},
        )
        await log_transaction(db, payload.user_id, "game_bet", -bet, {"game": "crash"})
        if result["payout"] > 0:
            await log_transaction(db, payload.user_id, "game_win", result["payout"], {"game": "crash"})
        return {
            "ok": True,
            "result": result,
            "verification_event": verification,
            "user": serialize_user_doc(updated_user),
        }

    if action == "start":
        active = user.get("active_crash_game")
        if active and active.get("status") == "active":
            # Auto-settle stale crashed round so user is never permanently stuck
            tick = evaluate_crash_tick(active)
            if not tick["crashed"]:
                raise HTTPException(
                    status_code=409,
                    detail="A Rocket Flight is already in progress. Cash out or wait for crash.",
                )
            await db.users.update_one(
                {"user_id": int(payload.user_id)},
                {"$set": {"active_crash_game": None}},
            )
            await log_game_round(
                db, payload.user_id, "crash", active["bet"], 0, 0.0, "crash",
                {"crash_point": tick["crash_point"], "tier": tick.get("tier"), "auto_settled": True},
            )

        bet = _validate_bet(payload.bet, cfg)
        state = start_crash_round(bet)
        updated_user = await _atomic_deduct_turn_and_bet(
            db,
            user_id=payload.user_id,
            canonical_game="crash",
            bet=bet,
            extra_set={"active_crash_game": state},
        )
        verification = await trigger_verification_lock(db, cfg, payload.user_id)
        if verification and verification.get("verified"):
            updated_user["is_verified_user"] = True

        await log_transaction(db, payload.user_id, "game_bet", -bet, {"game": "crash"})
        public_user = serialize_user_doc(updated_user)
        return {
            "ok": True,
            "result": {
                "game_name": "crash",
                "action": "start",
                "round": public_user["active_crash_game"],
                "message": "Rocket launched! Tap Cash Out before it crashes.",
            },
            "verification_event": verification,
            "user": public_user,
        }

    if action == "tick":
        active = user.get("active_crash_game")
        if not active or active.get("status") != "active":
            raise HTTPException(status_code=400, detail="No active Crash flight.")
        tick = evaluate_crash_tick(active)
        if tick["crashed"]:
            await db.users.find_one_and_update(
                {"user_id": int(payload.user_id), "active_crash_game.round_id": active["round_id"]},
                {"$set": {"active_crash_game": None}},
            )
            await log_game_round(
                db, payload.user_id, "crash", active["bet"], 0, 0.0, "crash",
                {"crash_point": tick["crash_point"], "tier": tick.get("tier")},
            )
            fresh = await db.users.find_one({"user_id": int(payload.user_id)})
            return {
                "ok": True,
                "result": {"game_name": "crash", "action": "tick", **tick, "won": False, "payout": 0},
                "user": serialize_user_doc(fresh),
            }
        return {
            "ok": True,
            "result": {"game_name": "crash", "action": "tick", **tick},
            "user": serialize_user_doc(user),
        }

    if action == "cashout":
        active = user.get("active_crash_game")
        if not active or active.get("status") != "active":
            raise HTTPException(status_code=400, detail="No active Crash flight to cash out.")

        now = datetime.now(timezone.utc)
        started = datetime.fromisoformat(active["started_at"])
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed = max(0.0, (now - started).total_seconds())
        growth = float(active.get("growth_rate", 0.18))
        crash_point = float(active["crash_point"])
        server_mult = multiplier_at_elapsed(elapsed, growth)

        # Allow tiny network jitter if user clicked just before crash_point
        chosen_mult = server_mult
        if payload.client_multiplier is not None:
            requested_mult = round(float(payload.client_multiplier), 2)
            req_time = time_for_multiplier(requested_mult, growth)
            if requested_mult <= crash_point and (elapsed - req_time) <= MAX_CASH_OUT_GRACE_SECONDS and requested_mult >= 1.0:
                chosen_mult = min(requested_mult, server_mult)

        if chosen_mult >= crash_point:
            tip = compute_near_miss_tip(crash_point)
            updated_user = await db.users.find_one_and_update(
                {"user_id": int(payload.user_id), "active_crash_game.round_id": active["round_id"]},
                {"$set": {"active_crash_game": None}},
                return_document=ReturnDocument.AFTER,
            )
            await log_game_round(
                db, payload.user_id, "crash", active["bet"], 0, 0.0, "crash",
                {"crash_point": crash_point, "tier": active.get("tier")},
            )
            return {
                "ok": True,
                "result": {
                    "game_name": "crash",
                    "action": "cashout",
                    "crashed": True,
                    "won": False,
                    "crash_point": crash_point,
                    "near_miss_tip": tip,
                    "payout": 0,
                    "message": f"Too late! Rocket crashed at {crash_point:.2f}x (Cashout tip: {tip:.2f}x).",
                },
                "user": serialize_user_doc(updated_user or user),
            }

        payout = int(round(active["bet"] * chosen_mult))
        updated_user = await db.users.find_one_and_update(
            {"user_id": int(payload.user_id), "active_crash_game.round_id": active["round_id"]},
            {
                "$set": {"active_crash_game": None},
                "$inc": {"coins_balance": payout},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not updated_user:
            raise HTTPException(status_code=409, detail="Crash round already settled.")
        await log_game_round(
            db, payload.user_id, "crash", active["bet"], payout, chosen_mult, "win",
            {"crash_point": crash_point, "tier": active.get("tier")},
        )
        await log_transaction(db, payload.user_id, "game_win", payout, {"game": "crash"})

        return {
            "ok": True,
            "result": {
                "game_name": "crash",
                "action": "cashout",
                "crashed": False,
                "won": True,
                "multiplier": chosen_mult,
                "crash_point": crash_point,
                "payout": payout,
                "net_delta": payout - active["bet"],
                "message": f"Cashed out at {chosen_mult:.2f}x! Rocket flew until {crash_point:.2f}x. Won +{payout} VC!",
            },
            "user": serialize_user_doc(updated_user),
        }

    raise HTTPException(
        status_code=400,
        detail="Invalid Crash action. Use: start, tick, cashout, or play.",
    )
