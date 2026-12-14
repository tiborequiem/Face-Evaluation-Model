# Pure-R Executive Driver Safety Dossier PDF Generator (grDevices::pdf + grid + ggplot2)

draw_dossier_table <- function(df, title, x0, y_top, col_widths, row_h = 0.028) {
  grid::grid.text(
    title, x = x0, y = y_top, just = c("left", "top"),
    gp = grid::gpar(fontsize = 10, fontface = "bold", col = "#111111")
  )
  y <- y_top - 0.026
  if (nrow(df) == 0) {
    grid::grid.text("No records available.", x = x0, y = y, just = c("left", "top"),
                    gp = grid::gpar(fontsize = 8.5, col = "#52524E"))
    return(y - row_h)
  }

  xs <- c(x0, x0 + cumsum(col_widths[-length(col_widths)]))
  total_w <- sum(col_widths)
  headers <- names(df)

  grid::grid.rect(x = x0, y = y, width = total_w, height = row_h, just = c("left", "top"),
                  gp = grid::gpar(fill = "#111111", col = NA))
  for (j in seq_along(headers)) {
    grid::grid.text(headers[j], x = xs[j] + 0.006, y = y - row_h / 2, just = c("left", "center"),
                    gp = grid::gpar(fontsize = 7.5, fontface = "bold", col = "#FFFFFF"))
  }

  max_rows <- min(nrow(df), 10L)
  for (r in seq_len(max_rows)) {
    ry <- y - r * row_h
    bg <- if (r %% 2L == 1L) "#FFFFFF" else "#F5F5F2"
    grid::grid.rect(x = x0, y = ry, width = total_w, height = row_h, just = c("left", "top"),
                    gp = grid::gpar(fill = bg, col = "#E5E5DF", lwd = 0.5))
    for (j in seq_along(headers)) {
      val <- as.character(df[r, j, drop = TRUE])
      if (is.na(val) || !nzchar(val)) val <- "--"
      if (nchar(val) > 26L) val <- paste0(substr(val, 1L, 23L), "...")
      grid::grid.text(val, x = xs[j] + 0.006, y = ry - row_h / 2, just = c("left", "center"),
                      gp = grid::gpar(fontsize = 7.5, col = "#111111"))
    }
  }
  y - (max_rows + 1L) * row_h - 0.015
}

dossier_recommendation <- function(score, id_pct, mismatches) {
  if (is.na(score)) return(list(label = "INSUFFICIENT DATA", color = "#52524E", bg = "#ECECE8"))
  if (!is.na(mismatches) && mismatches > 0L) return(list(label = "HOLD // ID MISMATCH", color = "#DC2626", bg = "#FEF2F2"))
  if (score >= 80 && (is.na(id_pct) || id_pct >= 95)) return(list(label = "APPROVE // LOW RISK", color = "#15803D", bg = "#F0FDF4"))
  if (score >= 60) return(list(label = "CONDITIONAL REVIEW", color = "#D97706", bg = "#FFFBEB"))
  list(label = "HIGH RISK // HOLD", color = "#DC2626", bg = "#FEF2F2")
}

dossier_plot_theme <- function() {
  ggplot2::theme_minimal(base_size = 9) +
    ggplot2::theme(
      plot.title = ggplot2::element_text(face = "bold", size = 10, color = "#111111"),
      panel.grid.minor = ggplot2::element_blank(),
      panel.grid.major.x = ggplot2::element_blank(),
      panel.grid.major.y = ggplot2::element_line(color = "#E5E5DF"),
      plot.background = ggplot2::element_rect(fill = "#FFFFFF", color = NA)
    )
}

generate_safety_dossier_pdf <- function(driver_row, summary_res, events_df, out_file) {
  drv <- if (!is.null(driver_row) && nrow(driver_row) > 0) driver_row[1, , drop = FALSE] else NULL
  ds <- compute_driver_score(events_df)
  chks <- summary_res$identity_checks %||% empty_identity_checks_tibble()
  if (nrow(chks) > 0 && nrow(events_df) > 0) {
    chks <- chks |> dplyr::filter(.data$Session_ID %in% unique(events_df$Session_ID))
  }

  id_pct <- if (nrow(chks) > 0) round(100 * mean(chks$Is_Match, na.rm = TRUE), 1) else NA_real_
  mismatches <- if (nrow(chks) > 0) sum(!chks$Is_Match, na.rm = TRUE) else 0L
  safe_pct <- if (nrow(events_df) > 0) round(100 * mean(events_df$Behavior == "Normal", na.rm = TRUE), 1) else NA_real_
  rec <- dossier_recommendation(if (nrow(events_df) > 0) ds$score else NA_real_, id_pct, mismatches)

  grDevices::pdf(file = out_file, width = 11, height = 8.5, family = "Helvetica")
  on.exit(grDevices::dev.off(), add = TRUE)

  # --- PAGE 1: Executive Scorecard & Tables ---
  grid::grid.newpage()
  grid::grid.rect(gp = grid::gpar(fill = "#FFFFFF", col = NA))
  grid::grid.rect(x = 0.04, y = 0.95, width = 0.92, height = 0.075, just = c("left", "top"),
                  gp = grid::gpar(fill = "#111111", col = NA))
  grid::grid.text("DMS // VERIFIED DRIVER SAFETY DOSSIER", x = 0.06, y = 0.925, just = c("left", "center"),
                  gp = grid::gpar(fontsize = 13, fontface = "bold", col = "#FFFFFF"))
  grid::grid.text(paste("Generated:", format(Sys.time(), "%Y-%m-%d %H:%M UTC", tz = "UTC")),
                  x = 0.94, y = 0.925, just = c("right", "center"),
                  gp = grid::gpar(fontsize = 8.5, col = "#D4D4CE"))

  drv_name <- if (!is.null(drv)) as.character(drv$full_name) else "Driver Evaluation"
  drv_meta <- if (!is.null(drv)) {
    sprintf("License: %s   |   Experience: %d yrs   |   Completed Sessions: %d   |   Drive Time: %s",
            drv$license_number, drv$years_experience, drv$completed_sessions, drv$drive_time_fmt)
  } else "Filtered Session Telemetry"
  grid::grid.text(drv_name, x = 0.04, y = 0.855, just = c("left", "top"),
                  gp = grid::gpar(fontsize = 15, fontface = "bold", col = "#111111"))
  grid::grid.text(drv_meta, x = 0.04, y = 0.818, just = c("left", "top"),
                  gp = grid::gpar(fontsize = 9, col = "#52524E"))

  # 4 KPI Cards
  cards <- list(
    list(lbl = "SAFETY SCORE", val = if (nrow(events_df) > 0) sprintf("%.1f / 100", ds$score) else "--",
         sub = sprintf("Grade %s - %s", ds$grade, ds$tier), bg = "#F5F5F2", fg = "#111111"),
    list(lbl = "SAFE DRIVING", val = if (!is.na(safe_pct)) sprintf("%.1f%%", safe_pct) else "--",
         sub = sprintf("%d alerts logged", sum(events_df$Alert == "ON", na.rm = TRUE)), bg = "#F5F5F2", fg = "#111111"),
    list(lbl = "IDENTITY MATCH", val = if (!is.na(id_pct)) sprintf("%.1f%%", id_pct) else "--",
         sub = sprintf("%d mismatches (%d checks)", mismatches, nrow(chks)), bg = "#F5F5F2", fg = "#111111"),
    list(lbl = "HIRING SIGNAL", val = rec$label,
         sub = paste("Top risk:", ds$top_violation), bg = rec$bg, fg = rec$color)
  )
  cw <- 0.218
  for (i in seq_along(cards)) {
    cx <- 0.04 + (i - 1) * (cw + 0.016)
    c <- cards[[i]]
    grid::grid.rect(x = cx, y = 0.775, width = cw, height = 0.105, just = c("left", "top"),
                    gp = grid::gpar(fill = c$bg, col = "#D4D4CE", lwd = 0.8))
    grid::grid.text(c$lbl, x = cx + 0.012, y = 0.760, just = c("left", "top"),
                    gp = grid::gpar(fontsize = 7.5, fontface = "bold", col = "#52524E"))
    grid::grid.text(c$val, x = cx + 0.012, y = 0.732, just = c("left", "top"),
                    gp = grid::gpar(fontsize = if (i == 4) 10 else 13, fontface = "bold", col = c$fg))
    grid::grid.text(c$sub, x = cx + 0.012, y = 0.692, just = c("left", "top"),
                    gp = grid::gpar(fontsize = 7.5, col = "#52524E"))
  }

  bd_tbl <- if (nrow(ds$breakdown) > 0) {
    ds$breakdown |>
      dplyr::transmute(
        Behavior = .data$Behavior, Severity = .data$Severity,
        Episodes = .data$Episodes, `Duration (s)` = .data$Duration_Sec,
        `Primary Pose` = .data$Primary_Pose, `Penalty (pts)` = .data$Score_Deduction
      )
  } else tibble::tibble()
  next_y <- draw_dossier_table(bd_tbl, "1. Violation Episode Breakdown (10-min normalized)", 0.04, 0.635,
                               c(0.16, 0.14, 0.10, 0.14, 0.18, 0.20))

  sess_sum <- if (nrow(events_df) > 0) {
    compute_session_summary(events_df, identity_checks_df = chks) |>
      dplyr::transmute(
        Session = .data$Session_ID, Date = .data$Start_Fmt, Duration = .data$Duration_Fmt,
        Alerts = .data$Alert_Count, `Risky %` = .data$Risky_Pct,
        Score = .data$Safety_Score, Grade = .data$Grade,
        `ID %` = ifelse(is.na(.data$Identity_Match_Pct), "--", sprintf("%.1f%%", .data$Identity_Match_Pct))
      )
  } else tibble::tibble()
  draw_dossier_table(sess_sum, "2. Completed Driving Sessions", 0.04, min(next_y, 0.42),
                     c(0.22, 0.15, 0.10, 0.08, 0.09, 0.09, 0.08, 0.11))

  # --- PAGE 2: R ggplot2 Statistical Diagnostics ---
  grid::grid.newpage()
  grid::pushViewport(grid::viewport(layout = grid::grid.layout(2L, 2L)))

  if (nrow(events_df) > 0) {
    cnt_df <- events_df |> dplyr::count(.data$Behavior, name = "Count") |>
      dplyr::mutate(Pct = 100 * .data$Count / sum(.data$Count))
    p1 <- ggplot2::ggplot(cnt_df, ggplot2::aes(stats::reorder(.data$Behavior, .data$Count), .data$Count, fill = .data$Behavior)) +
      ggplot2::geom_col(width = 0.65, show.legend = FALSE) +
      ggplot2::geom_text(ggplot2::aes(label = sprintf(" %d (%.1f%%)", .data$Count, .data$Pct)), hjust = 0, size = 2.8) +
      ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS) +
      ggplot2::scale_y_continuous(limits = c(0, max(cnt_df$Count) * 1.32)) +
      ggplot2::coord_flip() +
      ggplot2::labs(title = "Behavior Distribution", x = NULL, y = "Events") + dossier_plot_theme()

    risky_df <- events_df |> dplyr::filter(.data$Is_Risky) |> dplyr::count(.data$Session_ID, .data$Behavior)
    p2 <- if (nrow(risky_df) > 0) {
      ggplot2::ggplot(risky_df, ggplot2::aes(.data$Session_ID, .data$n, fill = .data$Behavior)) +
        ggplot2::geom_col(width = 0.6) +
        ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS[RISKY_BEHAVIORS], drop = FALSE) +
        ggplot2::labs(title = "Risky Events Across Sessions", x = NULL, y = "Count", fill = NULL) +
        dossier_plot_theme() + ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))
    } else ggplot2::ggplot() + ggplot2::annotate("text", 0.5, 0.5, label = "Zero risky events") + ggplot2::theme_void()

    latest_sid <- unique(events_df$Session_ID)[1]
    ear_sub <- events_df |> dplyr::filter(.data$Session_ID == latest_sid, !is.na(.data$EAR))
    p3 <- if (nrow(ear_sub) > 1) {
      ggplot2::ggplot(ear_sub, ggplot2::aes(.data$Elapsed_Sec, .data$EAR)) +
        ggplot2::geom_line(color = "#111111", linewidth = 0.6) +
        ggplot2::geom_hline(yintercept = DEFAULT_EAR_THRESHOLD, linetype = "dashed", color = "#DC2626") +
        ggplot2::labs(title = paste("EAR Trace -", latest_sid), x = "Elapsed (s)", y = "EAR") + dossier_plot_theme()
    } else ggplot2::ggplot() + ggplot2::annotate("text", 0.5, 0.5, label = "No EAR trace") + ggplot2::theme_void()

    conf_sub <- events_df |> dplyr::filter(!is.na(.data$Confidence))
    p4 <- if (nrow(conf_sub) > 0) {
      ggplot2::ggplot(conf_sub, ggplot2::aes(.data$Behavior, .data$Confidence, fill = .data$Behavior)) +
        ggplot2::geom_boxplot(alpha = 0.65, show.legend = FALSE) +
        ggplot2::stat_summary(fun = mean, geom = "point", shape = 17, size = 2.2, color = "#111111") +
        ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS) +
        ggplot2::coord_cartesian(ylim = c(0, 1.05)) +
        ggplot2::labs(title = "Confidence Distribution by Behavior", x = NULL, y = "Confidence") +
        dossier_plot_theme() + ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))
    } else ggplot2::ggplot() + ggplot2::annotate("text", 0.5, 0.5, label = "No confidence data") + ggplot2::theme_void()
  } else {
    blank <- ggplot2::ggplot() + ggplot2::annotate("text", 0.5, 0.5, label = "No completed events") + ggplot2::theme_void()
    p1 <- blank; p2 <- blank; p3 <- blank; p4 <- blank
  }

  print(p1, vp = grid::viewport(layout.pos.row = 1L, layout.pos.col = 1L))
  print(p2, vp = grid::viewport(layout.pos.row = 1L, layout.pos.col = 2L))
  print(p3, vp = grid::viewport(layout.pos.row = 2L, layout.pos.col = 1L))
  print(p4, vp = grid::viewport(layout.pos.row = 2L, layout.pos.col = 2L))
}
