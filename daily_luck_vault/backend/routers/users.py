"""User, referral, and daily check-in streak routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from backend.config import Settings, get_settings
from backend.database import DatabaseManager, get_db_manager, serialize_user_doc
from backend.schemas import ClaimStreakRequest, RegisterRequest, RegisterResponse
from backend.security import assert_actor_matches, get_verified_tg_user_id
from backend.services.user_service import (
    claim_daily_streak,
    get_referral_summary,
    get_user_or_none,
    register_user,
)

router = APIRouter(prefix="/api", tags=["Users & Streaks"])


@router.post("/register", response_model=RegisterResponse)
async def api_register(
    payload: RegisterRequest,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(payload.user_id, verified_uid)
    return await register_user(
        db=db,
        cfg=cfg,
        user_id=payload.user_id,
        username=payload.username,
        referred_by_raw=payload.referred_by,
    )


@router.get("/user/{user_id}")
async def api_get_user(
    user_id: int,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(user_id, verified_uid)
    user = await get_user_or_none(db, cfg, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found. Call POST /api/register first.",
        )
    return {"ok": True, "user": serialize_user_doc(user)}


@router.post("/claim_streak")
async def api_claim_streak(
    payload: ClaimStreakRequest,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(payload.user_id, verified_uid)
    result = await claim_daily_streak(db, cfg, payload.user_id)
    if not result.get("found"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if result.get("already_claimed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=result["message"],
        )
    return {"ok": True, **result}


@router.get("/referrals/{user_id}")
async def api_referrals(
    user_id: int,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(user_id, verified_uid)
    summary = await get_referral_summary(db, cfg, user_id)
    if not summary:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return {"ok": True, "referrals": summary}
