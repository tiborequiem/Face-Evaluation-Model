// Sentinel DMS Employer Portal - Navigation, Keyboard Submit, & Motion

(function () {
  const PAGE_META = {
    overview: {
      title: "Overview",
      sub: "Completed drive safety KPIs, behavior breakdown, and session risk comparison."
    },
    session: {
      title: "Session Inspector",
      sub: "Per-drive Gantt timeline, EAR trace, event log, and 30s identity checks."
    },
    analytics: {
      title: "Analytics & Validation",
      sub: "Drowsiness/Unsafe actions, confidence analysis, and model evaluation."
    }
  };

  const prefersReducedMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function setActiveNav(tabId) {
    document.querySelectorAll(".dms-nav-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.tab === tabId);
    });
    const meta = PAGE_META[tabId];
    const titleEl = document.getElementById("dms_page_title");
    const subEl = document.getElementById("dms_page_sub");
    if (meta && titleEl && subEl) {
      titleEl.textContent = meta.title;
      subEl.textContent = meta.sub;
    }
    const activePanel = document.querySelector("#main_tabs .tab-pane.active");
    if (activePanel && !prefersReducedMotion()) {
      activePanel.classList.remove("dms-panel-enter");
      void activePanel.offsetWidth;
      activePanel.classList.add("dms-panel-enter");
    }
  }

  document.addEventListener("click", (e) => {
    const navBtn = e.target.closest(".dms-nav-btn");
    if (navBtn) {
      const tab = navBtn.dataset.tab;
      setActiveNav(tab);
      if (window.Shiny && typeof Shiny.setInputValue === "function") {
        Shiny.setInputValue("active_tab", tab, { priority: "event" });
      }
      const rail = document.getElementById("dms_left_rail");
      if (rail) rail.classList.remove("is-open");
      return;
    }

    const mobileBtn = e.target.closest("#dms_mobile_nav_btn");
    if (mobileBtn) {
      const rail = document.getElementById("dms_left_rail");
      if (rail) rail.classList.toggle("is-open");
    }
  });

  // Allow Enter key inside Auth inputs to submit the active Sign-In or Create Account form
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    const target = e.target;
    if (!target || !target.closest || !target.closest(".dms-auth-card")) return;
    if (target.tagName !== "INPUT") return;
    const activePane = target.closest(".tab-pane.active") || target.closest(".dms-auth-card");
    if (!activePane) return;
    const submitBtn = activePane.querySelector("button.btn-dark, button[id$='_submit']");
    if (submitBtn) {
      e.preventDefault();
      submitBtn.click();
    }
  });

  function animateNumericOutputs(root) {
    if (prefersReducedMotion()) return;
    const scope = root || document;
    scope.querySelectorAll(".bslib-value-box .value-box-value, .dms-kpi-value").forEach((el) => {
      const text = (el.textContent || "").trim();
      if (!text || text === el.dataset.dmsWritten || text === el.dataset.dmsTarget) return;
      const m = text.match(/^(-?\d+(?:\.\d+)?)(.*)$/);
      if (!m) {
        el.dataset.dmsTarget = text;
        el.dataset.dmsWritten = text;
        return;
      }
      const targetVal = parseFloat(m[1]);
      if (!Number.isFinite(targetVal)) return;
      if (el._dmsRaf) {
        cancelAnimationFrame(el._dmsRaf);
        el._dmsRaf = 0;
      }
      el.dataset.dmsTarget = text;
      const suffix = m[2] || "";
      const decimals = (m[1].split(".")[1] || "").length;
      const start = performance.now();
      const duration = 360;
      const tick = (now) => {
        if (el.dataset.dmsTarget !== text) return;
        const p = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - p, 3);
        const cur = targetVal * eased;
        const rendered = p < 1 ? cur.toFixed(decimals) + suffix : text;
        el.dataset.dmsWritten = rendered;
        el.textContent = rendered;
        if (p < 1) {
          el._dmsRaf = requestAnimationFrame(tick);
        } else {
          el._dmsRaf = 0;
        }
      };
      el._dmsRaf = requestAnimationFrame(tick);
    });
  }

  function suppressPasswordManagers(root) {
    const scope = root || document;
    const inputs = scope.querySelectorAll("input:not([type='password'])");
    inputs.forEach((el) => {
      if (el.closest(".dms-auth-card")) return;
      el.setAttribute("autocomplete", "off");
      el.setAttribute("data-bwignore", "true");
      el.setAttribute("data-lpignore", "true");
      el.setAttribute("data-1p-ignore", "true");
      el.setAttribute("aria-autocomplete", "none");
    });
  }

  function registerHandlers() {
    suppressPasswordManagers(document);
    const stage = document.getElementById("app_stage") || document.body;
    if (stage && typeof MutationObserver !== "undefined") {
      const obs = new MutationObserver(() => {
        suppressPasswordManagers(stage);
        animateNumericOutputs(stage);
      });
      obs.observe(stage, { childList: true, subtree: true, characterData: true });
    }
    if (!window.Shiny || !Shiny.addCustomMessageHandler) return;
    Shiny.addCustomMessageHandler("dms_switch_tab", function (msg) {
      if (msg && msg.tab) setActiveNav(msg.tab);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", registerHandlers);
  } else {
    registerHandlers();
  }
})();
