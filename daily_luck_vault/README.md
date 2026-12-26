# Daily Luck Vault — Telegram Mini App (TMA)

A complete, production-ready **Free-to-Play (F2P)** simulated arcade game for Telegram, featuring:
- **FastAPI + MongoDB Atlas (`motor`)** asynchronous backend with atomic balance/turn guards
- **5 server-authoritative game modules** (Big/Small, Mines 5×5, Crash Rocket, Lucky Spin Wheel, Plinko)
- **Psychological gamification & retention algorithms** (Honeymoon Stage, Streak-Breaker, Near-Miss, Ad Rescue)
- **Adsgram Monetization + Proof-of-Work Withdrawal Lock** (`streak >= 5`, `verified_refs >= 2`, `ads >= 15`, `VC >= 5,000`, weekly window, central reward pool balance)
- **`aiogram` 3.x Telegram Bot** with `/start ref_<id>` deep-link tracking & WebApp launcher
- **Responsive dark-mode HTML5/CSS3/Vanilla JS Mini App** with canvas animations, Web Audio SFX, Telegram WebApp SDK integration, and local browser demo mode

> **Legal & Compliance Disclaimer:** Daily Luck Vault is a 100% Free-to-Play simulated arcade. Users can never deposit or wager real money. Vault Coins (VC) are virtual points. Optional micro-rewards are funded strictly by ad revenue and protected by Proof-of-Work checks and a central reward pool cap.

---

## Project Structure

```text
daily_luck_vault/
├── .env.example               # Environment variables template
├── .gitignore
├── requirements.txt           # Backend, bot & testing dependencies
├── README.md
├── backend/
│   ├── main.py                # FastAPI app, CORS, rate limiter, static frontend hosting
│   ├── config.py              # Pydantic Settings (.env loader)
│   ├── database.py            # Motor MongoDB Atlas client, indexes & serializers
│   ├── schemas.py             # Pydantic v2 request/response models
│   ├── security.py            # Telegram initData HMAC-SHA256, rate limiter, Adsgram secret check
│   ├── services/
│   │   ├── user_service.py    # Register, daily reset, Verification Lock, daily streak
│   │   └── reward_service.py  # Watch ad rewards, Adsgram S2S callback, PoW withdrawal lock
│   ├── games/
│   │   ├── engine.py          # Canonical names & CSPRNG helpers
│   │   ├── big_small.py       # 1-14 die, 2x payout, Honeymoon win, 35% streak-breaker
│   │   ├── mines.py           # 5x5 grid, Honeymoon 3 safe clicks, Near-Miss, Ad Rescue
│   │   ├── crash.py           # Weighted bust curve (35% / 50% / 15%), Near-Miss tip
│   │   ├── spin_wheel.py      # 8 slices, 70% / 20% / 8% / 2% weighted table
│   │   └── plinko.py          # Center-gravity drift (85% dampening, 95% center landing)
│   └── routers/
│       ├── users.py           # /api/register, /api/user/{id}, /api/claim_streak, /api/referrals/{id}
│       ├── games.py           # /api/play/{game_name}, /api/games/history/{id}
│       └── rewards.py         # /api/watch_ad, /api/adsgram/reward, /api/reward_pool, /api/withdraw*
├── bot/
│   └── bot.py                 # aiogram 3.x Telegram Bot (/start ref_*, /stats, /invite)
├── frontend/
│   ├── index.html             # Mobile-first TMA interface (4 tabs)
│   ├── css/style.css          # Dark casino theme (obsidian / gold / emerald)
│   └── js/
│       ├── api.js             # Telegram WebApp SDK bridge & API client
│       ├── ui.js              # Toasts, tabs, haptics, Web Audio synth SFX
│       ├── games.js           # Interactive UI & Canvas animations for all 5 games
│       └── app.js             # Bootstrap, Adsgram SDK hook, Streaks, Referrals & PoW UI
├── scripts/
│   ├── create_indexes.py      # Standalone MongoDB index & pool initializer
│   ├── run_dev.ps1            # Windows PowerShell dev server launcher
│   └── run_dev.sh             # Linux/macOS dev server launcher
└── tests/
    └── test_backend.py        # Statistical & security test suite (stdlib unittest)
```

---

## Quick Start (Local Development)

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Environment Variables
```bash
cp .env.example .env
```
Edit `.env`:
- `MONGODB_URI`: Your MongoDB Atlas connection string (`mongodb+srv://...`) or local `mongodb://localhost:27017`
- `BOT_TOKEN`: Your token from `@BotFather`
- `BOT_USERNAME`: Your bot username (without `@`)
- `WEBAPP_URL`: Public HTTPS URL of your Mini App frontend (e.g., Render/Railway/Vercel/Cloudflare Tunnel)
- `ADSGRAM_BLOCK_ID` *(optional)*: Your Adsgram Rewarded Ad block ID (when empty in `DEV_MODE=true`, the UI plays a 3-second simulated ad modal so you can test the full reward loop!)

### 3. Initialize Database Indexes (Optional — also runs automatically on startup)
```bash
python scripts/create_indexes.py
```

### 4. Run the FastAPI Backend (+ Served Mini App UI)
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```
- Mini App UI (Local Browser Demo Mode): `http://localhost:8000/`
- Interactive Swagger API docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/api/health`

### 5. Run the Telegram Bot (in a second terminal)
```bash
python bot/bot.py
```

---

## API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/register` | Register/load user & link referral code (`ref_12345`) |
| `GET` | `/api/user/{user_id}` | Fetch stats, VC balance, daily limits (auto-resets at 00:00 UTC) |
| `POST` | `/api/claim_streak` | Daily check-in streak bonus (Day 1–5+ escalation) |
| `GET` | `/api/referrals/{user_id}` | Referral link & verified/pending invitee summary |
| `POST` | `/api/play/big_small` | `{ user_id, choice: "big"\|"small", bet }` |
| `POST` | `/api/play/mines` | Actions: `start`, `reveal`, `cashout`, `give_up`, or `quick` |
| `POST` | `/api/play/crash` | Actions: `start`, `tick`, `cashout`, or single-shot `play` |
| `POST` | `/api/play/spin_wheel` | Free daily spin (8 slices, weighted odds) |
| `POST` | `/api/play/plinko` | `{ user_id, bet }` (center-gravity drift path) |
| `GET` | `/api/games/history/{user_id}` | Recent completed rounds |
| `POST` | `/api/watch_ad` | `reward_type`: `coins` (+50 VC), `extra_turn`, `mines_rescue`, `spin_again` |
| `GET` | `/api/adsgram/reward` | Optional production Adsgram S2S reward callback |
| `GET` | `/api/reward_pool` | Central ad-funded reward pool transparency stats |
| `GET` | `/api/withdraw/eligibility/{user_id}` | Proof-of-Work Security Lock checklist |
| `POST` | `/api/withdraw` | Submit TON payout request (atomic VC & pool reservation) |

---

## Design Notes & Mathematical Clarifications

1. **Welcome Bonus (`500 VC` default):** Matches the backend specification (`WELCOME_BONUS_VC=500` in `.env`, configurable to `200` to match the onboarding story in the GDD).
2. **Mines Multiplier Formula:** The GDD draft wrote `((25 - Chosen_Mines) / (25 - Click_Count)) ^ 1.15`, which dips below `1.0x` on early clicks when `Chosen_Mines > Click_Count` (e.g., 5 mines & 1 click → `0.81x`). `backend/games/mines.py` uses the strictly increasing cumulative fair odds curve with a mild house factor: `1.0 + (prod((25-i)/(25-m-i)) - 1.0) * 0.92`, so every safe tile increases the multiplier fairly from click #1.
3. **Crash Distribution Overlap:** The ranges `1.01x–1.15x` (35%), `1.20x–1.99x` (50%), and `5.01x–15.00x` (15%) satisfy both the GDD and backend prompt thresholds simultaneously.
4. **Honeymoon Stage & Verification Lock:**
   - First Big/Small turn is a forced win; first Mines round protects clicks 1–3 from bombs.
   - New users start with `is_verified_user: false` and unlock `+500 VC` + `+1 verified_referrals_count` for their referrer strictly after playing their first game turn.
5. **Production Security Checklist:**
   - Set `DEV_MODE=false` and `VERIFY_TELEGRAM_INIT_DATA=true` in `.env`.
   - Set a strong random `ADSGRAM_S2S_SECRET` and wire Adsgram S2S rewards.
   - Restrict `CORS_ORIGINS` to your Mini App domain.
   - Keep `ENFORCE_WITHDRAW_WINDOW=true` (Sundays 18:00–20:00 UTC) so payouts stay self-funded.

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```
Tests run with Python's standard library (zero external services required) and verify every game's probability distribution, Mines honeymoon/near-miss/ad-rescue flow, Crash near-miss math, Telegram `initData` HMAC-SHA256 verification, referral code parsing, and bot URL/deep-link helpers.

---

## Deployment Tips (Zero-Budget Stack)

- **Database:** MongoDB Atlas Free Tier (`M0`, 512 MB).
- **Backend + Frontend:** Render Free Web Service, Railway Hobby, or Koyeb (`uvicorn backend.main:app --host 0.0.0.0 --port $PORT`).
- **Bot:** Run `python bot/bot.py` as a lightweight background worker (or switch to webhook mode on the same server).
- **Telegram Setup (`@BotFather`):**
  1. `/newbot` → grab `BOT_TOKEN`.
  2. `/newapp` → attach your HTTPS `WEBAPP_URL`.
  3. Enable Adsgram Mini App ad block & copy `blockId` into `ADSGRAM_BLOCK_ID`.
