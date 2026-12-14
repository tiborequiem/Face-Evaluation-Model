/* ============================================================================
   FleetGuard Animated Mission Control - Application State & API Controller
   ============================================================================ */

(function () {
  "use strict";

  const STORAGE_KEY = "fleetguard_portal_session_v1";
  const THEME_KEY = "fleetguard_portal_theme_v1";

  const state = {
    user: null,
    scope: "my_and_open",
    search: "",
    minScore: 0,
    drivers: [],
    selectedDriverId: null,
    summaryCache: new Map(),
    medicalCache: new Map(),
    drawerDriverId: null,
    drawerEvents: [],
    driverTrips: [],
    driverEvents: [],
    theme: "dark",
  };

  let ambientBg = null;
  let radarChart = null;
  let employerEcg = null;
  let driverEcg = null;
  let drawerPlayer = null;
  let driverPlayer = null;

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const region = $("toastRegion");
    if (!region) return;
    const node = document.createElement("div");
    node.className = "toast";
    node.textContent = msg;
    region.appendChild(node);
    setTimeout(() => node.remove(), 3400);
  }

  function apiHeaders(extra = {}) {
    const headers = { "Content-Type": "application/json", ...extra };
    if (state.user && state.user.id) {
      headers["X-User-Id"] = String(state.user.id);
    }
    return headers;
  }

  async function apiJson(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      headers: apiHeaders(options.headers || {}),
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text };
    }
    if (!res.ok) {
      const msg = (data && data.detail) ? data.detail : `HTTP ${res.status}`;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return data;
  }

  /* --------------------------------------------------------------------------
     Theme & Spotlight Pointer Tracking
     -------------------------------------------------------------------------- */
  function applyTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", state.theme);
    localStorage.setItem(THEME_KEY, state.theme);
    const btn = $("themeToggleBtn");
    if (btn) {
      btn.textContent = state.theme === "dark" ? "Daylight Mode" : "Night Cockpit";
    }
    if (ambientBg) ambientBg.drawFrame();
    if (radarChart) radarChart.draw();
    if (employerEcg) employerEcg.draw();
    if (driverEcg) driverEcg.draw();
    if (drawerPlayer) drawerPlayer.drawAll();
    if (driverPlayer) driverPlayer.drawAll();
  }

  function initSpotlightCards() {
    document.addEventListener("pointermove", (ev) => {
      const card = ev.target.closest(".spotlight-card");
      if (!card) return;
      const r = card.getBoundingClientRect();
      card.style.setProperty("--spot-x", `${ev.clientX - r.left}px`);
      card.style.setProperty("--spot-y", `${ev.clientY - r.top}px`);
    });
  }

  function triggerStagger(containerSelector) {
    const items = document.querySelectorAll(`${containerSelector} .stagger-item`);
    items.forEach((el, idx) => {
      el.classList.remove("is-visible");
      el.style.animationDelay = `${idx * 65}ms`;
      requestAnimationFrame(() => el.classList.add("is-visible"));
    });
  }

  /* --------------------------------------------------------------------------
     Authentication & Role Routing
     -------------------------------------------------------------------------- */
  function showAuthError(msg) {
    const box = $("authError");
    if (!box) return;
    if (!msg) {
      box.classList.add("hidden");
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.classList.remove("hidden");
  }

  function setAuthTab(tab) {
    const isLogin = tab === "login";
    $("tabLoginBtn").classList.toggle("active", isLogin);
    $("tabSignupBtn").classList.toggle("active", !isLogin);
    $("loginForm").classList.toggle("hidden", !isLogin);
    $("signupForm").classList.toggle("hidden", isLogin);
    showAuthError("");
  }

  async function loginWith(email, password) {
    showAuthError("");
    try {
      const user = await apiJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      state.user = user;
      localStorage.setItem(STORAGE_KEY, JSON.stringify(user));
      await enterWorkspace();
    } catch (err) {
      showAuthError(err.message || "Sign-in failed.");
    }
  }

  async function enterWorkspace() {
    if (!state.user) return;
    $("authView").classList.add("hidden");
    $("portalShell").classList.remove("hidden");
    $("userDisplayName").textContent = state.user.full_name;
    $("userSubMeta").textContent = state.user.company_name || state.user.license_number || state.user.email;

    if (state.user.role === "employer") {
      $("roleChip").textContent = "EMPLOYER MISSION CONTROL";
      $("employerView").classList.remove("hidden");
      $("driverView").classList.add("hidden");
      triggerStagger("#employerView");
      await loadEmployerDashboard();
    } else {
      $("roleChip").textContent = "DRIVER COCKPIT PORTAL";
      $("driverView").classList.remove("hidden");
      $("employerView").classList.add("hidden");
      await loadDriverPortal();
    }
  }

  function signOut() {
    state.user = null;
    localStorage.removeItem(STORAGE_KEY);
    if (drawerPlayer) drawerPlayer.stop();
    if (driverPlayer) driverPlayer.stop();
    closeInspectionDrawer();
    $("portalShell").classList.add("hidden");
    $("authView").classList.remove("hidden");
  }

  /* --------------------------------------------------------------------------
     Employer View: KPIs, Morphing Radar, Focus Stream, Fleet Directory
     -------------------------------------------------------------------------- */
  function medTierClass(status) {
    const s = String(status || "UNRECORDED").toUpperCase();
    if (s === "FIT") return "ok";
    if (s === "CAUTION" || s === "UNRECORDED") return "warn";
    return "danger";
  }

  function computeRadarAxes(driver, summary) {
    const counts = summary ? (summary.behavior_counts || {}) : {};
    const total = Math.max(1, Object.values(counts).reduce((a, b) => a + Number(b || 0), 0));
    const ratioPenalty = (key, scale) => Math.max(0, Math.min(100, 100 - ((counts[key] || 0) / total) * scale));

    const focus = summary
      ? ratioPenalty("Distracted", 240)
      : Math.max(45, Number(driver.safety_score || 80));
    const vigilance = summary
      ? Math.min(ratioPenalty("Drowsy", 280), ratioPenalty("Incapacitation", 380))
      : Math.max(45, Number(driver.safety_score || 80));
    const handsFree = summary
      ? Math.min(ratioPenalty("Using Phone", 260), ratioPenalty("Eating", 200), ratioPenalty("Drinking", 200))
      : 86;
    const headPosture = summary ? ratioPenalty("Distracted", 180) : 88;
    const medMap = { FIT: 96, CAUTION: 68, UNRECORDED: 55, EXPIRED: 40, HOLD: 24 };
    const medScore = medMap[driver.medical_status] ?? 65;
    const idScore = driver.identity_match_pct !== null && driver.identity_match_pct !== undefined
      ? Number(driver.identity_match_pct)
      : (driver.has_face_enrolled ? 85 : 35);

    return [focus, vigilance, handsFree, headPosture, medScore, idScore];
  }

  async function loadEmployerDashboard() {
    const params = new URLSearchParams({
      scope: state.scope,
      min_score: String(state.minScore || 0),
    });
    if (state.search.trim()) params.set("search", state.search.trim());

    try {
      const drivers = await apiJson(`/api/employer/drivers?${params.toString()}`);
      state.drivers = Array.isArray(drivers) ? drivers : [];
      renderEmployerKpis(state.drivers);
      renderFleetTable(state.drivers);

      if (state.drivers.length > 0) {
        const keep = state.drivers.find((d) => d.driver_id === state.selectedDriverId);
        await selectEmployerDriver(keep ? keep.driver_id : state.drivers[0].driver_id);
      } else {
        $("openDrawerBtn").disabled = true;
        $("focusDriverTitle").textContent = "No matching drivers";
      }
    } catch (err) {
      showToast(`Failed loading fleet: ${err.message}`);
    }
  }

  function renderEmployerKpis(drivers) {
    const count = drivers.length;
    const scored = drivers.filter((d) => d.safety_score !== null && d.safety_score !== undefined);
    const avgScore = scored.length
      ? scored.reduce((acc, d) => acc + Number(d.safety_score), 0) / scored.length
      : 0;
    const idMatched = drivers.filter((d) => d.identity_match_pct !== null && d.identity_match_pct !== undefined);
    const avgId = idMatched.length
      ? idMatched.reduce((acc, d) => acc + Number(d.identity_match_pct), 0) / idMatched.length
      : 0;
    const fitCount = drivers.filter((d) => d.medical_status === "FIT").length;
    const holdCount = drivers.filter((d) => d.medical_status === "HOLD" || d.medical_status === "EXPIRED").length;

    FleetCharts.animateNumber($("kpiDrivers"), count, { decimals: 0 });
    FleetCharts.animateNumber($("kpiAvgScore"), avgScore, { decimals: 1 });
    FleetCharts.animateNumber($("kpiAvgId"), avgId, { decimals: 1, suffix: "%" });
    $("kpiMedFit").textContent = `${fitCount} / ${holdCount}`;

    const scoreSeries = scored.slice(0, 8).map((d) => Number(d.safety_score));
    const idSeries = idMatched.slice(0, 8).map((d) => Number(d.identity_match_pct));
    FleetCharts.renderSparkline($("sparkDrivers"), [Math.max(1, count - 3), Math.max(1, count - 1), count, count]);
    FleetCharts.renderSparkline($("sparkSafety"), scoreSeries, "#34d399");
    FleetCharts.renderSparkline($("sparkId"), idSeries, "#38bdf8");
    FleetCharts.renderSparkline($("sparkMed"), [fitCount, Math.max(0, fitCount - holdCount), fitCount + 1, fitCount], "#fbbf24");
  }

  function renderFleetTable(drivers) {
    const body = $("fleetTableBody");
    if (!body) return;
    if (!drivers.length) {
      body.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:26px;">No drivers match the current filter.</td></tr>`;
      return;
    }

    body.innerHTML = drivers
      .map((d) => {
        const isSel = d.driver_id === state.selectedDriverId;
        const score = d.safety_score !== null && d.safety_score !== undefined ? Number(d.safety_score) : null;
        const scoreCol = score === null ? "var(--ink-muted)" : score >= 90 ? "var(--ok)" : score >= 75 ? "var(--accent)" : "var(--danger)";
        const idTxt = d.identity_match_pct !== null && d.identity_match_pct !== undefined ? `${Number(d.identity_match_pct).toFixed(1)}%` : "--";
        const medCls = medTierClass(d.medical_status);
        const vitalsTxt = d.latest_bp ? `${d.latest_bp} · ${d.latest_glucose_mgdl ? Math.round(d.latest_glucose_mgdl) : "--"} mg/dL` : "No check";
        const myCompanyId = state.user ? state.user.id : null;
        const inMyFleet = Array.isArray(d.employers)
          ? d.employers.some((e) => e.id === myCompanyId)
          : d.employer_id === myCompanyId;

        return `
          <tr class="fleet-row ${isSel ? "selected" : ""}" data-driver-id="${d.driver_id}">
            <td>
              <div class="drv-cell">
                <strong>${escapeHtml(d.full_name)}</strong>
                <span>${escapeHtml(d.license_number || "No CDL")} · ${d.years_experience}y exp</span>
              </div>
            </td>
            <td>
              <div class="score-bar-wrap">
                <strong class="mono-val" style="color:${scoreCol}">${score !== null ? score.toFixed(1) : "--"}</strong>
                <div class="score-bar-track">
                  <div class="score-bar-fill" style="width:${score !== null ? Math.min(100, score) : 0}%;background:${scoreCol};"></div>
                </div>
              </div>
            </td>
            <td class="mono-val">${idTxt}</td>
            <td>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <span class="status-pill ${medCls}">${d.medical_status}</span>
                <span style="font-size:12px;color:var(--ink-secondary);">${vitalsTxt}</span>
              </div>
            </td>
            <td class="mono-val">${Number(d.total_distance_km || 0).toFixed(1)} km · ${d.completed_sessions} trips</td>
            <td>${escapeHtml(d.top_violation || "None")}</td>
            <td>
              <div class="row-actions">
                <button type="button" class="btn btn-primary btn-inspect" data-inspect-id="${d.driver_id}">Inspect</button>
                <button type="button" class="btn ${inMyFleet ? "btn-danger-soft" : "btn-ghost"} btn-claim"
                  data-claim-id="${d.driver_id}" data-claimed="${inMyFleet ? "1" : "0"}">
                  ${inMyFleet ? "Release" : "Claim"}
                </button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  async function selectEmployerDriver(driverId) {
    state.selectedDriverId = driverId;
    document.querySelectorAll(".fleet-row").forEach((tr) => {
      tr.classList.toggle("selected", Number(tr.dataset.driverId) === driverId);
    });
    const driver = state.drivers.find((d) => d.driver_id === driverId);
    if (!driver) return;

    $("focusDriverTitle").textContent = driver.full_name;
    $("radarDriverName").textContent = `${driver.full_name} vs Fleet Mean`;
    $("openDrawerBtn").disabled = false;

    FleetCharts.renderGaugeRing($("focusSafetyRing"), driver.safety_score, { mode: "score" });
    FleetCharts.renderGaugeRing($("focusIdRing"), driver.identity_match_pct, { suffix: "%", mode: "id" });

    $("focusBpVal").textContent = driver.latest_bp || "--/--";
    $("focusGluVal").textContent = driver.latest_glucose_mgdl ? `${Math.round(driver.latest_glucose_mgdl)} mg/dL` : "-- mg/dL";
    $("focusMedBadge").textContent = driver.medical_status;
    $("focusDistVal").textContent = `${Number(driver.total_distance_km || 0).toFixed(1)} km`;

    // Fetch summary & medical details (cached) for morphing radar + live BPM
    let summary = state.summaryCache.get(driverId);
    let medical = state.medicalCache.get(driverId);
    try {
      const [sRes, mRes] = await Promise.all([
        summary ? Promise.resolve(summary) : apiJson(`/api/employer/drivers/${driverId}/summary`),
        medical ? Promise.resolve(medical) : apiJson(`/api/employer/drivers/${driverId}/medical?limit=12`),
      ]);
      summary = sRes;
      medical = mRes;
      state.summaryCache.set(driverId, summary);
      state.medicalCache.set(driverId, medical);
    } catch {
      // Fallback to directory item values smoothly
    }

    const fleetMeanAxes = [86, 85, 89, 86, 82, 92];
    radarChart.setData(computeRadarAxes(driver, summary), fleetMeanAxes);

    const latestHr = medical && medical.latest_check && medical.latest_check.heart_rate_bpm
      ? medical.latest_check.heart_rate_bpm
      : (driver.medical_status === "HOLD" ? 106 : 72);
    $("focusBpmVal").textContent = `${latestHr} BPM`;
    employerEcg.setVitals(latestHr, driver.medical_status);
  }

  async function toggleClaimDriver(driverId, currentlyClaimed) {
    try {
      await apiJson(`/api/employer/drivers/${driverId}/claim`, {
        method: currentlyClaimed ? "DELETE" : "POST",
      });
      state.summaryCache.delete(driverId);
      showToast(currentlyClaimed ? "Driver released to Open Pool" : "Driver claimed into your fleet");
      await loadEmployerDashboard();
    } catch (err) {
      showToast(err.message || "Unable to update fleet assignment");
    }
  }

  /* --------------------------------------------------------------------------
     Employer Inspection Drawer
     -------------------------------------------------------------------------- */
  async function openInspectionDrawer(driverId) {
    state.drawerDriverId = driverId;
    const driver = state.drivers.find((d) => d.driver_id === driverId);
    if (!driver) return;

    const drawer = $("inspectDrawer");
    drawer.classList.remove("hidden");
    drawer.setAttribute("aria-hidden", "false");
    $("drawerTitle").textContent = `${driver.full_name} · Forensic Audit`;
    $("drawerSubtitle").textContent = `${driver.email} · ${driver.license_number || "No CDL"} · ${driver.completed_sessions} completed drives`;

    const myCompanyId = state.user ? state.user.id : null;
    const inMyFleet = Array.isArray(driver.employers)
      ? driver.employers.some((e) => e.id === myCompanyId)
      : driver.employer_id === myCompanyId;
    const claimBtn = $("drawerClaimBtn");
    claimBtn.textContent = inMyFleet ? "Release from Fleet" : "Claim to Fleet";
    claimBtn.dataset.claimed = inMyFleet ? "1" : "0";

    try {
      const [summary, medical, eventsRes] = await Promise.all([
        apiJson(`/api/employer/drivers/${driverId}/summary`),
        apiJson(`/api/employer/drivers/${driverId}/medical?limit=15`),
        apiJson(`/api/employer/drivers/${driverId}/events?limit=1500`),
      ]);
      state.summaryCache.set(driverId, summary);
      state.medicalCache.set(driverId, medical);
      state.drawerEvents = eventsRes.items || [];

      const sessSel = $("drawerSessionSelect");
      const sessions = summary.completed_sessions || [];
      sessSel.innerHTML = `<option value="ALL">All Completed Sessions (${sessions.length})</option>` +
        sessions.map((s) => `<option value="${s.session_id}">${s.session_id} (${Number(s.safety_score || 0).toFixed(0)} pts)</option>`).join("");

      renderDrawerDetails(summary, medical, state.drawerEvents);
    } catch (err) {
      showToast(`Could not load inspection data: ${err.message}`);
    }
  }

  function renderDrawerDetails(summary, medical, events) {
    drawerPlayer.setEvents(events);
    $("drawerEventCount").textContent = `${events.length} telemetry samples`;

    const counts = summary.behavior_counts || {};
    $("drawerBehaviorBreakdown").innerHTML = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .map(([beh, cnt]) => `<span class="behavior-pill">${escapeHtml(beh)}: <strong>${cnt}</strong></span>`)
      .join("") || `<span class="behavior-pill">No events recorded</span>`;

    const medPill = $("drawerMedStatus");
    medPill.textContent = medical.medical_status;
    medPill.className = `status-pill ${medTierClass(medical.medical_status)}`;

    const checks = medical.recent_checks || [];
    $("drawerMedicalHistory").innerHTML = checks.length
      ? checks.slice(0, 6).map((c) => `
        <div class="timeline-row">
          <div>
            <strong>${c.systolic_bp}/${c.diastolic_bp} mmHg</strong>
            <span style="color:var(--ink-muted);margin-left:8px;">${c.blood_glucose_mgdl ? Math.round(c.blood_glucose_mgdl) + " mg/dL" : "--"} · ${c.heart_rate_bpm || "--"} BPM</span>
          </div>
          <span class="status-pill ${medTierClass(c.clearance_status)}">${c.clearance_status}</span>
        </div>`).join("")
      : `<div class="timeline-row"><span>No pre-shift sensor logs recorded yet.</span></div>`;

    const deductions = summary.score_breakdown || [];
    $("drawerDeductionsList").innerHTML = deductions.length
      ? deductions.map((d) => `
        <div class="timeline-row">
          <div>
            <strong>${escapeHtml(d.violation)}</strong>
            <span style="color:var(--ink-muted);margin-left:8px;">${d.episodes} episodes · ${Math.round(d.duration_sec)}s</span>
          </div>
          <span class="mono-val" style="color:var(--danger);">-${Number(d.score_deduction).toFixed(1)} pts</span>
        </div>`).join("")
      : `<div class="timeline-row"><span>Clean driving record — zero violation deductions.</span></div>`;
  }

  function closeInspectionDrawer() {
    if (drawerPlayer) drawerPlayer.stop();
    const drawer = $("inspectDrawer");
    drawer.classList.add("hidden");
    drawer.setAttribute("aria-hidden", "true");
    state.drawerDriverId = null;
  }

  /* --------------------------------------------------------------------------
     Driver Self-Service Cockpit View
     -------------------------------------------------------------------------- */
  async function loadDriverPortal() {
    const id = state.user.id;
    $("drvHeroName").textContent = `${state.user.full_name} · Cockpit Logbook`;

    try {
      const [trips, medProfile, checks, eventsRes] = await Promise.all([
        apiJson(`/api/sessions/driver/${id}`),
        apiJson(`/api/auth/driver/${id}/medical-profile`),
        apiJson(`/api/auth/driver/${id}/health-checks?limit=10`),
        apiJson(`/api/sessions/driver/${id}/events?limit=1500`),
      ]);
      state.driverTrips = trips || [];
      state.driverEvents = (eventsRes && eventsRes.items) || [];

      const completed = state.driverTrips.filter((t) => t.status === "COMPLETED");
      const scored = completed.filter((t) => t.safety_score !== null && t.safety_score !== undefined);
      const avgSafety = scored.length ? scored.reduce((a, b) => a + Number(b.safety_score), 0) / scored.length : null;
      const idChecked = completed.filter((t) => t.identity_match_pct !== null && t.identity_match_pct !== undefined);
      const avgId = idChecked.length ? idChecked.reduce((a, b) => a + Number(b.identity_match_pct), 0) / idChecked.length : null;
      const totalKm = completed.reduce((a, b) => a + Number(b.distance_km || 0), 0);

      FleetCharts.renderGaugeRing($("drvSafetyRing"), avgSafety, { mode: "score" });
      FleetCharts.renderGaugeRing($("drvIdRing"), avgId, { suffix: "%", mode: "id" });

      $("drvTripCount").textContent = String(completed.length);
      $("drvTotalKm").textContent = `${totalKm.toFixed(1)} km`;

      const latestChk = checks && checks.length ? checks[0] : null;
      const bpStr = latestChk ? `${latestChk.systolic_bp}/${latestChk.diastolic_bp}` : (medProfile.resting_systolic ? `${medProfile.resting_systolic}/${medProfile.resting_diastolic}` : "--/--");
      const gluStr = latestChk && latestChk.blood_glucose_mgdl
        ? `${Math.round(latestChk.blood_glucose_mgdl)} mg/dL`
        : (medProfile.baseline_glucose_mgdl ? `${Math.round(medProfile.baseline_glucose_mgdl)} mg/dL` : "-- mg/dL");
      const bpm = (latestChk && latestChk.heart_rate_bpm) ? latestChk.heart_rate_bpm : 72;

      $("drvLatestBp").textContent = bpStr;
      $("drvLatestGlu").textContent = gluStr;
      $("drvBpmVal").textContent = `${bpm} BPM`;

      const medPill = $("drvMedStatusPill");
      medPill.textContent = medProfile.medical_status;
      medPill.className = `status-pill ${medTierClass(medProfile.medical_status)}`;
      driverEcg.setVitals(bpm, medProfile.medical_status);

      driverPlayer.setEvents(state.driverEvents);

      const tbody = $("drvSessionsBody");
      tbody.innerHTML = state.driverTrips.length
        ? state.driverTrips.slice(0, 10).map((s) => `
          <tr>
            <td class="mono-val">${escapeHtml(s.session_id)}</td>
            <td class="mono-val">${s.safety_score !== null && s.safety_score !== undefined ? `${Number(s.safety_score).toFixed(1)} (${s.grade || "-"})` : "--"}</td>
            <td class="mono-val">${Number(s.distance_km || 0).toFixed(1)} km</td>
            <td class="mono-val">${s.identity_match_pct !== null && s.identity_match_pct !== undefined ? `${Number(s.identity_match_pct).toFixed(1)}%` : "--"}</td>
            <td><span class="status-pill ${s.status === "COMPLETED" ? "ok" : "warn"}">${s.status}</span></td>
          </tr>`).join("")
        : `<tr><td colspan="5" style="text-align:center;color:var(--ink-muted);padding:20px;">No driving sessions recorded yet.</td></tr>`;
    } catch (err) {
      showToast(`Unable to load driver cockpit: ${err.message}`);
    }
  }

  function escapeHtml(raw) {
    return String(raw ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /* --------------------------------------------------------------------------
     Wire UI Events & Boot
     -------------------------------------------------------------------------- */
  function bindEvents() {
    $("tabLoginBtn").addEventListener("click", () => setAuthTab("login"));
    $("tabSignupBtn").addEventListener("click", () => setAuthTab("signup"));

    $("loginForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      await loginWith($("loginEmail").value.trim(), $("loginPassword").value);
    });

    $("signupForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      showAuthError("");
      try {
        const user = await apiJson("/api/auth/employer/signup", {
          method: "POST",
          body: JSON.stringify({
            full_name: $("signupName").value.trim(),
            company_name: $("signupCompany").value.trim(),
            email: $("signupEmail").value.trim(),
            password: $("signupPassword").value,
          }),
        });
        state.user = user;
        localStorage.setItem(STORAGE_KEY, JSON.stringify(user));
        await enterWorkspace();
      } catch (err) {
        showAuthError(err.message || "Employer registration failed.");
      }
    });

    $("demoEmployerBtn").addEventListener("click", () => loginWith("hr@fleetguard.io", "EmployerPass123!"));
    $("demoDriverBtn").addEventListener("click", () => loginWith("marcus.vance@fleetguard.io", "DriverPass123!"));

    $("themeToggleBtn").addEventListener("click", () => {
      applyTheme(state.theme === "dark" ? "light" : "dark");
    });

    $("refreshBtn").addEventListener("click", async () => {
      state.summaryCache.clear();
      state.medicalCache.clear();
      if (state.user && state.user.role === "employer") await loadEmployerDashboard();
      else if (state.user) await loadDriverPortal();
      showToast("Telemetry synchronized");
    });

    $("logoutBtn").addEventListener("click", signOut);

    document.querySelectorAll(".scope-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        document.querySelectorAll(".scope-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.scope = btn.dataset.scope;
        await loadEmployerDashboard();
      });
    });

    let searchTimer = null;
    $("searchDriverInput").addEventListener("input", (e) => {
      state.search = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadEmployerDashboard, 200);
    });

    $("minScoreFilter").addEventListener("change", async (e) => {
      state.minScore = Number(e.target.value || 0);
      await loadEmployerDashboard();
    });

    $("fleetTableBody").addEventListener("click", async (e) => {
      const inspectBtn = e.target.closest("[data-inspect-id]");
      if (inspectBtn) {
        e.stopPropagation();
        await openInspectionDrawer(Number(inspectBtn.dataset.inspectId));
        return;
      }
      const claimBtn = e.target.closest("[data-claim-id]");
      if (claimBtn) {
        e.stopPropagation();
        await toggleClaimDriver(Number(claimBtn.dataset.claimId), claimBtn.dataset.claimed === "1");
        return;
      }
      const row = e.target.closest(".fleet-row");
      if (row) {
        await selectEmployerDriver(Number(row.dataset.driverId));
      }
    });

    $("openDrawerBtn").addEventListener("click", async () => {
      if (state.selectedDriverId) await openInspectionDrawer(state.selectedDriverId);
    });

    $("closeDrawerBtn").addEventListener("click", closeInspectionDrawer);
    $("drawerBackdrop").addEventListener("click", closeInspectionDrawer);

    $("drawerClaimBtn").addEventListener("click", async () => {
      if (!state.drawerDriverId) return;
      const claimed = $("drawerClaimBtn").dataset.claimed === "1";
      await toggleClaimDriver(state.drawerDriverId, claimed);
      const nowClaimed = !claimed;
      $("drawerClaimBtn").dataset.claimed = nowClaimed ? "1" : "0";
      $("drawerClaimBtn").textContent = nowClaimed ? "Release from Fleet" : "Claim to Fleet";
    });

    $("drawerSessionSelect").addEventListener("change", (e) => {
      const val = e.target.value;
      const filtered = val === "ALL"
        ? state.drawerEvents
        : state.drawerEvents.filter((ev) => ev.session_id === val);
      drawerPlayer.setEvents(filtered);
      $("drawerEventCount").textContent = `${filtered.length} telemetry samples`;
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("inspectDrawer").classList.contains("hidden")) {
        closeInspectionDrawer();
      }
    });
  }

  async function boot() {
    ambientBg = new FleetCharts.AmbientTelemetryCanvas($("ambientCanvas"));
    radarChart = new FleetCharts.MorphingRadarChart($("radarCanvas"), $("radarReadout"));
    employerEcg = new FleetCharts.LiveEcgCanvas($("employerEcgCanvas"));
    driverEcg = new FleetCharts.LiveEcgCanvas($("driverEcgCanvas"));
    drawerPlayer = new FleetCharts.RouteReplayPlayer({
      routeCanvas: $("drawerRouteCanvas"),
      earCanvas: $("drawerEarCanvas"),
      scrubberEl: $("drawerRouteScrubber"),
      telemetryEl: $("drawerReplayTelemetry"),
      playBtn: $("drawerPlayBtn"),
      speedBtn: $("drawerSpeedBtn"),
    });
    driverPlayer = new FleetCharts.RouteReplayPlayer({
      routeCanvas: $("drvRouteCanvas"),
      earCanvas: $("drvEarCanvas"),
      scrubberEl: $("drvRouteScrubber"),
      telemetryEl: $("drvReplayTelemetry"),
      playBtn: $("drvPlayBtn"),
      speedBtn: $("drvSpeedBtn"),
    });

    initSpotlightCards();
    bindEvents();
    applyTheme(localStorage.getItem(THEME_KEY) || "dark");

    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed && parsed.id && parsed.role) {
          // Verify session user still exists on active DB
          const fresh = await apiJson(`/api/auth/users/${parsed.id}`);
          state.user = fresh;
          await enterWorkspace();
          return;
        }
      }
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
