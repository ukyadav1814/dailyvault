"""Ad monetization, Adsgram S2S callback, Reward Pool, and Withdrawal PoW routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.config import Settings, get_settings
from backend.database import DatabaseManager, get_db_manager
from backend.schemas import WatchAdRequest, WithdrawRequest
from backend.security import (
    assert_actor_matches,
    get_verified_tg_user_id,
    verify_adsgram_secret,
)
from backend.services.reward_service import (
    evaluate_withdraw_eligibility,
    get_reward_pool,
    process_ad_reward,
    submit_withdrawal,
)

router = APIRouter(prefix="/api", tags=["Ads & Withdrawals"])


@router.post("/watch_ad")
async def api_watch_ad(
    payload: WatchAdRequest,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(payload.user_id, verified_uid)
    code, body = await process_ad_reward(
        db=db,
        cfg=cfg,
        user_id=payload.user_id,
        reward_type=payload.reward_type,
        target_game=payload.target_game,
        ad_tx_id=payload.ad_tx_id,
        source="webapp",
    )
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("detail", "Ad reward error."))
    return body


@router.get("/adsgram/reward")
async def api_adsgram_s2s_callback(
    userid: int = Query(..., gt=0),
    secret: str = Query(...),
    reward_type: str = Query(default="coins"),
    target_game: Optional[str] = Query(default=None),
    tx_id: Optional[str] = Query(default=None),
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
):
    """Production Adsgram server-to-server (S2S) reward callback endpoint.

    Configure inside Adsgram dashboard as:
      https://your-domain/api/adsgram/reward?userid=[userId]&secret=<ADSGRAM_S2S_SECRET>
    """
    if not verify_adsgram_secret(secret, cfg):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid Adsgram secret.")
    code, body = await process_ad_reward(
        db=db,
        cfg=cfg,
        user_id=userid,
        reward_type=reward_type,
        target_game=target_game,
        ad_tx_id=tx_id,
        source="adsgram_s2s",
    )
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("detail", "Ad callback rejected."))
    return {"ok": True, "credited": True, "reward": body.get("reward")}


@router.get("/reward_pool")
async def api_reward_pool(
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
):
    pool = await get_reward_pool(db, cfg)
    return {"ok": True, "reward_pool": pool}


@router.get("/withdraw/eligibility/{user_id}")
async def api_withdraw_eligibility(
    user_id: int,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(user_id, verified_uid)
    result = await evaluate_withdraw_eligibility(db, cfg, user_id)
    if not result:
        raise HTTPException(status_code=404, detail="User not found.")
    return {"ok": True, "eligibility": result}


@router.post("/withdraw")
async def api_withdraw(
    payload: WithdrawRequest,
    db: DatabaseManager = Depends(get_db_manager),
    cfg: Settings = Depends(get_settings),
    verified_uid: Optional[int] = Depends(get_verified_tg_user_id),
):
    assert_actor_matches(payload.user_id, verified_uid)
    code, body = await submit_withdrawal(
        db=db,
        cfg=cfg,
        user_id=payload.user_id,
        ton_wallet=payload.ton_wallet,
        vc_amount=payload.vc_amount,
    )
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("detail", "Withdrawal rejected."))
    return body
