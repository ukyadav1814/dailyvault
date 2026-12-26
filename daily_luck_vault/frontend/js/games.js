/* ============================================================================
   Interactive Game Controllers for all 5 Daily Luck Vault Modules
   1. Big / Small   2. Mines 5x5   3. Crash Rocket   4. Spin Wheel   5. Plinko
   ============================================================================ */

(function () {
  const { sfx, haptic, toast, formatNumber } = window.DLV_UI;
  const api = window.DLV_API;

  const SLOTS_LAYOUT = [10, 5, 2, 0.5, 0.2, 0.5, 2, 5, 10];
  const WHEEL_SLICES = [
    { label: "+5 VC", color: "#1e293b", text: "#f8fafc" },
    { label: "+25 VC", color: "#4f46e5", text: "#eef2ff" },
    { label: "+5 VC", color: "#1e293b", text: "#f8fafc" },
    { label: "AD SPIN", color: "#0f766e", text: "#ccfbf1" },
    { label: "+5 VC", color: "#1e293b", text: "#f8fafc" },
    { label: "+25 VC", color: "#4f46e5", text: "#eef2ff" },
    { label: "+5 VC", color: "#1e293b", text: "#f8fafc" },
    { label: "1000 VC", color: "#b45309", text: "#fef08a" },
  ];

  // Shared game runtime state
  let bsChoice = "small";
  let bsBusy = false;

  let minesBusy = false;
  let lastMinesReveal = null; // Holds mine_positions & near_miss_jackpot_tile after round end

  let crashActiveRound = null;
  let crashRaf = null;
  let crashPollTimer = null;
  let crashDisplayMult = 1.0;
  let crashCrashedPoint = null;
  let crashCurvePoints = [];

  let spinBusy = false;
  let wheelAngle = 0;

  let plinkoBusy = false;
  let plinkoHistory = [];
  let plinkoFlashSlot = -1;

  function getUser() {
    return window.DLV_STATE ? window.DLV_STATE.user : null;
  }

  function applyUser(u) {
    if (window.DLV_APP && typeof window.DLV_APP.setUser === "function") {
      window.DLV_APP.setUser(u);
    }
  }

  function readBet(inputId) {
    const el = document.getElementById(inputId);
    const val = Math.round(Number(el ? el.value : 20));
    if (Number.isNaN(val) || val < 10 || val > 100) {
      toast("Bet must be between 10 and 100 VC.", "error");
      return null;
    }
    return val;
  }

  function handleVerificationBonus(ev) {
    if (ev && ev.referrer_rewarded) {
      toast("Account verified! Your referrer earned +500 VC bonus.", "success", 4200);
    }
  }

  // --------------------------------------------------------------------------
  // MODULE 1: BIG / SMALL
  // --------------------------------------------------------------------------
  function initBigSmall() {
    document.querySelectorAll("[data-bs-choice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sfx.click();
        bsChoice = btn.dataset.bsChoice;
        document.querySelectorAll("[data-bs-choice]").forEach((b) =>
          b.classList.toggle("active", b.dataset.bsChoice === bsChoice)
        );
      });
    });

    document.getElementById("bsPlayBtn").addEventListener("click", async () => {
      if (bsBusy) return;
      const bet = readBet("bsBet");
      const user = getUser();
      if (!bet || !user) return;

      bsBusy = true;
      const dieEl = document.getElementById("bsDie");
      const statusEl = document.getElementById("bsStatusText");
      const playBtn = document.getElementById("bsPlayBtn");
      playBtn.disabled = true;
      dieEl.classList.add("rolling");
      statusEl.textContent = "Rolling vault die...";
      sfx.click();

      const rollTicker = setInterval(() => {
        dieEl.textContent = String(1 + Math.floor(Math.random() * 14));
      }, 65);

      try {
        const res = await api.playGame("big_small", {
          user_id: user.user_id,
          choice: bsChoice,
          bet,
        });
        await new Promise((r) => setTimeout(r, 520));
        clearInterval(rollTicker);
        dieEl.classList.remove("rolling");

        const out = res.result;
        dieEl.textContent = String(out.rolled_value);
        statusEl.textContent = out.message;
        applyUser(res.user);
        handleVerificationBonus(res.verification_event);

        if (out.won) {
          sfx.win();
          haptic("success");
          toast(`Won +${out.payout} VC!`, "success");
        } else {
          sfx.boom();
          haptic("error");
          toast(`Rolled ${out.rolled_value} (${out.rolled_side.toUpperCase()}). Try again!`, "error");
        }
      } catch (err) {
        clearInterval(rollTicker);
        dieEl.classList.remove("rolling");
        dieEl.textContent = "?";
        statusEl.textContent = err.message;
        toast(err.message, "error");
      } finally {
        bsBusy = false;
        playBtn.disabled = false;
      }
    });

    document.getElementById("bsRefillBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("extra_turn", "big_small");
    });
  }

  // --------------------------------------------------------------------------
  // MODULE 2: MINES 5x5
  // --------------------------------------------------------------------------
  function renderMinesBoard(user) {
    const grid = document.getElementById("minesGrid");
    const setupEl = document.getElementById("minesSetupControls");
    const activeEl = document.getElementById("minesActiveControls");
    const rescueEl = document.getElementById("minesRescueControls");
    const bannerEl = document.getElementById("minesBanner");
    const multEl = document.getElementById("minesMult");
    const potEl = document.getElementById("minesPotential");
    const safeEl = document.getElementById("minesSafe");
    const cashoutBtn = document.getElementById("minesCashoutBtn");

    if (!grid) return;
    grid.innerHTML = "";
    const active = user ? user.active_mines_game : null;

    if (active) {
      lastMinesReveal = null;
      const mult = Number(active.current_multiplier || 1.0);
      const pot = Number(active.potential_payout || 0);
      multEl.textContent = `${mult.toFixed(2)}x`;
      potEl.textContent = `${formatNumber(pot)} VC`;
      safeEl.textContent = String(active.safe_clicks || 0);

      const isRescue = active.status === "pending_rescue";
      setupEl.classList.add("hidden");
      activeEl.classList.toggle("hidden", isRescue);
      rescueEl.classList.toggle("hidden", !isRescue);

      cashoutBtn.disabled = (active.safe_clicks || 0) < 1;
      cashoutBtn.textContent = `Cash Out (${formatNumber(pot)} VC)`;

      if (isRescue) {
        bannerEl.classList.remove("hidden");
        bannerEl.textContent =
          "BOOM! Watch a quick ad to defuse this bomb — the +1,000 VC Jackpot box was right next to it!";
      } else if (active.defused_tiles && active.defused_tiles.length > 0) {
        bannerEl.classList.remove("hidden");
        bannerEl.textContent = "Bomb defused! Keep revealing tiles or Cash Out now.";
      } else {
        bannerEl.classList.add("hidden");
      }

      const revealedSet = new Set(active.revealed_tiles || []);
      const defusedSet = new Set(active.defused_tiles || []);

      for (let i = 0; i < 25; i++) {
        const tile = document.createElement("button");
        tile.className = "mine-tile";
        if (revealedSet.has(i)) {
          tile.classList.add("safe");
          tile.textContent = "🪙";
          tile.disabled = true;
        } else if (defusedSet.has(i)) {
          tile.classList.add("defused");
          tile.textContent = "🛡️";
          tile.disabled = true;
        } else if (isRescue && active.pending_bomb_tile === i) {
          tile.classList.add("bomb");
          tile.textContent = "💣";
          tile.disabled = true;
        } else {
          tile.textContent = "";
          tile.disabled = isRescue || minesBusy;
          tile.addEventListener("click", () => handleMinesClick(i));
        }
        grid.appendChild(tile);
      }
      return;
    }

    // Idle / post-round reveal state
    setupEl.classList.remove("hidden");
    activeEl.classList.add("hidden");
    rescueEl.classList.add("hidden");

    const bombs = lastMinesReveal ? new Set(lastMinesReveal.mine_positions || []) : new Set();
    const jackpotTile = lastMinesReveal ? lastMinesReveal.near_miss_jackpot_tile : null;
    const hitTile = lastMinesReveal ? lastMinesReveal.hit_tile : null;
    const safeSet = lastMinesReveal ? new Set(lastMinesReveal.safe_tiles || []) : new Set();

    if (lastMinesReveal && lastMinesReveal.banner) {
      bannerEl.classList.remove("hidden");
      bannerEl.textContent = lastMinesReveal.banner;
    } else {
      bannerEl.classList.add("hidden");
      multEl.textContent = "1.00x";
      potEl.textContent = "0 VC";
      safeEl.textContent = "0";
    }

    for (let i = 0; i < 25; i++) {
      const tile = document.createElement("button");
      tile.className = "mine-tile";
      tile.disabled = true;
      if (hitTile === i) {
        tile.classList.add("bomb");
        tile.textContent = "💥";
      } else if (jackpotTile === i && lastMinesReveal && lastMinesReveal.lost) {
        tile.classList.add("near-miss-jackpot");
        tile.textContent = "💎\n+1000";
      } else if (bombs.has(i)) {
        tile.classList.add("bomb-dim");
        tile.textContent = "💣";
      } else if (safeSet.has(i)) {
        tile.classList.add("safe");
        tile.textContent = "🪙";
      } else {
        tile.textContent = "✦";
        tile.style.opacity = "0.4";
      }
      grid.appendChild(tile);
    }
  }

  async function handleMinesClick(tileIndex) {
    if (minesBusy) return;
    const user = getUser();
    if (!user || !user.active_mines_game) return;
    minesBusy = true;
    const priorRevealed = [...(user.active_mines_game.revealed_tiles || [])];
    try {
      const res = await api.playGame("mines", {
        user_id: user.user_id,
        action: "reveal",
        round_id: user.active_mines_game.round_id,
        tile_index: tileIndex,
      });
      const out = res.result;
      if (out.event === "safe_tile") {
        sfx.coin();
        haptic("light");
      } else if (out.event === "board_cleared") {
        sfx.win();
        haptic("success");
        lastMinesReveal = {
          mine_positions: out.mine_positions,
          safe_tiles: [...priorRevealed, tileIndex],
          lost: false,
          banner: out.message,
        };
        toast(out.message, "success", 4000);
      } else if (out.event === "bomb_hit_rescue_available") {
        sfx.boom();
        haptic("warning");
        toast(out.near_miss_message, "info", 4200);
      } else if (out.event === "bomb_hit_lost") {
        sfx.boom();
        haptic("error");
        lastMinesReveal = {
          mine_positions: out.mine_positions,
          near_miss_jackpot_tile: out.near_miss_jackpot_tile,
          hit_tile: tileIndex,
          safe_tiles: priorRevealed,
          lost: true,
          banner: out.near_miss_message,
        };
        toast(out.near_miss_message, "error", 4200);
      }
      applyUser(res.user);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      minesBusy = false;
      renderMinesBoard(getUser());
    }
  }

  function initMines() {
    document.getElementById("minesStartBtn").addEventListener("click", async () => {
      if (minesBusy) return;
      const bet = readBet("minesBet");
      const minesCount = Number(document.getElementById("minesCount").value || 3);
      const user = getUser();
      if (!bet || !user) return;
      minesBusy = true;
      sfx.click();
      try {
        const res = await api.playGame("mines", {
          user_id: user.user_id,
          action: "start",
          bet,
          mines_count: minesCount,
        });
        lastMinesReveal = null;
        applyUser(res.user);
        handleVerificationBonus(res.verification_event);
        toast(res.result.message, "info");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        minesBusy = false;
      }
    });

    document.getElementById("minesCashoutBtn").addEventListener("click", async () => {
      if (minesBusy) return;
      const user = getUser();
      if (!user || !user.active_mines_game) return;
      const priorRevealed = [...(user.active_mines_game.revealed_tiles || [])];
      minesBusy = true;
      try {
        const res = await api.playGame("mines", {
          user_id: user.user_id,
          action: "cashout",
          round_id: user.active_mines_game.round_id,
        });
        sfx.win();
        haptic("success");
        lastMinesReveal = {
          mine_positions: res.result.mine_positions,
          safe_tiles: priorRevealed,
          lost: false,
          banner: res.result.message,
        };
        applyUser(res.user);
        toast(res.result.message, "success");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        minesBusy = false;
      }
    });

    const forfeitHandler = async () => {
      const user = getUser();
      if (!user || !user.active_mines_game) return;
      const active = user.active_mines_game;
      try {
        const res = await api.playGame("mines", {
          user_id: user.user_id,
          action: "give_up",
          round_id: active.round_id,
        });
        lastMinesReveal = {
          mine_positions: res.result.mine_positions,
          near_miss_jackpot_tile: res.result.near_miss_jackpot_tile,
          hit_tile: active.pending_bomb_tile,
          safe_tiles: active.revealed_tiles || [],
          lost: true,
          banner: active.pending_bomb_tile !== null
            ? "Round ended! The glowing tile shows the +1,000 VC Near-Miss Jackpot."
            : res.result.message,
        };
        applyUser(res.user);
        toast("Round closed.", "info");
      } catch (err) {
        toast(err.message, "error");
      }
    };

    document.getElementById("minesForfeitBtn").addEventListener("click", forfeitHandler);
    document.getElementById("minesDeclineRescueBtn").addEventListener("click", forfeitHandler);
    document.getElementById("minesRescueBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("mines_rescue", null);
    });
    document.getElementById("minesRefillBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("extra_turn", "mines");
    });
  }

  // --------------------------------------------------------------------------
  // MODULE 3: CRASH (ROCKET FLIGHT)
  // --------------------------------------------------------------------------
  function drawCrashCanvas(mult, crashed = false) {
    const canvas = document.getElementById("crashCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Subtle background grid
    ctx.strokeStyle = "rgba(148, 163, 184, 0.08)";
    ctx.lineWidth = 1;
    for (let x = 40; x < w; x += 50) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    }
    for (let y = 30; y < h; y += 45) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }

    // Flight curve mapped cleanly inside canvas bounds
    const padX = 28;
    const padY = 26;
    const maxVis = Math.max(2.2, mult * 1.15);
    const points = crashCurvePoints.length > 0 ? crashCurvePoints : [1.0, mult];

    const coords = points.map((m, i) => {
      const t = points.length === 1 ? 0 : i / Math.max(1, points.length - 1);
      const x = padX + t * (w - padX * 2.2);
      const normY = Math.min(1, Math.log(Math.max(1, m)) / Math.log(maxVis));
      const y = h - padY - normY * (h - padY * 2.2);
      return { x, y };
    });

    if (coords.length > 1) {
      ctx.beginPath();
      ctx.moveTo(coords[0].x, h - padY);
      coords.forEach((p) => ctx.lineTo(p.x, p.y));
      ctx.lineTo(coords[coords.length - 1].x, h - padY);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, 0, 0, h);
      grad.addColorStop(0, crashed ? "rgba(239,68,68,0.35)" : "rgba(16,185,129,0.3)");
      grad.addColorStop(1, "rgba(16,185,129,0.01)");
      ctx.fillStyle = grad;
      ctx.fill();

      ctx.beginPath();
      coords.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      ctx.strokeStyle = crashed ? "#ef4444" : "#34d399";
      ctx.lineWidth = 3.5;
      ctx.stroke();
    }

    const tip = coords[coords.length - 1] || { x: padX, y: h - padY };
    ctx.font = "22px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(crashed ? "💥" : "🚀", tip.x, tip.y);
  }

  function stopCrashLoops() {
    if (crashRaf) { cancelAnimationFrame(crashRaf); crashRaf = null; }
    if (crashPollTimer) { clearInterval(crashPollTimer); crashPollTimer = null; }
  }

  function setCrashUI(running) {
    document.getElementById("crashStartBtn").classList.toggle("hidden", running);
    document.getElementById("crashCashoutBtn").classList.toggle("hidden", !running);
  }

  function beginCrashAnimation(round) {
    stopCrashLoops();
    crashActiveRound = round;
    crashCrashedPoint = null;
    crashCurvePoints = [1.0];
    setCrashUI(true);

    const multEl = document.getElementById("crashMult");
    const tipEl = document.getElementById("crashTip");
    const cashBtn = document.getElementById("crashCashoutBtn");
    tipEl.classList.add("hidden");
    multEl.className = "crash-mult running";

    const startedMs = new Date(round.started_at).getTime();
    const growth = Number(round.growth_rate || 0.18);

    const frame = () => {
      if (!crashActiveRound) return;
      const elapsedSec = Math.max(0, (Date.now() - startedMs) / 1000);
      crashDisplayMult = Math.max(1.0, Math.exp(growth * elapsedSec));
      multEl.textContent = `${crashDisplayMult.toFixed(2)}x`;
      cashBtn.textContent = `Cash Out (${Math.round(round.bet * crashDisplayMult)} VC)`;
      if (crashCurvePoints.length < 90) {
        crashCurvePoints.push(crashDisplayMult);
      } else {
        crashCurvePoints[crashCurvePoints.length - 1] = crashDisplayMult;
      }
      drawCrashCanvas(crashDisplayMult, false);
      crashRaf = requestAnimationFrame(frame);
    };
    crashRaf = requestAnimationFrame(frame);

    // Server-authoritative polling so crash_point stays hidden until real bust
    crashPollTimer = setInterval(async () => {
      if (!crashActiveRound) return;
      const user = getUser();
      if (!user) return;
      try {
        const res = await api.playGame("crash", {
          user_id: user.user_id,
          action: "tick",
          round_id: crashActiveRound.round_id,
        });
        if (res.result && res.result.crashed) {
          stopCrashLoops();
          crashActiveRound = null;
          crashCrashedPoint = res.result.crash_point;
          multEl.className = "crash-mult crashed";
          multEl.textContent = `${Number(crashCrashedPoint).toFixed(2)}x`;
          tipEl.textContent = `Near-Miss Cashout Tip: ${Number(res.result.near_miss_tip).toFixed(2)}x`;
          tipEl.classList.remove("hidden");
          drawCrashCanvas(crashCrashedPoint, true);
          setCrashUI(false);
          sfx.boom();
          haptic("error");
          toast(res.result.near_miss_message, "error", 4000);
          applyUser(res.user);
        }
      } catch (_err) {
        // Ignore transient poll errors
      }
    }, 180);
  }

  function initCrash() {
    drawCrashCanvas(1.0, false);

    document.getElementById("crashStartBtn").addEventListener("click", async () => {
      if (crashActiveRound) return;
      const bet = readBet("crashBet");
      const user = getUser();
      if (!bet || !user) return;
      sfx.click();
      try {
        const res = await api.playGame("crash", {
          user_id: user.user_id,
          action: "start",
          bet,
        });
        applyUser(res.user);
        handleVerificationBonus(res.verification_event);
        beginCrashAnimation(res.result.round);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    document.getElementById("crashCashoutBtn").addEventListener("click", async () => {
      if (!crashActiveRound) return;
      const user = getUser();
      if (!user) return;
      const round = crashActiveRound;
      const snapMult = Number(crashDisplayMult.toFixed(2));
      stopCrashLoops();
      crashActiveRound = null;
      setCrashUI(false);

      try {
        const res = await api.playGame("crash", {
          user_id: user.user_id,
          action: "cashout",
          round_id: round.round_id,
          client_multiplier: snapMult,
        });
        const out = res.result;
        const multEl = document.getElementById("crashMult");
        const tipEl = document.getElementById("crashTip");
        if (out.won) {
          multEl.className = "crash-mult running";
          multEl.textContent = `${Number(out.multiplier).toFixed(2)}x`;
          tipEl.textContent = `Flew to ${Number(out.crash_point).toFixed(2)}x!`;
          tipEl.classList.remove("hidden");
          drawCrashCanvas(out.multiplier, false);
          sfx.win();
          haptic("success");
          toast(out.message, "success", 3800);
        } else {
          multEl.className = "crash-mult crashed";
          multEl.textContent = `${Number(out.crash_point).toFixed(2)}x`;
          tipEl.textContent = `Near-Miss Cashout Tip: ${Number(out.near_miss_tip).toFixed(2)}x`;
          tipEl.classList.remove("hidden");
          drawCrashCanvas(out.crash_point, true);
          sfx.boom();
          haptic("error");
          toast(out.message, "error", 3800);
        }
        applyUser(res.user);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    document.getElementById("crashRefillBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("extra_turn", "crash");
    });
  }

  // --------------------------------------------------------------------------
  // MODULE 4: LUCKY SPIN WHEEL
  // --------------------------------------------------------------------------
  function drawWheel(rotationRad = 0) {
    const canvas = document.getElementById("spinCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    const r = cx - 8;
    const arc = (Math.PI * 2) / WHEEL_SLICES.length;

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    WHEEL_SLICES.forEach((slice, i) => {
      const start = rotationRad + i * arc;
      const end = start + arc;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, r, start, end);
      ctx.closePath();
      ctx.fillStyle = slice.color;
      ctx.fill();
      ctx.strokeStyle = "rgba(245, 185, 66, 0.55)";
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(start + arc / 2);
      ctx.textAlign = "right";
      ctx.fillStyle = slice.text;
      ctx.font = "bold 13px sans-serif";
      ctx.fillText(slice.label, r - 18, 5);
      ctx.restore();
    });

    // Center gold cap
    ctx.beginPath();
    ctx.arc(cx, cy, 24, 0, Math.PI * 2);
    ctx.fillStyle = "#f5b942";
    ctx.fill();
    ctx.strokeStyle = "#161004";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.fillStyle = "#161004";
    ctx.font = "900 12px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("VAULT", cx, cy);
  }

  function animateWheelToSlice(sliceIndex) {
    return new Promise((resolve) => {
      const arc = (Math.PI * 2) / WHEEL_SLICES.length;
      const pointerAngle = -Math.PI / 2;
      const sliceCenterLocal = sliceIndex * arc + arc / 2;
      const currentNorm = ((wheelAngle % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
      const desiredNorm = (((pointerAngle - sliceCenterLocal) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
      let delta = desiredNorm - currentNorm;
      if (delta <= 0) delta += Math.PI * 2;
      const targetAngle = wheelAngle + Math.PI * 2 * 5 + delta;
      const startAngle = wheelAngle;
      const duration = 3100;
      const startTime = performance.now();

      const step = (now) => {
        const t = Math.min(1, (now - startTime) / duration);
        const eased = 1 - Math.pow(1 - t, 3);
        wheelAngle = startAngle + (targetAngle - startAngle) * eased;
        drawWheel(wheelAngle);
        if (t < 1) {
          requestAnimationFrame(step);
        } else {
          resolve();
        }
      };
      requestAnimationFrame(step);
    });
  }

  function initSpinWheel() {
    drawWheel(0);

    document.getElementById("spinBtn").addEventListener("click", async () => {
      if (spinBusy) return;
      const user = getUser();
      if (!user) return;
      spinBusy = true;
      const btn = document.getElementById("spinBtn");
      const statusEl = document.getElementById("spinStatusText");
      btn.disabled = true;
      statusEl.textContent = "Spinning the Vault Wheel...";
      sfx.click();

      try {
        const res = await api.playGame("spin_wheel", { user_id: user.user_id });
        const out = res.result;
        await animateWheelToSlice(out.slice_index);
        statusEl.textContent = out.message;
        applyUser(res.user);
        handleVerificationBonus(res.verification_event);

        if (out.is_jackpot) {
          sfx.win();
          haptic("success");
          toast("JACKPOT +1,000 VC!!", "success", 5000);
        } else if (out.grants_ad_spin) {
          sfx.coin();
          haptic("warning");
          toast(out.message, "info", 4200);
        } else {
          sfx.coin();
          haptic("light");
          toast(out.message, "success");
        }
      } catch (err) {
        statusEl.textContent = err.message;
        toast(err.message, "error");
      } finally {
        spinBusy = false;
        btn.disabled = false;
      }
    });

    document.getElementById("spinAdBonusBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("spin_again", null);
    });

    document.getElementById("spinRefillBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("extra_turn", "spin_wheel");
    });
  }

  // --------------------------------------------------------------------------
  // MODULE 5: PLINKO (8 ROWS, 9 SLOTS)
  // --------------------------------------------------------------------------
  function getPlinkoGeometry(canvas) {
    const w = canvas.width;
    const h = canvas.height;
    const rows = 8;
    const topY = 34;
    const bottomY = h - 54;
    const rowGap = (bottomY - topY) / rows;
    const colGap = 38;
    const centerX = w / 2;
    return { w, h, rows, topY, bottomY, rowGap, colGap, centerX };
  }

  function drawPlinkoBoard(ballPos = null) {
    const canvas = document.getElementById("plinkoCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const g = getPlinkoGeometry(canvas);

    ctx.clearRect(0, 0, g.w, g.h);

    // Draw triangular peg grid (row r has r + 1 pegs)
    for (let r = 0; r < g.rows; r++) {
      const pegsInRow = r + 3;
      const y = g.topY + r * g.rowGap;
      const startX = g.centerX - ((pegsInRow - 1) * g.colGap) / 2;
      for (let c = 0; c < pegsInRow; c++) {
        const x = startX + c * g.colGap;
        ctx.beginPath();
        ctx.arc(x, y, 4.2, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(226, 232, 240, 0.85)";
        ctx.fill();
      }
    }

    // Draw 9 multiplier buckets aligned under bottom row
    const slotCount = SLOTS_LAYOUT.length;
    const slotW = g.colGap - 4;
    const slotY = g.bottomY + 10;
    const startSlotX = g.centerX - ((slotCount - 1) * g.colGap) / 2;
    SLOTS_LAYOUT.forEach((mult, idx) => {
      const x = startSlotX + idx * g.colGap;
      let fill = "#78350f";
      if (mult >= 5) fill = "#059669";
      else if (mult >= 2) fill = "#4f46e5";
      else if (mult === 0.2) fill = "#7f1d1d";

      ctx.save();
      ctx.fillStyle = idx === plinkoFlashSlot ? "#f5b942" : fill;
      ctx.beginPath();
      if (ctx.roundRect) {
        ctx.roundRect(x - slotW / 2, slotY, slotW, 30, 6);
      } else {
        ctx.rect(x - slotW / 2, slotY, slotW, 30);
      }
      ctx.fill();
      ctx.fillStyle = idx === plinkoFlashSlot ? "#141007" : "#f8fafc";
      ctx.font = "bold 10px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(`${mult}x`, x, slotY + 15);
      ctx.restore();
    });

    if (ballPos) {
      ctx.beginPath();
      ctx.arc(ballPos.x, ballPos.y, 9, 0, Math.PI * 2);
      ctx.fillStyle = "#ffd97d";
      ctx.shadowColor = "#f5b942";
      ctx.shadowBlur = 14;
      ctx.fill();
      ctx.shadowBlur = 0;
    }
  }

  function animatePlinkoPath(path, targetSlot) {
    return new Promise((resolve) => {
      const canvas = document.getElementById("plinkoCanvas");
      const g = getPlinkoGeometry(canvas);
      // Compute exact waypoint list matching server's L/R drift path
      const waypoints = [{ x: g.centerX, y: 12 }];
      let rights = 0;
      for (let r = 0; r < path.length; r++) {
        rights += path[r] === "R" ? 1 : 0;
        const offsetFromCenter = rights - (r + 1) / 2;
        waypoints.push({
          x: g.centerX + offsetFromCenter * g.colGap,
          y: g.topY + (r + 1) * g.rowGap,
        });
      }
      waypoints.push({
        x: g.centerX + (targetSlot - 4) * g.colGap,
        y: g.bottomY + 18,
      });

      const totalSegs = waypoints.length - 1;
      const segDuration = 145;
      const start = performance.now();

      const step = (now) => {
        const elapsed = now - start;
        const segIdx = Math.min(totalSegs - 1, Math.floor(elapsed / segDuration));
        const localT = Math.min(1, (elapsed - segIdx * segDuration) / segDuration);
        const a = waypoints[segIdx];
        const b = waypoints[segIdx + 1];
        const x = a.x + (b.x - a.x) * localT;
        const bounce = Math.sin(localT * Math.PI) * -6;
        const y = a.y + (b.y - a.y) * localT + bounce;
        drawPlinkoBoard({ x, y });
        if (elapsed < totalSegs * segDuration) {
          requestAnimationFrame(step);
        } else {
          plinkoFlashSlot = targetSlot;
          drawPlinkoBoard(waypoints[waypoints.length - 1]);
          setTimeout(() => {
            plinkoFlashSlot = -1;
            drawPlinkoBoard(null);
            resolve();
          }, 550);
        }
      };
      requestAnimationFrame(step);
    });
  }

  function initPlinko() {
    drawPlinkoBoard(null);

    document.getElementById("plinkoDropBtn").addEventListener("click", async () => {
      if (plinkoBusy) return;
      const bet = readBet("plinkoBet");
      const user = getUser();
      if (!bet || !user) return;
      plinkoBusy = true;
      const btn = document.getElementById("plinkoDropBtn");
      const statusEl = document.getElementById("plinkoStatusText");
      btn.disabled = true;
      statusEl.textContent = "Dropping orb...";
      sfx.click();

      try {
        const res = await api.playGame("plinko", { user_id: user.user_id, bet });
        const out = res.result;
        await animatePlinkoPath(out.path, out.slot_index);

        statusEl.textContent = out.message;
        plinkoHistory.unshift(out.multiplier);
        plinkoHistory = plinkoHistory.slice(0, 6);
        const histEl = document.getElementById("plinkoHistory");
        histEl.innerHTML = plinkoHistory
          .map((m) => `<span class="history-chip ${m >= 1 ? "high" : "low"}">${m}x</span>`)
          .join("");

        applyUser(res.user);
        handleVerificationBonus(res.verification_event);
        if (out.multiplier >= 1) {
          sfx.win();
          haptic("success");
          toast(out.message, "success");
        } else {
          sfx.coin();
          haptic("light");
          toast(out.message, "info");
        }
      } catch (err) {
        statusEl.textContent = err.message;
        toast(err.message, "error");
      } finally {
        plinkoBusy = false;
        btn.disabled = false;
      }
    });

    document.getElementById("plinkoRefillBtn").addEventListener("click", () => {
      window.DLV_APP.watchAdFlow("extra_turn", "plinko");
    });
  }

  function syncGameUI(user) {
    if (!user) return;
    const limits = user.game_limits || {};
    const updateTurns = (key, badgeId, refillBtnId) => {
      const n = Number(limits[key] || 0);
      const badge = document.getElementById(badgeId);
      if (badge) badge.textContent = `${n} left`;
      const refill = document.getElementById(refillBtnId);
      if (refill) refill.classList.toggle("hidden", n > 0);
    };

    updateTurns("big_small_turns", "bsTurnsBadge", "bsRefillBtn");
    updateTurns("mines_turns", "minesTurnsBadge", "minesRefillBtn");
    updateTurns("crash_turns", "crashTurnsBadge", "crashRefillBtn");
    updateTurns("spin_wheel_turns", "spinTurnsBadge", "spinRefillBtn");
    updateTurns("plinko_turns", "plinkoTurnsBadge", "plinkoRefillBtn");

    document.getElementById("bsStreakBadge").textContent =
      `Win streak: ${user.big_small_consecutive_wins || 0}`;

    document.getElementById("spinAdBonusBtn").classList.toggle("hidden", !user.pending_ad_spin);

    renderMinesBoard(user);

    // Resume live Crash animation if user refreshed mid-flight
    if (user.active_crash_game && !crashActiveRound) {
      beginCrashAnimation(user.active_crash_game);
    }
  }

  window.DLV_GAMES = {
    init() {
      initBigSmall();
      initMines();
      initCrash();
      initSpinWheel();
      initPlinko();
    },
    syncUI: syncGameUI,
  };
})();
