/* ============================================================================
   UI Helpers: Toasts, Tabs, Web Audio Sound Effects, Haptics
   ============================================================================ */

(function () {
  let audioCtx = null;
  let soundEnabled = localStorage.getItem("dlv_sound") !== "off";

  function ensureAudio() {
    if (!soundEnabled) return null;
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) audioCtx = new AC();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function beep(freq = 520, duration = 0.09, type = "sine", gainVal = 0.06) {
    const ctx = ensureAudio();
    if (!ctx) return;
    try {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, ctx.currentTime);
      gain.gain.setValueAtTime(gainVal, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + duration);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + duration);
    } catch (_err) {
      // Ignore audio restrictions silently
    }
  }

  const sfx = {
    click: () => beep(640, 0.05, "triangle", 0.04),
    coin: () => {
      beep(880, 0.08, "sine", 0.06);
      setTimeout(() => beep(1174, 0.12, "sine", 0.05), 60);
    },
    win: () => {
      [523, 659, 784, 1046].forEach((f, i) => setTimeout(() => beep(f, 0.12, "triangle", 0.06), i * 65));
    },
    boom: () => {
      beep(150, 0.25, "sawtooth", 0.08);
      setTimeout(() => beep(90, 0.28, "square", 0.06), 70);
    },
    tick: () => beep(760, 0.03, "square", 0.02),
    isEnabled: () => soundEnabled,
    toggle: () => {
      soundEnabled = !soundEnabled;
      localStorage.setItem("dlv_sound", soundEnabled ? "on" : "off");
      return soundEnabled;
    },
  };

  function haptic(kind = "light") {
    const tg = window.DLV_TG;
    if (!tg || !tg.HapticFeedback) return;
    try {
      if (kind === "success" || kind === "error" || kind === "warning") {
        tg.HapticFeedback.notificationOccurred(kind);
      } else {
        tg.HapticFeedback.impactOccurred(kind);
      }
    } catch (_e) {
      // noop
    }
  }

  function toast(message, type = "info", durationMs = 3200) {
    const stack = document.getElementById("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(-8px)";
      el.style.transition = "all 0.2s ease";
      setTimeout(() => el.remove(), 220);
    }, durationMs);
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-panel").forEach((el) => {
      el.classList.toggle("active", el.dataset.tab === tabName);
    });
    document.querySelectorAll(".bottom-nav .nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.nav === tabName);
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
    document.dispatchEvent(new CustomEvent("dlv:tab", { detail: tabName }));
  }

  function switchGameTab(gameKey) {
    document.querySelectorAll(".game-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.gameTab === gameKey);
    });
    document.querySelectorAll(".game-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `panel-${gameKey}`);
    });
    document.dispatchEvent(new CustomEvent("dlv:game-tab", { detail: gameKey }));
  }

  function formatNumber(n) {
    return Number(n || 0).toLocaleString("en-US");
  }

  window.DLV_UI = { sfx, haptic, toast, switchTab, switchGameTab, formatNumber };
})();
