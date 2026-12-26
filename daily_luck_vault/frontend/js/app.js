/* ============================================================================
   Daily Luck Vault — Main App Bootstrap, Adsgram Hook, Referrals & PoW Lock
   ============================================================================ */

(function () {
  const { sfx, haptic, toast, switchTab, switchGameTab, formatNumber } = window.DLV_UI;
  const api = window.DLV_API;
  const ctx = window.DLV_CTX;

  const state = {
    user: null,
    config: {
      bot_username: "DailyLuckVaultBot",
      adsgram_block_id: "",
      vc_to_usd_rate: 0.000003,
      ton_price_usd: 5.0,
      max_daily_ad_refills: 2,
      withdraw_min_ads_watched: 15,
      withdraw_min_streak_days: 5,
    },
    eligibility: null,
    pool: null,
  };
  window.DLV_STATE = state;

  function renderStreakDots(streakDays) {
    const container = document.getElementById("streakDots");
    if (!container) return;
    const clamped = Math.min(5, Math.max(0, Number(streakDays || 0)));
    container.innerHTML = [1, 2, 3, 4, 5]
      .map((day) => {
        const done = day <= clamped;
        const reward = 50 + (day - 1) * 25;
        return `<div class="streak-dot ${done ? "done" : ""}">
          <strong>Day ${day}</strong>
          <span>+${reward}</span>
        </div>`;
      })
      .join("");
  }

  function renderUser() {
    const u = state.user;
    if (!u) return;

    const rate = Number(state.config.vc_to_usd_rate || 0.000003);
    const tonPrice = Number(state.config.ton_price_usd || 5.0);
    const usd = u.coins_balance * rate;
    const ton = tonPrice > 0 ? usd / tonPrice : 0;

    document.getElementById("userBadge").textContent = `@${u.username}`;
    document.getElementById("headerStreak").textContent = String(u.streak_days || 0);
    document.getElementById("headerBalance").textContent = formatNumber(u.coins_balance);
    document.getElementById("heroBalance").innerHTML = `${formatNumber(u.coins_balance)} <span>VC</span>`;
    document.getElementById("heroUsd").textContent = `≈ $${usd.toFixed(4)} USD (${ton.toFixed(6)} TON)`;

    const vChip = document.getElementById("verifiedChip");
    if (u.is_verified_user) {
      vChip.textContent = "Verified ✓";
      vChip.classList.add("ok");
    } else {
      vChip.textContent = "Play 1 turn to verify";
      vChip.classList.remove("ok");
    }

    document.getElementById("homeStreak").textContent = String(u.streak_days || 0);
    document.getElementById("homeAds").textContent = String(u.total_ads_watched || 0);
    document.getElementById("homeRefs").textContent = String(u.verified_referrals_count || 0);

    document.getElementById("streakDayTag").textContent =
      `Day ${u.streak_days || 0}/${state.config.withdraw_min_streak_days || 5}`;
    renderStreakDots(u.streak_days || 0);

    // Check if streak already claimed today (UTC)
    const todayUtc = new Date().toISOString().slice(0, 10);
    const claimedToday = u.last_checkin_date && String(u.last_checkin_date).startsWith(todayUtc);
    const claimBtn = document.getElementById("claimStreakBtn");
    claimBtn.disabled = Boolean(claimedToday);
    claimBtn.textContent = claimedToday ? "Claimed Today ✓ (Resets 00:00 UTC)" : "Claim Daily Bonus";

    // Home game turn badges
    const limits = u.game_limits || {};
    ["big_small", "mines", "crash", "spin_wheel", "plinko"].forEach((g) => {
      const el = document.getElementById(`home-turns-${g}`);
      if (!el) return;
      const n = Number(limits[`${g}_turns`] || 0);
      el.textContent = String(n);
      el.classList.toggle("empty", n <= 0);
    });

    // Ads progress
    const reqAds = Number(state.config.withdraw_min_ads_watched || 15);
    const adsDone = Number(u.total_ads_watched || 0);
    document.getElementById("adProgressLabel").textContent = `${adsDone} / ${reqAds}`;
    document.getElementById("adProgressBar").style.width = `${Math.min(100, (adsDone / reqAds) * 100)}%`;

    const maxRefills = Number(state.config.max_daily_ad_refills || 2);
    const usedRefills = Number(limits.ad_extra_chances_used || 0);
    document.getElementById("adRefillCapTag").textContent = `${usedRefills} / ${maxRefills} today`;

    if (u.ton_wallet) {
      const wInput = document.getElementById("tonWalletInput");
      if (wInput && !wInput.value) wInput.value = u.ton_wallet;
    }

    if (window.DLV_GAMES) window.DLV_GAMES.syncUI(u);
  }

  function renderPool(pool) {
    if (!pool) return;
    state.pool = pool;
    document.getElementById("poolBalanceUsd").textContent = `$${Number(pool.balance_usd || 0).toFixed(4)}`;
    document.getElementById("poolImpressions").textContent = formatNumber(pool.total_ad_impressions || 0);
  }

  function renderReferrals(refs) {
    if (!refs) return;
    document.getElementById("refLinkInput").value = refs.referral_link;
    document.getElementById("refCountTag").textContent = `${refs.verified_referrals_count} verified`;
    document.getElementById("refTotalInvited").textContent = String(refs.total_referrals_count);
    document.getElementById("refVerifiedCount").textContent = String(refs.verified_referrals_count);
    document.getElementById("refPendingCount").textContent = String(refs.pending_referrals_count);
  }

  function renderEligibility(elig) {
    if (!elig) return;
    state.eligibility = elig;
    const tag = document.getElementById("withdrawStatusTag");
    tag.textContent = elig.eligible ? "ELIGIBLE ✓" : "LOCKED";
    tag.className = `tag ${elig.eligible ? "tag-emerald" : "tag-danger"}`;

    const list = document.getElementById("powChecklist");
    const checks = elig.checks || {};
    const rows = [
      { key: "time_lock", text: (c) => `${c.current} / ${c.required} days` },
      { key: "verified_lock", text: (c) => `${c.current} / ${c.required} friends` },
      { key: "monetized_lock", text: (c) => `${c.current} / ${c.required} ads` },
      { key: "balance_lock", text: (c) => `${formatNumber(c.current)} / ${formatNumber(c.required)} VC` },
      { key: "weekly_window", text: (c) => (c.passed ? "OPEN" : "CLOSED") },
      { key: "pool_funded", text: (c) => `$${Number(c.current_usd).toFixed(4)} / $${Number(c.required_usd).toFixed(4)}` },
    ];
    list.innerHTML = rows
      .filter((r) => checks[r.key])
      .map((r) => {
        const c = checks[r.key];
        return `<li class="pow-item ${c.passed ? "pass" : ""}">
          <span class="pow-item-left">${c.passed ? "✅" : "🔒"} ${c.label}</span>
          <span class="pow-item-val">${r.text(c)}</span>
        </li>`;
      })
      .join("");

    document.getElementById("withdrawUsdEst").textContent = `$${Number(elig.estimate.usd_value).toFixed(4)} USD`;
    document.getElementById("withdrawTonEst").textContent = `${Number(elig.estimate.ton_estimate).toFixed(6)} TON`;
    document.getElementById("withdrawBtn").disabled = !elig.eligible;
    document.getElementById("withdrawLockReason").textContent = elig.eligible
      ? "All Proof-of-Work checks passed! Ready to submit withdrawal."
      : elig.lock_reason || "";
  }

  // Rewarded ad runner: Uses real Adsgram SDK if configured & loaded, otherwise shows safe countdown modal
  function showSimulatedAdModal(label) {
    return new Promise((resolve) => {
      const modal = document.getElementById("adModal");
      const title = document.getElementById("adModalTitle");
      const countEl = document.getElementById("adCountdownNum");
      const barEl = document.getElementById("adModalProgress");
      const claimBtn = document.getElementById("adModalClaimBtn");
      const cancelBtn = document.getElementById("adModalCancelBtn");

      title.textContent = label || "Sponsor Video Ad";
      claimBtn.disabled = true;
      modal.classList.remove("hidden");

      const totalSec = 3;
      let remaining = totalSec;
      countEl.textContent = String(remaining);
      barEl.style.width = "0%";

      const timer = setInterval(() => {
        remaining -= 1;
        const pct = Math.min(100, ((totalSec - remaining) / totalSec) * 100);
        barEl.style.width = `${pct}%`;
        if (remaining <= 0) {
          clearInterval(timer);
          countEl.textContent = "✓";
          claimBtn.disabled = false;
        } else {
          countEl.textContent = String(remaining);
        }
      }, 1000);

      const cleanup = (accepted) => {
        clearInterval(timer);
        modal.classList.add("hidden");
        claimBtn.onclick = null;
        cancelBtn.onclick = null;
        resolve(accepted);
      };

      claimBtn.onclick = () => cleanup(true);
      cancelBtn.onclick = () => cleanup(false);
    });
  }

  async function watchAdFlow(rewardType, targetGame = null) {
    if (!state.user) return;
    const labels = {
      coins: "Watch Ad for +50 VC",
      extra_turn: `Watch Ad for +1 ${String(targetGame || "").replace("_", " ")} Turn`,
      mines_rescue: "Watch Ad to Defuse Bomb",
      spin_again: "Watch Ad for Bonus Spin",
    };

    try {
      let completed = false;
      const blockId = state.config.adsgram_block_id;
      if (blockId && window.Adsgram && typeof window.Adsgram.init === "function") {
        const controller = window.Adsgram.init({ blockId: String(blockId) });
        await controller.show();
        completed = true;
      } else {
        completed = await showSimulatedAdModal(labels[rewardType]);
      }

      if (!completed) {
        toast("Ad closed before completion — reward not claimed.", "info");
        return;
      }

      const txId = `ad_${ctx.userId}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      const res = await api.watchAd(ctx.userId, rewardType, targetGame, txId);
      setUser(res.user);
      sfx.coin();
      haptic("success");
      toast(res.message, "success", 3600);
      refreshMeta();
    } catch (err) {
      toast(err.message || "Ad reward could not be completed.", "error");
    }
  }

  async function refreshMeta() {
    if (!state.user) return;
    try {
      const [poolRes, refRes, eligRes] = await Promise.allSettled([
        api.getRewardPool(),
        api.getReferrals(ctx.userId),
        api.getWithdrawEligibility(ctx.userId),
      ]);
      if (poolRes.status === "fulfilled") renderPool(poolRes.value.reward_pool);
      if (refRes.status === "fulfilled") renderReferrals(refRes.value.referrals);
      if (eligRes.status === "fulfilled") renderEligibility(eligRes.value.eligibility);
    } catch (_e) {
      // Non-critical secondary refresh
    }
  }

  function setUser(userDoc) {
    state.user = userDoc;
    renderUser();
  }

  function bindEvents() {
    // Bottom nav & quick links
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sfx.click();
        switchTab(btn.dataset.nav);
        if (btn.dataset.nav === "ads" || btn.dataset.nav === "referrals") {
          refreshMeta();
        }
      });
    });

    document.querySelectorAll("[data-launch-game]").forEach((tile) => {
      tile.addEventListener("click", () => {
        sfx.click();
        switchTab("games");
        switchGameTab(tile.dataset.launchGame);
      });
    });

    document.querySelectorAll("[data-game-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sfx.click();
        switchGameTab(btn.dataset.gameTab);
      });
    });

    // Quick bet chips
    document.querySelectorAll("[data-set-bet]").forEach((chip) => {
      chip.addEventListener("click", () => {
        sfx.click();
        const input = document.getElementById(chip.dataset.setBet);
        if (input) input.value = chip.dataset.val;
      });
    });

    // Sound toggle
    const soundBtn = document.getElementById("soundToggleBtn");
    soundBtn.textContent = sfx.isEnabled() ? "🔊" : "🔇";
    soundBtn.addEventListener("click", () => {
      const enabled = sfx.toggle();
      soundBtn.textContent = enabled ? "🔊" : "🔇";
      toast(enabled ? "Sound effects enabled" : "Sound effects muted", "info", 1600);
    });

    // Daily streak claim
    document.getElementById("claimStreakBtn").addEventListener("click", async () => {
      try {
        const res = await api.claimStreak(ctx.userId);
        setUser(res.user);
        sfx.win();
        haptic("success");
        toast(res.message, "success", 3800);
        refreshMeta();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Watch & Earn buttons
    document.getElementById("watchAdCoinsBtn").addEventListener("click", () => {
      watchAdFlow("coins");
    });
    document.getElementById("watchAdTurnBtn").addEventListener("click", () => {
      const game = document.getElementById("adRefillGameSelect").value;
      watchAdFlow("extra_turn", game);
    });

    // Copy & Share referral link
    document.getElementById("copyRefBtn").addEventListener("click", async () => {
      const link = document.getElementById("refLinkInput").value;
      try {
        await navigator.clipboard.writeText(link);
        toast("Referral link copied!", "success");
      } catch (_e) {
        const input = document.getElementById("refLinkInput");
        input.select();
        document.execCommand("copy");
        toast("Referral link copied!", "success");
      }
    });

    document.getElementById("shareRefBtn").addEventListener("click", () => {
      const link = document.getElementById("refLinkInput").value;
      const text = encodeURIComponent(
        "Play Daily Luck Vault with me! 100% Free-to-Play arcade games inside Telegram (+500 VC welcome bonus):"
      );
      const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${text}`;
      if (window.DLV_TG && typeof window.DLV_TG.openTelegramLink === "function") {
        window.DLV_TG.openTelegramLink(shareUrl);
      } else {
        window.open(shareUrl, "_blank", "noopener");
      }
    });

    // Withdraw submission
    document.getElementById("withdrawBtn").addEventListener("click", async () => {
      const wallet = document.getElementById("tonWalletInput").value.trim();
      if (!wallet) {
        toast("Enter your TON wallet address first.", "error");
        return;
      }
      try {
        const res = await api.withdraw(ctx.userId, wallet);
        setUser(res.user);
        sfx.win();
        haptic("success");
        toast(res.message, "success", 5000);
        refreshMeta();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function bootstrap() {
    if (!ctx.isTelegram) {
      document.getElementById("demoBanner").classList.remove("hidden");
      document.getElementById("demoUserIdLabel").textContent = `ID: ${ctx.userId}`;
    }

    bindEvents();
    window.DLV_GAMES.init();

    try {
      const cfgRes = await api.getPublicConfig();
      state.config = Object.assign(state.config, cfgRes);
    } catch (_err) {
      // Fall back to defaults if config endpoint momentarily unreachable
    }

    try {
      const regRes = await api.register(ctx.userId, ctx.username, ctx.referredBy);
      setUser(regRes.user);
      if (regRes.created) {
        sfx.win();
        toast(regRes.message, "success", 4200);
      }
      await refreshMeta();
    } catch (err) {
      document.getElementById("userBadge").textContent = "Offline";
      toast(`Backend connection error: ${err.message}`, "error", 5000);
    }
  }

  window.DLV_APP = { setUser, refreshMeta, watchAdFlow };
  document.addEventListener("DOMContentLoaded", bootstrap);
})();
