"""Daily Luck Vault — Telegram Bot (aiogram 3.x).

Features:
- Handles /start with referral parameter extraction (e.g., /start ref_12345).
- Registers the player with the FastAPI backend (best-effort, non-blocking).
- Sends a welcome message with an Inline Keyboard button "Play Daily Luck Vault"
  that launches the Telegram Mini App WebApp (preserving referral query params).
- Extra commands & callbacks: /stats, /invite, "My Stats", "Invite Friends".
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from dotenv import load_dotenv

# Ensure project root `.env` is loaded when executed directly (`python bot/bot.py`)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "DailyLuckVaultBot").strip().lstrip("@")
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://your-domain.example.com").strip()
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").strip().rstrip("/")
REFERRAL_BONUS_VC = int(os.getenv("REFERRAL_BONUS_VC", "500"))
WELCOME_BONUS_VC = int(os.getenv("WELCOME_BONUS_VC", "500"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("daily_luck_vault.bot")

router = Router(name="main")


def parse_ref_param(raw_args: Optional[str], current_user_id: int) -> Optional[int]:
    """Extract numeric referrer ID from `/start ref_12345` or `/start 12345`."""
    if not raw_args:
        return None
    token = raw_args.strip().split()[0]
    lowered = token.lower()
    for prefix in ("ref_", "ref-", "ref:", "r_"):
        if lowered.startswith(prefix):
            token = token[len(prefix) :]
            break
    if not token.isdigit():
        return None
    ref_id = int(token)
    if ref_id <= 0 or ref_id == current_user_id:
        return None
    return ref_id


def build_webapp_url(ref_id: Optional[int] = None) -> str:
    """Append `?ref=ref_<id>` to WEBAPP_URL cleanly when a referrer is present."""
    if not ref_id:
        return WEBAPP_URL
    parsed = urlparse(WEBAPP_URL)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["ref"] = f"ref_{ref_id}"
    return urlunparse(parsed._replace(query=urlencode(query)))


def build_referral_link(user_id: int) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"


def build_welcome_keyboard(user_id: int, ref_id: Optional[int] = None) -> InlineKeyboardMarkup:
    webapp_link = build_webapp_url(ref_id)
    share_text = (
        "Join me on Daily Luck Vault — 100% Free-to-Play arcade games inside Telegram! "
        f"Claim +{WELCOME_BONUS_VC} VC welcome bonus:"
    )
    share_url = f"https://t.me/share/url?{urlencode({'url': build_referral_link(user_id), 'text': share_text})}"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎮 Play Daily Luck Vault",
                    web_app=WebAppInfo(url=webapp_link),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"🔗 Invite Friends (+{REFERRAL_BONUS_VC} VC)",
                    url=share_url,
                ),
                InlineKeyboardButton(
                    text="📊 My Stats",
                    callback_data="dlv:stats",
                ),
            ],
        ]
    )


async def register_user_with_backend(
    user_id: int,
    username: Optional[str],
    ref_id: Optional[int],
) -> Optional[dict]:
    """Best-effort user pre-registration against the FastAPI server."""
    payload = {
        "user_id": user_id,
        "username": username or f"player_{user_id}",
        "referred_by": f"ref_{ref_id}" if ref_id else None,
    }
    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(f"{BACKEND_URL}/api/register", json=payload) as resp:
                if resp.status == 200:
                    return await resp.json()
                logger.warning("Backend /api/register returned %s", resp.status)
    except Exception as exc:
        logger.warning("Could not pre-register user %s with backend: %s", user_id, exc)
    return None


async def fetch_user_stats(user_id: int) -> Optional[dict]:
    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{BACKEND_URL}/api/user/{user_id}") as resp:
                if resp.status == 200:
                    body = await resp.json()
                    return body.get("user")
    except Exception as exc:
        logger.warning("Could not fetch stats for %s: %s", user_id, exc)
    return None


def format_stats_text(user: dict) -> str:
    limits = user.get("game_limits") or {}
    return (
        "<b>📊 Your Daily Luck Vault Stats</b>\n\n"
        f"💰 Balance: <b>{user.get('coins_balance', 0):,} VC</b>\n"
        f"🔥 Active Streak: <b>{user.get('streak_days', 0)} days</b>\n"
        f"📺 Ads Watched: <b>{user.get('total_ads_watched', 0)}</b>\n"
        f"👥 Verified Referrals: <b>{user.get('verified_referrals_count', 0)}</b>\n\n"
        "<b>🎯 Remaining Daily Turns</b>\n"
        f"• Big / Small: <b>{limits.get('big_small_turns', 0)}</b>\n"
        f"• Mines 5x5: <b>{limits.get('mines_turns', 0)}</b>\n"
        f"• Crash Rocket: <b>{limits.get('crash_turns', 0)}</b>\n"
        f"• Plinko: <b>{limits.get('plinko_turns', 0)}</b>\n"
        f"• Lucky Spin Wheel: <b>{limits.get('spin_wheel_turns', 0)}</b>\n\n"
        "<i>100% Free-to-Play simulated arcade — no real-money deposits.</i>"
    )


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject) -> None:
    if not message.from_user:
        return
    tg_user = message.from_user
    ref_id = parse_ref_param(command.args, tg_user.id)
    display_name = tg_user.username or tg_user.first_name or f"player_{tg_user.id}"

    reg_result = await register_user_with_backend(tg_user.id, display_name, ref_id)
    created_note = ""
    if reg_result and reg_result.get("created"):
        created_note = f"\n🎁 <b>+{WELCOME_BONUS_VC:,} VC</b> welcome bonus added to your vault!"
    if ref_id:
        created_note += (
            f"\n🤝 Invited by <code>ref_{ref_id}</code>! "
            "Play 1 game turn to unlock your friend's verification bonus."
        )

    greeting = (
        f"<b>Welcome to Daily Luck Vault, {tg_user.first_name or 'Player'}!</b> 🎰\n\n"
        "Play 5 fast, Free-to-Play arcade games inside Telegram:\n"
        "• 🎲 <b>Big / Small</b> — 2x payout dice prediction\n"
        "• 💣 <b>Mines 5x5</b> — rising multipliers + Ad Rescue\n"
        "• 🚀 <b>Crash Rocket</b> — cash out before blast-off ends\n"
        "• 🎡 <b>Lucky Spin Wheel</b> — 3 free spins daily\n"
        "• 🟣 <b>Plinko</b> — drop the ball down the peg pyramid\n"
        f"{created_note}\n\n"
        "<i>Tap the button below to launch the Mini App!</i>\n"
        "<i>Disclaimer: Virtual Vault Coins only. No deposits or real-money wagering.</i>"
    )
    await message.answer(
        greeting,
        reply_markup=build_welcome_keyboard(tg_user.id, ref_id),
    )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not message.from_user:
        return
    user = await fetch_user_stats(message.from_user.id)
    if not user:
        await message.answer(
            "Stats are not available yet — tap <b>Play Daily Luck Vault</b> to initialize your account!",
            reply_markup=build_welcome_keyboard(message.from_user.id),
        )
        return
    await message.answer(
        format_stats_text(user),
        reply_markup=build_welcome_keyboard(message.from_user.id),
    )


@router.message(Command("invite"))
async def cmd_invite(message: Message) -> None:
    if not message.from_user:
        return
    link = build_referral_link(message.from_user.id)
    await message.answer(
        "<b>🔗 Invite Friends & Earn Vault Coins</b>\n\n"
        f"Share your unique link:\n<code>{link}</code>\n\n"
        f"• Your friend gets <b>+{WELCOME_BONUS_VC:,} VC</b> on sign-up.\n"
        f"• You earn <b>+{REFERRAL_BONUS_VC:,} VC</b> + 1 Verified Referral "
        "after they play at least <b>1 game turn</b> (Verification Lock).",
        reply_markup=build_welcome_keyboard(message.from_user.id),
    )


@router.callback_query(F.data == "dlv:stats")
async def cb_stats(callback: CallbackQuery) -> None:
    if not callback.from_user:
        await callback.answer()
        return
    user = await fetch_user_stats(callback.from_user.id)
    if not user:
        await callback.answer("Open the Mini App first to create your vault!", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            format_stats_text(user),
            reply_markup=build_welcome_keyboard(callback.from_user.id),
        )


async def on_startup(bot: Bot) -> None:
    me = await bot.get_me()
    logger.info("Bot started as @%s (id=%s)", me.username, me.id)
    if WEBAPP_URL.startswith("https://"):
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="Play Vault",
                    web_app=WebAppInfo(url=WEBAPP_URL),
                )
            )
        except Exception as exc:
            logger.warning("Could not set WebApp chat menu button: %s", exc)


async def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN.startswith("YOUR_"):
        logger.error(
            "BOT_TOKEN is missing! Copy .env.example to .env and set your @BotFather token."
        )
        sys.exit(1)

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)
    dp.startup.register(on_startup)

    logger.info("Starting Daily Luck Vault bot polling...")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")
