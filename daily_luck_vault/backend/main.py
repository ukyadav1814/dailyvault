"""Daily Luck Vault — FastAPI Backend Entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import get_settings
from backend.database import db_manager
from backend.routers import games, rewards, users
from backend.security import SlidingWindowRateLimiter, enforce_rate_limit

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("daily_luck_vault")

rate_limiter = SlidingWindowRateLimiter(
    max_requests=settings.rate_limit_requests_per_minute,
    window_seconds=60,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db_manager.connect(settings)
    try:
        yield
    finally:
        await db_manager.disconnect()


app = FastAPI(
    title="Daily Luck Vault API",
    description=(
        "Zero-budget, Free-to-Play (F2P) simulated arcade backend for the "
        "Daily Luck Vault Telegram Mini App. Virtual Coins only — no real-money deposits."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _rate_limit_and_security_headers(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        try:
            await enforce_rate_limit(request, rate_limiter)
        except Exception as exc:
            status_code = getattr(exc, "status_code", 429)
            detail = getattr(exc, "detail", "Too many requests.")
            headers = getattr(exc, "headers", None)
            return JSONResponse(status_code=status_code, content={"detail": detail}, headers=headers)

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.exception_handler(Exception)
async def _unhandled_exception_handler(_request: Request, exc: Exception):
    logger.exception("Unhandled server error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please try again."},
    )


app.include_router(users.router)
app.include_router(games.router)
app.include_router(rewards.router)


@app.get("/api/health", tags=["System"])
async def health_check():
    return {
        "ok": True,
        "service": "Daily Luck Vault API",
        "version": "1.0.0",
        "dev_mode": settings.dev_mode,
        "database_connected": db_manager.db is not None,
    }


@app.get("/api/config/public", tags=["System"])
async def public_config():
    """Return non-secret configuration consumed by the Telegram Mini App UI."""
    return {
        "ok": True,
        "app_name": "Daily Luck Vault",
        "dev_mode": settings.dev_mode,
        "bot_username": settings.bot_username.lstrip("@"),
        "adsgram_block_id": settings.adsgram_block_id,
        "ad_reward_coins": settings.ad_reward_coins,
        "max_daily_ad_refills": settings.max_daily_ad_refills,
        "welcome_bonus_vc": settings.welcome_bonus_vc,
        "referral_bonus_vc": settings.referral_bonus_vc,
        "min_bet_vc": settings.min_bet_vc,
        "max_bet_vc": settings.max_bet_vc,
        "vc_to_usd_rate": settings.vc_to_usd_rate,
        "ton_price_usd": settings.ton_price_usd,
        "withdraw_min_vc": settings.withdraw_min_vc,
        "withdraw_min_streak_days": settings.withdraw_min_streak_days,
        "withdraw_min_verified_referrals": settings.withdraw_min_verified_referrals,
        "withdraw_min_ads_watched": settings.withdraw_min_ads_watched,
        "daily_limits": settings.daily_limits_map(),
        "disclaimer": (
            "100% Free-to-Play simulated arcade. No real-money deposits or gambling. "
            "Vault Coins are virtual points; optional micro-rewards are funded solely by ad revenue."
        ),
    }


# Serve Frontend Mini App directly from FastAPI when SERVE_FRONTEND=true
if settings.serve_frontend and FRONTEND_DIR.exists():
    css_dir = FRONTEND_DIR / "css"
    js_dir = FRONTEND_DIR / "js"
    if css_dir.exists():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")
    if js_dir.exists():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")

    @app.get("/", include_in_schema=False)
    async def serve_mini_app():
        return FileResponse(str(FRONTEND_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.dev_mode,
    )
