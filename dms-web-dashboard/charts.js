/* ============================================================================
   FleetGuard Animation & Telemetry Canvas Engine
   High-DPI (devicePixelRatio) responsive 60fps Canvas & SVG visualizations
   ============================================================================ */

(function (global) {
  "use strict";

  const prefersReducedMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function themeTokens() {
    const cs = getComputedStyle(document.documentElement);
    const get = (k, fallback) => cs.getPropertyValue(k).trim() || fallback;
    return {
      dark: document.documentElement.getAttribute("data-theme") !== "light",
      bgSurface: get("--bg-surface-solid", "#101829"),
      bgSubtle: get("--bg-subtle", "rgba(29, 43, 70, 0.62)"),
      inkPrimary: get("--ink-primary", "#f1f5f9"),
      inkSecondary: get("--ink-secondary", "#c2d1e8"),
      inkMuted: get("--ink-muted", "#93a7c7"),
      accent: get("--accent", "#38bdf8"),
      ok: get("--ok", "#34d399"),
      warn: get("--warn", "#fbbf24"),
      danger: get("--danger", "#f87171"),
      border: get("--border-subtle", "rgba(148, 174, 218, 0.16)"),
    };
  }

  function setupCanvas(canvas, logicalW, logicalH) {
    if (!canvas) return null;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(logicalW || rect.width || 300, 120);
    const h = Math.max(logicalH || rect.height || 160, 80);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  /* --------------------------------------------------------------------------
     1. Count-Up Numeric Animator
     -------------------------------------------------------------------------- */
  function animateNumber(el, targetValue, options = {}) {
    if (!el) return;
    const { decimals = 1, suffix = "", duration = 620 } = options;
    const end = Number(targetValue);
    if (!Number.isFinite(end)) {
      el.textContent = `--${suffix}`;
      return;
    }
    if (prefersReducedMotion()) {
      el.textContent = `${end.toFixed(decimals)}${suffix}`;
      return;
    }
    const start = Number(el.dataset.numVal || 0);
    el.dataset.numVal = String(end);
    const t0 = performance.now();
    function step(now) {
      const u = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - u, 4);
      const cur = start + (end - start) * eased;
      el.textContent = `${cur.toFixed(decimals)}${suffix}`;
      if (u < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  /* --------------------------------------------------------------------------
     2. SVG Animated Circular Gauge Ring + Sparkline
     -------------------------------------------------------------------------- */
  function renderGaugeRing(host, value, { max = 100, suffix = "", mode = "score" } = {}) {
    if (!host) return;
    const num = Number(value);
    const hasVal = value !== null && value !== undefined && Number.isFinite(num);
    const ratio = hasVal ? Math.max(0, Math.min(1, num / max)) : 0;
    const tokens = themeTokens();

    let strokeCol = tokens.inkMuted;
    if (hasVal) {
      if (mode === "id") {
        strokeCol = num >= 90 ? tokens.ok : num >= 75 ? tokens.warn : tokens.danger;
      } else {
        strokeCol = num >= 90 ? tokens.ok : num >= 75 ? tokens.accent : num >= 60 ? tokens.warn : tokens.danger;
      }
    }

    const r = 40;
    const circ = 2 * Math.PI * r;
    const offset = circ * (1 - ratio);
    const label = hasVal ? `${Math.round(num)}${suffix}` : "--";

    host.innerHTML = `
      <svg viewBox="0 0 98 98" width="98" height="98" aria-label="${label}">
        <circle cx="49" cy="49" r="${r}" fill="none" stroke="var(--border-subtle)" stroke-width="7.5" />
        <circle
          cx="49" cy="49" r="${r}" fill="none"
          stroke="${strokeCol}" stroke-width="7.5" stroke-linecap="round"
          stroke-dasharray="${circ.toFixed(2)}"
          stroke-dashoffset="${circ.toFixed(2)}"
          transform="rotate(-90 49 49)"
          style="transition: stroke-dashoffset 680ms cubic-bezier(0.16, 1, 0.3, 1), stroke 240ms ease;"
        />
        <text x="49" y="55" text-anchor="middle" fill="var(--ink-primary)"
          font-family="'IBM Plex Mono', monospace" font-size="19" font-weight="700">${label}</text>
      </svg>
    `;
    const fgCircle = host.querySelectorAll("circle")[1];
    if (fgCircle) {
      if (prefersReducedMotion()) {
        fgCircle.style.strokeDashoffset = offset.toFixed(2);
      } else {
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            fgCircle.style.strokeDashoffset = offset.toFixed(2);
          });
        });
      }
    }
  }

  function renderSparkline(host, values, colorHex) {
    if (!host) return;
    const vals = (values && values.length >= 2) ? values : [60, 72, 68, 84, 88, 92];
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = Math.max(1e-3, max - min);
    const w = 96;
    const h = 36;
    const pts = vals.map((v, i) => {
      const x = (i / (vals.length - 1)) * (w - 8) + 4;
      const y = h - 5 - ((v - min) / span) * (h - 10);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const d = `M ${pts.join(" L ")}`;
    const tokens = themeTokens();
    const col = colorHex || tokens.accent;

    host.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">
        <path d="${d}" fill="none" stroke="${col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"
          pathLength="100" stroke-dasharray="100" stroke-dashoffset="100"
          style="transition: stroke-dashoffset 820ms cubic-bezier(0.16, 1, 0.3, 1);" />
      </svg>
    `;
    const path = host.querySelector("path");
    if (path) {
      if (prefersReducedMotion()) {
        path.style.strokeDashoffset = "0";
      } else {
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            path.style.strokeDashoffset = "0";
          });
        });
      }
    }
  }

  /* --------------------------------------------------------------------------
     3. Ambient Radar Grid Backdrop Canvas
     -------------------------------------------------------------------------- */
  class AmbientTelemetryCanvas {
    constructor(canvas) {
      this.canvas = canvas;
      this.phase = 0;
      this.rafId = null;
      this.nodes = Array.from({ length: 28 }, (_, i) => ({
        x: ((i * 73) % 100) / 100,
        y: ((i * 41) % 100) / 100,
        r: 1.4 + (i % 3) * 0.7,
        vx: ((i % 2 === 0 ? 1 : -1) * (0.00018 + (i % 4) * 0.00005)),
        vy: ((i % 3 === 0 ? 1 : -1) * (0.00012 + (i % 3) * 0.00005)),
      }));
      window.addEventListener("resize", () => this.drawFrame());
      this.start();
    }

    start() {
      if (this.rafId) return;
      const tick = () => {
        this.phase = (this.phase + 0.006) % (Math.PI * 2);
        this.drawFrame();
        if (!prefersReducedMotion()) {
          this.rafId = requestAnimationFrame(tick);
        } else {
          this.rafId = null;
        }
      };
      this.rafId = requestAnimationFrame(tick);
    }

    drawFrame() {
      if (!this.canvas) return;
      const w = window.innerWidth;
      const h = window.innerHeight;
      const setup = setupCanvas(this.canvas, w, h);
      if (!setup) return;
      const { ctx } = setup;
      const tokens = themeTokens();
      ctx.clearRect(0, 0, w, h);

      // Subtle automotive grid dots
      ctx.fillStyle = tokens.dark ? "rgba(56, 189, 248, 0.09)" : "rgba(3, 105, 161, 0.08)";
      const step = 48;
      for (let x = 24; x < w; x += step) {
        for (let y = 24; y < h; y += step) {
          ctx.fillRect(x, y, 1.5, 1.5);
        }
      }

      // Drifting telemetry constellation nodes + hairline links
      for (const n of this.nodes) {
        if (!prefersReducedMotion()) {
          n.x = (n.x + n.vx + 1) % 1;
          n.y = (n.y + n.vy + 1) % 1;
        }
      }

      ctx.lineWidth = 1;
      for (let i = 0; i < this.nodes.length; i++) {
        const a = this.nodes[i];
        const ax = a.x * w;
        const ay = a.y * h;
        for (let j = i + 1; j < this.nodes.length; j++) {
          const b = this.nodes[j];
          const bx = b.x * w;
          const by = b.y * h;
          const dist = Math.hypot(ax - bx, ay - by);
          if (dist < 170) {
            const alpha = (1 - dist / 170) * (tokens.dark ? 0.14 : 0.09);
            ctx.strokeStyle = tokens.dark
              ? `rgba(56, 189, 248, ${alpha.toFixed(3)})`
              : `rgba(3, 105, 161, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.moveTo(ax, ay);
            ctx.lineTo(bx, by);
            ctx.stroke();
          }
        }
        ctx.fillStyle = tokens.dark ? "rgba(56, 189, 248, 0.35)" : "rgba(3, 105, 161, 0.25)";
        ctx.beginPath();
        ctx.arc(ax, ay, a.r, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  /* --------------------------------------------------------------------------
     4. Smooth Morphing 6-Axis Safety Radar Canvas
     -------------------------------------------------------------------------- */
  class MorphingRadarChart {
    constructor(canvas, readoutHost) {
      this.canvas = canvas;
      this.readoutHost = readoutHost;
      this.labels = [
        "Focus",
        "Vigilance",
        "Hands-Free",
        "Head Posture",
        "Med Fit",
        "ID Liveness",
      ];
      this.current = [80, 80, 80, 80, 80, 80];
      this.target = [80, 80, 80, 80, 80, 80];
      this.fleetAvg = [85, 84, 88, 86, 82, 92];
      this.animating = false;
    }

    setData(driverAxes, fleetAxes) {
      this.target = (driverAxes || [75, 75, 75, 75, 75, 75]).map((v) => Math.max(0, Math.min(100, Number(v) || 0)));
      if (fleetAxes && fleetAxes.length === 6) {
        this.fleetAvg = fleetAxes.map((v) => Math.max(0, Math.min(100, Number(v) || 0)));
      }
      this._renderReadout();
      if (prefersReducedMotion()) {
        this.current = [...this.target];
        this.draw();
        return;
      }
      if (!this.animating) {
        this.animating = true;
        const step = () => {
          let moving = false;
          for (let i = 0; i < 6; i++) {
            const diff = this.target[i] - this.current[i];
            if (Math.abs(diff) > 0.25) {
              this.current[i] += diff * 0.16;
              moving = true;
            } else {
              this.current[i] = this.target[i];
            }
          }
          this.draw();
          if (moving) {
            requestAnimationFrame(step);
          } else {
            this.animating = false;
          }
        };
        requestAnimationFrame(step);
      }
    }

    _renderReadout() {
      if (!this.readoutHost) return;
      this.readoutHost.innerHTML = this.labels
        .map(
          (lbl, idx) => `
          <div class="radar-axis-row">
            <span class="radar-axis-name">${lbl}</span>
            <span class="radar-axis-score">${Math.round(this.target[idx])}%</span>
          </div>`
        )
        .join("");
    }

    draw() {
      const setup = setupCanvas(this.canvas, 440, 330);
      if (!setup) return;
      const { ctx, w, h } = setup;
      const tokens = themeTokens();
      ctx.clearRect(0, 0, w, h);

      const cx = w * 0.5;
      const cy = h * 0.5;
      const radius = Math.min(w, h) * 0.34;
      const n = 6;

      const ptAt = (idx, pct) => {
        const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / n;
        const r = (pct / 100) * radius;
        return [cx + Math.cos(ang) * r, cy + Math.sin(ang) * r];
      };

      // Concentric web rings (25, 50, 75, 100)
      [25, 50, 75, 100].forEach((lvl) => {
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          const [px, py] = ptAt(i, lvl);
          if (i === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }
        ctx.closePath();
        ctx.strokeStyle = tokens.border;
        ctx.lineWidth = lvl === 100 ? 1.4 : 1;
        ctx.stroke();
      });

      // Radial spokes + 12px high-contrast labels
      ctx.font = "600 12px 'IBM Plex Sans', sans-serif";
      ctx.textBaseline = "middle";
      for (let i = 0; i < n; i++) {
        const [ex, ey] = ptAt(i, 100);
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(ex, ey);
        ctx.strokeStyle = tokens.border;
        ctx.stroke();

        const ang = -Math.PI / 2 + (i * 2 * Math.PI) / n;
        const lx = cx + Math.cos(ang) * (radius + 24);
        const ly = cy + Math.sin(ang) * (radius + 20);
        ctx.fillStyle = tokens.inkSecondary;
        ctx.textAlign = Math.cos(ang) > 0.25 ? "left" : Math.cos(ang) < -0.25 ? "right" : "center";
        ctx.fillText(this.labels[i], lx, ly);
      }

      // Fleet average dashed polygon
      ctx.save();
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const [px, py] = ptAt(i, this.fleetAvg[i]);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = tokens.inkMuted;
      ctx.lineWidth = 1.6;
      ctx.stroke();
      ctx.restore();

      // Selected driver morphing polygon
      ctx.beginPath();
      const verts = [];
      for (let i = 0; i < n; i++) {
        const pt = ptAt(i, this.current[i]);
        verts.push(pt);
        if (i === 0) ctx.moveTo(pt[0], pt[1]);
        else ctx.lineTo(pt[0], pt[1]);
      }
      ctx.closePath();
      ctx.fillStyle = tokens.dark ? "rgba(56, 189, 248, 0.22)" : "rgba(3, 105, 161, 0.16)";
      ctx.fill();
      ctx.strokeStyle = tokens.accent;
      ctx.lineWidth = 2.4;
      ctx.stroke();

      // Glowing vertices
      for (const [vx, vy] of verts) {
        ctx.beginPath();
        ctx.arc(vx, vy, 4.2, 0, Math.PI * 2);
        ctx.fillStyle = tokens.accent;
        ctx.fill();
        ctx.strokeStyle = tokens.bgSurface;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }
  }

  /* --------------------------------------------------------------------------
     5. 60fps Live ECG Waveform Canvas
     -------------------------------------------------------------------------- */
  class LiveEcgCanvas {
    constructor(canvas) {
      this.canvas = canvas;
      this.bpm = 72;
      this.tier = "FIT"; // FIT | CAUTION | HOLD | EXPIRED | UNRECORDED
      this.samples = new Array(150).fill(0);
      this.phase = 0;
      this.lastTs = performance.now();
      this.rafId = null;
      this.start();
    }

    setVitals(bpm, tier) {
      this.bpm = Math.max(42, Math.min(185, Number(bpm) || 72));
      this.tier = String(tier || "FIT").toUpperCase();
      if (prefersReducedMotion()) {
        this._seedStatic();
        this.draw();
      }
    }

    _pqrst(u) {
      const g = (x, mu, s) => {
        const d = (x - mu) / s;
        return Math.exp(-0.5 * d * d);
      };
      return (
        0.16 * g(u, 0.16, 0.032) -
        0.18 * g(u, 0.28, 0.012) +
        1.0 * g(u, 0.31, 0.011) -
        0.32 * g(u, 0.34, 0.013) +
        0.28 * g(u, 0.56, 0.048)
      );
    }

    _seedStatic() {
      for (let i = 0; i < this.samples.length; i++) {
        this.samples[i] = this._pqrst((i * 0.025) % 1);
      }
    }

    start() {
      if (prefersReducedMotion()) {
        this._seedStatic();
        this.draw();
        return;
      }
      if (this.rafId) return;
      const tick = (now) => {
        const dt = Math.min(0.05, (now - this.lastTs) / 1000);
        this.lastTs = now;
        this.phase = (this.phase + (this.bpm / 60) * dt) % 1;
        this.samples.push(this._pqrst(this.phase));
        if (this.samples.length > 150) this.samples.shift();
        this.draw();
        this.rafId = requestAnimationFrame(tick);
      };
      this.rafId = requestAnimationFrame(tick);
    }

    draw() {
      const setup = setupCanvas(this.canvas, 560, 104);
      if (!setup) return;
      const { ctx, w, h } = setup;
      const tokens = themeTokens();

      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = tokens.dark ? "#09101d" : "#eef4fa";
      ctx.fillRect(0, 0, w, h);

      // Subtle clinical grid lines
      ctx.strokeStyle = tokens.dark ? "rgba(148, 174, 218, 0.09)" : "rgba(15, 23, 42, 0.07)";
      ctx.lineWidth = 1;
      for (let gx = 24; gx < w; gx += 28) {
        ctx.beginPath();
        ctx.moveTo(gx, 0);
        ctx.lineTo(gx, h);
        ctx.stroke();
      }
      const midY = h * 0.56;
      ctx.beginPath();
      ctx.moveTo(0, midY);
      ctx.lineTo(w, midY);
      ctx.stroke();

      let traceCol = tokens.ok;
      if (this.tier === "HOLD" || this.tier === "EXPIRED") traceCol = tokens.danger;
      else if (this.tier === "CAUTION" || this.tier === "UNRECORDED") traceCol = tokens.warn;

      const amp = h * 0.44;
      const padX = 10;
      const usableW = w - padX * 2;
      const n = this.samples.length;

      const grad = ctx.createLinearGradient(padX, 0, w - padX, 0);
      grad.addColorStop(0, "rgba(0,0,0,0)");
      grad.addColorStop(0.35, traceCol);
      grad.addColorStop(1, traceCol);

      ctx.beginPath();
      let lastX = padX;
      let lastY = midY;
      for (let i = 0; i < n; i++) {
        const x = padX + (i / (n - 1)) * usableW;
        const y = Math.max(8, Math.min(h - 8, midY - this.samples[i] * amp));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        lastX = x;
        lastY = y;
      }

      ctx.save();
      ctx.shadowColor = traceCol;
      ctx.shadowBlur = 10;
      ctx.strokeStyle = grad;
      ctx.lineWidth = 2.4;
      ctx.lineJoin = "round";
      ctx.stroke();
      ctx.restore();

      // Phosphor beam head
      ctx.beginPath();
      ctx.arc(lastX, lastY, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = traceCol;
      ctx.fill();
    }
  }

  /* --------------------------------------------------------------------------
     6. Animated GPS Route Replayer + Companion EAR Timeline Canvas
     -------------------------------------------------------------------------- */
  class RouteReplayPlayer {
    constructor({ routeCanvas, earCanvas, scrubberEl, telemetryEl, playBtn, speedBtn }) {
      this.routeCanvas = routeCanvas;
      this.earCanvas = earCanvas;
      this.scrubberEl = scrubberEl;
      this.telemetryEl = telemetryEl;
      this.playBtn = playBtn;
      this.speedBtn = speedBtn;

      this.events = [];
      this.gpsPoints = [];
      this.cursor = 0;
      this.playing = false;
      this.speedMul = 2;
      this.lastTick = performance.now();
      this.rafId = null;

      this._bindControls();
    }

    _bindControls() {
      if (this.playBtn) {
        this.playBtn.addEventListener("click", () => this.togglePlay());
      }
      if (this.speedBtn) {
        this.speedBtn.addEventListener("click", () => {
          const order = [1, 2, 4];
          this.speedMul = order[(order.indexOf(this.speedMul) + 1) % order.length];
          this.speedBtn.textContent = `${this.speedMul}x`;
        });
      }
      if (this.scrubberEl) {
        this.scrubberEl.addEventListener("input", () => {
          if (!this.events.length) return;
          const pct = Number(this.scrubberEl.value || 0) / 100;
          this.cursor = Math.min(this.events.length - 1, Math.floor(pct * (this.events.length - 1)));
          this.drawAll();
        });
      }
    }

    setEvents(events) {
      this.stop();
      this.events = Array.isArray(events) ? events : [];
      this.gpsPoints = this.events.filter(
        (e) => Number.isFinite(Number(e.latitude)) && Number.isFinite(Number(e.longitude))
      );
      this.cursor = this.events.length ? 0 : 0;
      if (this.scrubberEl) this.scrubberEl.value = "0";
      this.drawAll();
    }

    togglePlay() {
      if (!this.events.length) return;
      if (this.playing) {
        this.stop();
      } else {
        if (this.cursor >= this.events.length - 1) this.cursor = 0;
        this.playing = true;
        if (this.playBtn) this.playBtn.textContent = "Pause";
        this.lastTick = performance.now();
        const step = (now) => {
          if (!this.playing) return;
          const dt = (now - this.lastTick) / 1000;
          this.lastTick = now;
          this.cursor += dt * 4.5 * this.speedMul;
          if (this.cursor >= this.events.length - 1) {
            this.cursor = this.events.length - 1;
            this.drawAll();
            this.stop();
            return;
          }
          if (this.scrubberEl && this.events.length > 1) {
            this.scrubberEl.value = String(Math.round((this.cursor / (this.events.length - 1)) * 100));
          }
          this.drawAll();
          this.rafId = requestAnimationFrame(step);
        };
        this.rafId = requestAnimationFrame(step);
      }
    }

    stop() {
      this.playing = false;
      if (this.rafId) {
        cancelAnimationFrame(this.rafId);
        this.rafId = null;
      }
      if (this.playBtn) this.playBtn.textContent = "Play";
    }

    drawAll() {
      this._drawRoute();
      this._drawEar();
      this._updateReadout();
    }

    _updateReadout() {
      if (!this.telemetryEl) return;
      if (!this.events.length) {
        this.telemetryEl.textContent = "No telemetry events recorded";
        return;
      }
      const ev = this.events[Math.min(this.events.length - 1, Math.floor(this.cursor))];
      const spd = Number.isFinite(Number(ev.speed_kmh)) ? `${Number(ev.speed_kmh).toFixed(1)} km/h` : "-- km/h";
      const beh = ev.behavior || "Normal";
      this.telemetryEl.textContent = `${spd} · ${beh}`;
    }

    _drawRoute() {
      const setup = setupCanvas(this.routeCanvas, 560, 255);
      if (!setup) return;
      const { ctx, w, h } = setup;
      const tokens = themeTokens();
      ctx.clearRect(0, 0, w, h);

      ctx.fillStyle = tokens.dark ? "#09101d" : "#eef4fa";
      ctx.fillRect(0, 0, w, h);

      // Subtle coordinate grid
      ctx.strokeStyle = tokens.dark ? "rgba(148, 174, 218, 0.08)" : "rgba(15, 23, 42, 0.06)";
      ctx.lineWidth = 1;
      for (let x = 40; x < w; x += 48) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      }
      for (let y = 32; y < h; y += 44) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }

      if (this.gpsPoints.length < 2) {
        ctx.fillStyle = tokens.inkSecondary;
        ctx.font = "600 13px 'IBM Plex Sans', sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("No GPS path coordinates available for this selection", w / 2, h / 2);
        return;
      }

      const lats = this.gpsPoints.map((p) => Number(p.latitude));
      const lons = this.gpsPoints.map((p) => Number(p.longitude));
      const minLat = Math.min(...lats);
      const maxLat = Math.max(...lats);
      const minLon = Math.min(...lons);
      const maxLon = Math.max(...lons);
      const spanLat = Math.max(0.0005, maxLat - minLat);
      const spanLon = Math.max(0.0005, maxLon - minLon);

      const pad = 28;
      const project = (pt) => {
        const x = pad + ((Number(pt.longitude) - minLon) / spanLon) * (w - pad * 2);
        const y = h - pad - ((Number(pt.latitude) - minLat) / spanLat) * (h - pad * 2);
        return [x, y];
      };

      // Ghost route path
      ctx.beginPath();
      this.gpsPoints.forEach((p, idx) => {
        const [x, y] = project(p);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = tokens.dark ? "rgba(148, 174, 218, 0.28)" : "rgba(15, 23, 42, 0.20)";
      ctx.lineWidth = 3;
      ctx.lineJoin = "round";
      ctx.stroke();

      // Active traversed route up to scrubber ratio
      const ratio = this.events.length > 1 ? this.cursor / (this.events.length - 1) : 1;
      const gpsIdx = Math.min(this.gpsPoints.length - 1, Math.floor(ratio * (this.gpsPoints.length - 1)));

      for (let i = 1; i <= gpsIdx; i++) {
        const prev = project(this.gpsPoints[i - 1]);
        const cur = project(this.gpsPoints[i]);
        const isAlert = Boolean(this.gpsPoints[i].alert);
        ctx.beginPath();
        ctx.moveTo(prev[0], prev[1]);
        ctx.lineTo(cur[0], cur[1]);
        ctx.strokeStyle = isAlert ? tokens.danger : tokens.accent;
        ctx.lineWidth = isAlert ? 4 : 3.2;
        ctx.stroke();
      }

      // Incident pin markers
      for (let i = 0; i < this.gpsPoints.length; i++) {
        const pt = this.gpsPoints[i];
        if (!pt.alert) continue;
        const [ax, ay] = project(pt);
        ctx.beginPath();
        ctx.arc(ax, ay, 4, 0, Math.PI * 2);
        ctx.fillStyle = tokens.danger;
        ctx.fill();
      }

      // Moving vehicle marker with radar pulse
      const [vx, vy] = project(this.gpsPoints[gpsIdx]);
      ctx.beginPath();
      ctx.arc(vx, vy, 12, 0, Math.PI * 2);
      ctx.fillStyle = tokens.dark ? "rgba(56, 189, 248, 0.25)" : "rgba(3, 105, 161, 0.22)";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(vx, vy, 5.8, 0, Math.PI * 2);
      ctx.fillStyle = tokens.ok;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.8;
      ctx.stroke();
    }

    _drawEar() {
      const setup = setupCanvas(this.earCanvas, 560, 200);
      if (!setup) return;
      const { ctx, w, h } = setup;
      const tokens = themeTokens();
      ctx.clearRect(0, 0, w, h);

      ctx.fillStyle = tokens.dark ? "#09101d" : "#eef4fa";
      ctx.fillRect(0, 0, w, h);

      const earEvents = this.events.slice(-140);
      if (!earEvents.length) {
        ctx.fillStyle = tokens.inkSecondary;
        ctx.font = "600 13px 'IBM Plex Sans', sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("No EAR telemetry recorded yet", w / 2, h / 2);
        return;
      }

      const padL = 42;
      const padR = 14;
      const padT = 18;
      const padB = 26;
      const usableW = w - padL - padR;
      const usableH = h - padT - padB;

      const yForEar = (v) => padT + (1 - Math.max(0.05, Math.min(0.45, v) - 0.05) / 0.40) * usableH;

      // Drowsy threshold dashed line (EAR 0.21)
      const thY = yForEar(0.21);
      ctx.save();
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = tokens.danger;
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(padL, thY);
      ctx.lineTo(w - padR, thY);
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = tokens.inkMuted;
      ctx.font = "600 12px 'IBM Plex Mono', monospace";
      ctx.textAlign = "right";
      ctx.fillText("0.40", padL - 6, padT + 6);
      ctx.fillText("0.21", padL - 6, thY + 4);

      // Alert background bars
      earEvents.forEach((ev, idx) => {
        if (!ev.alert) return;
        const x = padL + (idx / Math.max(1, earEvents.length - 1)) * usableW;
        ctx.fillStyle = tokens.dark ? "rgba(248, 113, 113, 0.18)" : "rgba(185, 28, 28, 0.12)";
        ctx.fillRect(x - 2, padT, 4, usableH);
      });

      // EAR polyline
      ctx.beginPath();
      let started = false;
      earEvents.forEach((ev, idx) => {
        if (ev.ear === null || ev.ear === undefined) return;
        const x = padL + (idx / Math.max(1, earEvents.length - 1)) * usableW;
        const y = yForEar(Number(ev.ear));
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      });
      ctx.strokeStyle = tokens.accent;
      ctx.lineWidth = 2.2;
      ctx.lineJoin = "round";
      ctx.stroke();

      // Current replay vertical indicator
      if (this.events.length > 1) {
        const globalOffset = Math.max(0, this.events.length - earEvents.length);
        const rel = this.cursor - globalOffset;
        if (rel >= 0 && rel < earEvents.length) {
          const cx = padL + (rel / Math.max(1, earEvents.length - 1)) * usableW;
          ctx.strokeStyle = tokens.ok;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(cx, padT);
          ctx.lineTo(cx, padT + usableH);
          ctx.stroke();
        }
      }
    }
  }

  global.FleetCharts = {
    animateNumber,
    renderGaugeRing,
    renderSparkline,
    AmbientTelemetryCanvas,
    MorphingRadarChart,
    LiveEcgCanvas,
    RouteReplayPlayer,
  };
})(window);
