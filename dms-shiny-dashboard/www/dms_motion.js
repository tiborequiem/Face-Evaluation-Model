// Sentinel DMS Employer Portal - Left Rail Navigation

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

  function registerHandlers() {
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
