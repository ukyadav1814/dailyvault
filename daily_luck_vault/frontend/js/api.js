/* ============================================================================
   Telegram WebApp SDK Bridge & Backend API Client
   Supports separate API hosting via window.DLV_API_BASE_URL override.
   ============================================================================ */

(function () {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;

  // Read optional query parameters (?api=..., ?user_id=..., ?ref=...)
  const params = new URLSearchParams(window.location.search);
  const API_BASE = (window.DLV_API_BASE_URL || params.get("api") || "").replace(/\/+$/, "");

  function getTelegramContext() {
    if (tg) {
      try {
        tg.ready();
        tg.expand();
        if (typeof tg.setHeaderColor === "function") tg.setHeaderColor("#090d18");
        if (typeof tg.setBackgroundColor === "function") tg.setBackgroundColor("#070a12");
      } catch (_err) {
        // Older clients may ignore theme calls
      }
    }

    const unsafeUser = tg && tg.initDataUnsafe && tg.initDataUnsafe.user ? tg.initDataUnsafe.user : null;
    const startParam =
      (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) ||
      params.get("ref") ||
      params.get("tgWebAppStartParam") ||
      null;

    if (unsafeUser && unsafeUser.id) {
      return {
        isTelegram: true,
        userId: Number(unsafeUser.id),
        username: unsafeUser.username || unsafeUser.first_name || `player_${unsafeUser.id}`,
        initData: tg.initData || "",
        referredBy: startParam,
      };
    }

    // Outside Telegram: persistent local browser Demo ID for easy testing
    let demoId = Number(params.get("user_id") || localStorage.getItem("dlv_demo_user_id") || 0);
    if (!demoId || Number.isNaN(demoId)) {
      demoId = 999000111;
      localStorage.setItem("dlv_demo_user_id", String(demoId));
    }
    return {
      isTelegram: false,
      userId: demoId,
      username: params.get("username") || `demo_${demoId}`,
      initData: "",
      referredBy: startParam,
    };
  }

  async function request(path, options = {}) {
    const ctx = window.DLV_CTX || getTelegramContext();
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    if (ctx.initData) {
      headers["X-Telegram-Init-Data"] = ctx.initData;
    }

    const res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });

    let body = {};
    try {
      body = await res.json();
    } catch (_e) {
      body = {};
    }

    if (!res.ok) {
      const msg = body.detail || body.message || `Request failed (${res.status})`;
      const err = new Error(msg);
      err.status = res.status;
      err.body = body;
      throw err;
    }
    return body;
  }

  window.DLV_TG = tg;
  window.DLV_CTX = getTelegramContext();
  window.DLV_API = {
    getPublicConfig: () => request("/api/config/public"),
    register: (userId, username, referredBy) =>
      request("/api/register", {
        method: "POST",
        body: JSON.stringify({ user_id: userId, username, referred_by: referredBy || null }),
      }),
    getUser: (userId) => request(`/api/user/${userId}`),
    claimStreak: (userId) =>
      request("/api/claim_streak", {
        method: "POST",
        body: JSON.stringify({ user_id: userId }),
      }),
    playGame: (gameName, payload) =>
      request(`/api/play/${gameName}`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    watchAd: (userId, rewardType, targetGame = null, adTxId = null) =>
      request("/api/watch_ad", {
        method: "POST",
        body: JSON.stringify({
          user_id: userId,
          reward_type: rewardType,
          target_game: targetGame,
          ad_tx_id: adTxId,
        }),
      }),
    getReferrals: (userId) => request(`/api/referrals/${userId}`),
    getWithdrawEligibility: (userId) => request(`/api/withdraw/eligibility/${userId}`),
    withdraw: (userId, tonWallet, vcAmount = null) =>
      request("/api/withdraw", {
        method: "POST",
        body: JSON.stringify({
          user_id: userId,
          ton_wallet: tonWallet,
          vc_amount: vcAmount,
        }),
      }),
    getRewardPool: () => request("/api/reward_pool"),
  };
})();
