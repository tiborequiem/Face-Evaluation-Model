# UX Simplification & Live Violation HUD Refactor Plan

## Target: 4 Tabs (from 6)
1. **Live Monitor** — Real-time driver HUD with explicit violation banner
2. **Overview** — Executive KPIs + 3 visuals max
3. **Session Inspector** — Per-session deep dive (Gantt + EAR + Event Log + Head Pose)
4. **Analytics & Validation** — Sub-tabbed: Drowsiness/Unsafe, Confidence, Model Evaluation

## Files to Modify

### 1. `app.R` — Main Entry Point
- Replace 6 tabs with 4 tabs in sidebar
- Remove duplicate LIVE MONITOR button from top-right
- Keep compact live status pill (● LIVE / ○ IDLE)
- Collapse DATASET & FILTERS accordion by default (open = FALSE)
- Update nav_panel_hidden IDs and PAGE_META in dms_motion.js

### 2. `R/mod_live.R` — Complete Rewrite
- Primary Violation Banner (full-width hero card) with behavior→violation mapping
- 2-column layout: Rolling 60s EAR Trace (left, 7 cols) + Recent Violations Feed (right, 5 cols)
- Clean EAR trace: black line, dashed red threshold, red shaded alert zones (NO multi-colored scatter)
- Start/Pause polling toggle + poll interval in card header

### 3. `R/mod_overview.R` — Simplify
- 4 KPI Cards (remove 5th): Safety Score, Safe Driving %, Total Alerts, Top Violation
- Fix `<U+2014>` Unicode bug → use proper em-dash "—" or ASCII "-"
- Middle row (2 cards): Behavior Breakdown (horizontal bar with labels) + Session Comparison (stacked bar with Raw/Normalized toggle)
- Bottom row: Tabbed card via `bslib::navset_card_underline()`
  - Sub-tab 1: Temporal Heatmap (EXCLUDE Normal from heatmap)
  - Sub-tab 2: Session Leaderboard (DT table)

### 4. `R/mod_session.R` — Rename to Session Inspector & Clean Up
- Top bar: Session dropdown + EAR threshold + inline session summary
- Main stack (2 cards): Behavior Timeline (Gantt) + EAR Telemetry (monochrome #111111 line, dashed #DC2626 threshold, soft #FEE2E2 alert bands — NO scatter dots)
- Bottom card with tabs: Event Log (DT, with Violations Only toggle) + Head Pose Breakdown (monochrome palette: #111111, #52524E, #82827C, #A8A8A2)

### 5. `R/mod_analytics.R` — NEW: Consolidated Analytics & Validation
- Sub-tab 1 (Drowsiness & Unsafe Actions): 
  - Left: Drowsiness & Distraction per Session (toggle: Episode Count | Total Duration | Duration Histogram)
  - Right: Unsafe Actions grouped bar chart per session
- Sub-tab 2 (Confidence Analysis):
  - Full-width Confidence Distribution (Violin + Boxplot) by Behavior with dashed reference line at sidebar confidence slider + summary stats table
- Sub-tab 3 (Model Evaluation):
  - Uploader for labeled CSV (auto-loads data/labeled_eval.csv)
  - 4 KPI cards (Accuracy, Macro Precision, Macro Recall, Macro F1)
  - Confusion Matrix Heatmap + Per-Class Precision/Recall/F1 side by side
  - Collapsible Top Misclassifications Table

### 6. Remove `R/mod_behaviors.R` and `R/mod_patterns.R` — Merged into mod_analytics.R

### 7. `R/mod_eval.R` — Merge into mod_analytics.R (Sub-tab 3)

### 8. `www/custom.css` — Add styles for:
- Primary Violation Banner (hero card with left accent border)
- Live status pill (● LIVE / ○ IDLE)
- Tabbed card underlines
- Monochrome head pose palette

### 9. `www/dms_motion.js` — Update PAGE_META for 4 tabs, add handlers for new toggles

### 10. Global Fixes
- Fix all `<U+XXXX>` string escaping issues
- Ensure `config(displayModeBar = "hover", displaylogo = FALSE)` on all plotly charts

## Implementation Order
1. Create mod_analytics.R (new consolidated module)
2. Update mod_live.R (complete rewrite)
3. Update mod_overview.R (simplify)
4. Update mod_session.R (clean up, rename to Session Inspector)
5. Update app.R (4 tabs, sidebar, topbar)
6. Update custom.css
7. Update dms_motion.js
7. Test and verify