# Driver Tab 2: Session Inspector - Gantt, Monochrome EAR, Event Log, Head Pose & 30s Identity Checks

mod_session_ui <- function(id) {
  ns <- shiny::NS(id)

  shiny::div(
    class = "dms-stack",

    # Top bar: Completed Session dropdown + EAR threshold + inline stats
    bslib::card(
      bslib::card_header("Completed Session Controls"),
      bslib::card_body(
        bslib::layout_columns(
          col_widths = c(4, 3, 5),
          shiny::selectInput(
            ns("selected_session"),
            "Select Completed Session (Newest First)",
            choices = NULL,
            selectize = FALSE
          ),
          shiny::numericInput(
            ns("ear_threshold"),
            "EAR Drowsiness Threshold",
            value = DEFAULT_EAR_THRESHOLD,
            min = 0.05,
            max = 0.40,
            step = 0.01
          ),
          shiny::div(
            class = "d-flex align-items-end pb-2 text-muted small dms-mono",
            shiny::textOutput(ns("session_meta"))
          )
        )
      )
    ),

    # Visual 1: Behavior Timeline (Gantt Strip)
    bslib::card(
      full_screen = TRUE,
      bslib::card_header("Behavior Timeline (Gantt Strip)"),
      plotly::plotlyOutput(ns("timeline_gantt"), height = "220px")
    ),

    # Visual 2: Monochrome EAR Telemetry Trace
    bslib::card(
      full_screen = TRUE,
      bslib::card_header("EAR Telemetry & Alert Overlay"),
      plotly::plotlyOutput(ns("ear_timeseries"), height = "310px")
    ),

    # Visual 2b: GPS Route & Violation Map
    bslib::card(
      full_screen = TRUE,
      bslib::card_header(
        shiny::div(
          class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
          shiny::span("GPS Route & Violation Pin Map (Completed Session)"),
          shiny::div(class = "small dms-mono fw-semibold", shiny::textOutput(ns("gps_route_summary"), inline = TRUE))
        )
      ),
      plotly::plotlyOutput(ns("gps_route_map"), height = "340px")
    ),

    # Visual 3: Interactive 3D Head-Pose & EAR Replay Scrubber
    bslib::card(
      full_screen = TRUE,
      bslib::card_header(
        shiny::div(
          class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
          shiny::span("3D Head-Pose & EAR Telemetry Replay"),
          shiny::div(class = "small dms-mono fw-semibold", shiny::textOutput(ns("replay_status"), inline = TRUE))
        )
      ),
      bslib::card_body(
        shiny::sliderInput(
          ns("replay_idx"),
          "Scrub Session Timeline (Click Play to Animate)",
          min = 1, max = 1, value = 1, step = 1, width = "100%",
          animate = shiny::animationOptions(interval = 350, loop = FALSE)
        ),
        bslib::layout_columns(
          col_widths = c(6, 6),
          plotly::plotlyOutput(ns("pose_3d_plot"), height = "270px"),
          plotly::plotlyOutput(ns("ear_gauge_plot"), height = "270px")
        )
      )
    ),

    # Bottom Card with 3 Sub-Tabs: Event Log + Head Pose Breakdown + 30s Identity Verification
    bslib::navset_card_underline(
      id = ns("session_subtabs"),
      full_screen = TRUE,

      bslib::nav_panel(
        "Session Event Log",
        value = "event_log",
        shiny::div(
          class = "d-flex justify-content-end mb-2",
          shiny::checkboxInput(ns("violations_only"), "Violations Only (Alert == ON)", value = FALSE)
        ),
        DT::DTOutput(ns("session_log_table"))
      ),

      bslib::nav_panel(
        "Head Pose Breakdown",
        value = "head_pose",
        plotly::plotlyOutput(ns("head_pose_bar"), height = "320px")
      ),

      bslib::nav_panel(
        "30-Second Identity Verification",
        value = "identity_checks",
        shiny::div(
          class = "dms-stack",
          plotly::plotlyOutput(ns("identity_timeline"), height = "280px"),
          DT::DTOutput(ns("identity_checks_table"))
        )
      )
    )
  )
}

mod_session_server <- function(id, filtered_data, driver_summary_res, eval_active = shiny::reactive(TRUE)) {
  shiny::moduleServer(id, function(input, output, session) {

    shiny::observeEvent(list(filtered_data(), eval_active()), {
      if (!isTRUE(eval_active())) return()
      df <- filtered_data()
      choices <- ordered_session_choices(df)
      sessions <- unname(choices)
      current <- shiny::isolate(input$selected_session)
      selected <- if (!is.null(current) && nzchar(current) && current %in% sessions) {
        current
      } else if (length(sessions) > 0) {
        sessions[1]
      } else {
        character(0)
      }
      shiny::updateSelectInput(session, "selected_session", choices = choices, selected = selected)
    }, ignoreNULL = FALSE)

    active_session_id <- shiny::reactive({
      df <- filtered_data()
      shiny::req(nrow(df) > 0)
      sessions <- unique(df$Session_ID)
      sid <- input$selected_session
      if (!is.null(sid) && nzchar(sid) && sid %in% sessions) {
        return(sid)
      }
      sessions[1]
    })

    session_df <- shiny::reactive({
      df <- filtered_data()
      sid <- active_session_id()
      shiny::req(nrow(df) > 0, !is.null(sid), nzchar(sid))
      df |>
        dplyr::filter(.data$Session_ID == sid) |>
        dplyr::arrange(.data$Timestamp_dt)
    })

    session_checks_df <- shiny::reactive({
      sum_res <- driver_summary_res()
      chks <- sum_res$identity_checks %||% empty_identity_checks_tibble()
      sid <- active_session_id()
      if (nrow(chks) == 0 || is.null(sid) || !nzchar(sid)) {
        return(empty_identity_checks_tibble())
      }
      chks |>
        dplyr::filter(.data$Session_ID == sid) |>
        dplyr::arrange(.data$Timestamp_dt, .data$id)
    })

    output$session_meta <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) {
        return("No completed session selected.")
      }
      sdf <- session_df()
      if (nrow(sdf) == 0) return("No rows for selected session.")
      chks <- session_checks_df()
      id_str <- if (nrow(chks) > 0) {
        sprintf("%.1f%%", round(100 * mean(chks$Is_Match, na.rm = TRUE), 1))
      } else {
        "--"
      }
      dist_km <- haversine_km_vec(sdf$Latitude, sdf$Longitude)
      spd_vals <- sdf$Speed_Kmh[!is.na(sdf$Speed_Kmh)]
      spd_str <- if (length(spd_vals) > 0) {
        sprintf(" | Dist: %.2f km | Avg/Max: %.1f/%.1f km/h", dist_km, mean(spd_vals), max(spd_vals))
      } else {
        ""
      }
      sprintf(
        "Duration: %s | Alerts: %d | Risky: %.1f%% | ID Match: %s%s",
        format_duration(sum(sdf$Duration_Sec, na.rm = TRUE)),
        sum(sdf$Alert == "ON", na.rm = TRUE),
        100 * mean(sdf$Is_Risky, na.rm = TRUE),
        id_str,
        spd_str
      )
    })

    # Behavior Timeline (Gantt Strip)
    output$timeline_gantt <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))
      sdf <- session_df()
      shiny::validate(shiny::need(nrow(sdf) > 0, "No detections found for this completed session."))

      eps <- extract_episodes(sdf) |>
        dplyr::mutate(
          Behavior = factor(.data$Behavior, levels = rev(BEHAVIOR_LEVELS)),
          Tip = sprintf(
            "<b>%s</b><br>Start: %s<br>Duration: %.1fs<br>Rows: %d",
            .data$Behavior,
            format(.data$Start_Time, "%H:%M:%S"),
            .data$Duration_Sec,
            .data$Row_Count
          )
        )

      p <- ggplot2::ggplot(eps) +
        ggplot2::geom_segment(
          ggplot2::aes(
            x = .data$Start_Time,
            xend = .data$End_Time,
            y = .data$Behavior,
            yend = .data$Behavior,
            color = .data$Behavior,
            text = .data$Tip
          ),
          linewidth = 7
        ) +
        ggplot2::scale_color_manual(values = BEHAVIOR_COLORS, drop = FALSE) +
        ggplot2::labs(x = "Timestamp", y = NULL) +
        theme_dms() +
        ggplot2::theme(legend.position = "none")

      dms_ggplotly(p, tooltip = "text") |>
        plotly::layout(showlegend = FALSE) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # EAR Telemetry Trace - Clean monochrome, no scatter dots
    output$ear_timeseries <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))
      sdf <- session_df()
      shiny::validate(shiny::need(nrow(sdf) > 0, "No EAR telemetry available for this session."))
      shiny::validate(shiny::need(any(!is.na(sdf$EAR)), "No numeric EAR values in this session."))

      thresh <- if (is.null(input$ear_threshold) || is.na(input$ear_threshold)) DEFAULT_EAR_THRESHOLD else input$ear_threshold

      alert_bands <- extract_episodes(sdf) |>
        dplyr::filter(.data$Alert_Any)

      p <- ggplot2::ggplot(sdf, ggplot2::aes(x = .data$Timestamp_dt, y = .data$EAR))

      if (nrow(alert_bands) > 0) {
        p <- p +
          ggplot2::geom_rect(
            data = alert_bands,
            ggplot2::aes(
              xmin = .data$Start_Time,
              xmax = .data$End_Time,
              ymin = -Inf,
              ymax = Inf
            ),
            inherit.aes = FALSE,
            fill = "#FEE2E2",
            alpha = 0.35
          )
      }

      p <- p +
        ggplot2::geom_line(color = "#111111", linewidth = 0.75) +
        ggplot2::geom_hline(
          yintercept = thresh,
          linetype = "dashed",
          color = "#DC2626",
          linewidth = 0.7
        ) +
        ggplot2::labs(x = "Timestamp", y = "Eye Aspect Ratio (EAR)") +
        theme_dms()

      dms_ggplotly(p, tooltip = "x+y") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # GPS Route Summary & Interactive OpenStreetMap Plot
    output$gps_route_summary <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("")
      sdf <- session_df()
      gps_pts <- sdf |> dplyr::filter(!is.na(.data$Latitude), !is.na(.data$Longitude))
      if (nrow(gps_pts) == 0) return("No GPS telemetry recorded for this session")
      dist_km <- haversine_km_vec(gps_pts$Latitude, gps_pts$Longitude)
      spd_vals <- gps_pts$Speed_Kmh[!is.na(gps_pts$Speed_Kmh)]
      if (length(spd_vals) > 0) {
        sprintf("%.2f km | Avg %.1f km/h | Max %.1f km/h | %d GPS points",
                dist_km, mean(spd_vals), max(spd_vals), nrow(gps_pts))
      } else {
        sprintf("%.2f km | %d GPS points", dist_km, nrow(gps_pts))
      }
    })

    output$gps_route_map <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))
      sdf <- session_df()
      gps_df <- sdf |> dplyr::filter(!is.na(.data$Latitude), !is.na(.data$Longitude))
      shiny::validate(shiny::need(nrow(gps_df) >= 2, "No GPS coordinates recorded for this session."))

      lat_span <- diff(range(gps_df$Latitude))
      lon_span <- diff(range(gps_df$Longitude))
      span <- max(lat_span, lon_span, 0.002)
      zoom_lvl <- max(8, min(15, round(11.5 - log2(span / 0.05), 1)))
      center_lat <- mean(range(gps_df$Latitude))
      center_lon <- mean(range(gps_df$Longitude))

      p <- plotly::plot_ly() |>
        plotly::add_trace(
          type = "scattermapbox",
          mode = "lines",
          lat = gps_df$Latitude,
          lon = gps_df$Longitude,
          line = list(color = "#111111", width = 3),
          name = "Route Path",
          hoverinfo = "none"
        ) |>
        plotly::add_trace(
          type = "scattermapbox",
          mode = "markers",
          lat = gps_df$Latitude[1],
          lon = gps_df$Longitude[1],
          marker = list(size = 11, color = "#15803D"),
          text = sprintf("<b>START</b><br>%s", gps_df$Timestamp[1]),
          hoverinfo = "text",
          name = "Start"
        ) |>
        plotly::add_trace(
          type = "scattermapbox",
          mode = "markers",
          lat = gps_df$Latitude[nrow(gps_df)],
          lon = gps_df$Longitude[nrow(gps_df)],
          marker = list(size = 11, color = "#111111"),
          text = sprintf("<b>END</b><br>%s", gps_df$Timestamp[nrow(gps_df)]),
          hoverinfo = "text",
          name = "End"
        )

      risky_gps <- gps_df |> dplyr::filter(.data$Is_Risky)
      if (nrow(risky_gps) > 0) {
        for (beh in unique(as.character(risky_gps$Behavior))) {
          sub_r <- risky_gps |> dplyr::filter(as.character(.data$Behavior) == beh)
          col <- safe_behavior_color(beh)
          tips <- sprintf(
            "<b>%s</b><br>Time: %s<br>Speed: %s km/h<br>EAR: %s<br>Pose: %s",
            beh,
            sub_r$Timestamp,
            ifelse(is.na(sub_r$Speed_Kmh), "--", sprintf("%.1f", sub_r$Speed_Kmh)),
            ifelse(is.na(sub_r$EAR), "--", sprintf("%.3f", sub_r$EAR)),
            as.character(sub_r$Head_Pose)
          )
          p <- p |> plotly::add_trace(
            type = "scattermapbox",
            mode = "markers",
            lat = sub_r$Latitude,
            lon = sub_r$Longitude,
            marker = list(size = ifelse(sub_r$Alert == "ON", 12, 9), color = col),
            text = tips,
            hoverinfo = "text",
            name = beh
          )
        }
      }

      p |>
        plotly::layout(
          mapbox = list(
            style = "open-street-map",
            center = list(lat = center_lat, lon = center_lon),
            zoom = zoom_lvl
          ),
          legend = list(orientation = "h", y = -0.05),
          margin = list(l = 0, r = 0, t = 6, b = 30),
          paper_bgcolor = "#FFFFFF"
        ) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Sub-tab 1: Session Event Log
    output$session_log_table <- DT::renderDT({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No event logs match the active filters."))
      sdf <- session_df()

      if (isTRUE(input$violations_only)) {
        sdf <- sdf |> dplyr::filter(.data$Alert == "ON")
        shiny::validate(shiny::need(nrow(sdf) > 0, "No violations (Alert == ON) in this session."))
      }

      out <- sdf |>
        dplyr::transmute(
          Timestamp    = .data$Timestamp,
          Behavior     = .data$Behavior,
          EAR          = .data$EAR,
          Head_Pose    = .data$Head_Pose,
          Confidence   = .data$Confidence,
          `Speed km/h` = round(.data$Speed_Kmh, 1),
          GPS          = ifelse(is.na(.data$Latitude) | is.na(.data$Longitude), "--", sprintf("%.4f, %.4f", .data$Latitude, .data$Longitude)),
          Duration_Sec = .data$Duration_Sec,
          Alert        = .data$Alert
        )

      dms_datatable(out, page_length = 15) |>
        DT::formatStyle(
          "Alert",
          target = "row",
          backgroundColor = DT::styleEqual(c("ON", "OFF"), c("#FEF2F2", "#FFFFFF"))
        ) |>
        DT::formatStyle(
          "Alert",
          color = DT::styleEqual(c("ON", "OFF"), c("#B91C1C", "#15803D")),
          fontWeight = "bold"
        )
    })

    # Sub-tab 2: Head Pose Breakdown - Neutral monochrome palette
    output$head_pose_bar <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))
      sdf <- session_df()
      shiny::validate(shiny::need(nrow(sdf) > 0, "No head pose records for this session."))

      pose_df <- sdf |>
        dplyr::count(.data$Head_Pose, name = "Count") |>
        dplyr::mutate(
          Head_Pose = stats::reorder(.data$Head_Pose, .data$Count),
          Tip = sprintf("<b>%s</b><br>Count: %d", .data$Head_Pose, .data$Count)
        )

      p <- ggplot2::ggplot(
        pose_df,
        ggplot2::aes(x = .data$Head_Pose, y = .data$Count, fill = .data$Head_Pose, text = .data$Tip)
      ) +
        ggplot2::geom_col(width = 0.6, show.legend = FALSE) +
        ggplot2::scale_fill_manual(
          values = rep(c("#111111", "#52524E", "#82827C", "#A8A8A2"), length.out = nrow(pose_df))
        ) +
        ggplot2::coord_flip() +
        ggplot2::labs(x = NULL, y = "Count") +
        theme_dms() +
        ggplot2::theme(legend.position = "none")

      dms_ggplotly(p, tooltip = "text") |>
        plotly::layout(showlegend = FALSE) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Sub-tab 3: 30-Second Identity Verification Timeline (plotly)
    output$identity_timeline <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed session selected."))
      chks <- session_checks_df()
      shiny::validate(shiny::need(nrow(chks) > 0, "No SFace identity checks recorded for this session."))

      chks_plot <- chks |>
        dplyr::mutate(
          Status_chr = as.character(.data$Status),
          Tip = sprintf(
            "<b>%s</b> (%s)<br>Time: %s<br>Cosine: %.3f (Threshold %.3f)",
            .data$Status_chr,
            .data$Check_Type,
            .data$Timestamp,
            .data$Cosine_Similarity,
            .data$Threshold
          )
        )

      p <- ggplot2::ggplot(
        chks_plot,
        ggplot2::aes(x = .data$Timestamp_dt, y = .data$Cosine_Similarity)
      ) +
        ggplot2::geom_step(color = "#82827C", linewidth = 0.6) +
        ggplot2::geom_hline(
          yintercept = SFACE_COSINE_THRESHOLD,
          linetype = "dashed",
          color = "#DC2626",
          linewidth = 0.75
        ) +
        ggplot2::geom_point(
          ggplot2::aes(color = .data$Status, text = .data$Tip),
          size = 3.0
        ) +
        ggplot2::scale_color_manual(values = IDENTITY_COLORS, drop = FALSE) +
        ggplot2::scale_y_continuous(limits = c(0, 1.0)) +
        ggplot2::labs(
          x = "Checkpoint Timestamp",
          y = "SFace Cosine Similarity",
          color = "Status"
        ) +
        theme_dms()

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Sub-tab 3: Identity Checkpoints Table
    output$identity_checks_table <- DT::renderDT({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed session selected."))
      chks <- session_checks_df()
      shiny::validate(shiny::need(nrow(chks) > 0, "No SFace identity checkpoints recorded for this session."))

      tbl <- chks |>
        dplyr::transmute(
          Timestamp          = .data$Timestamp,
          Check_Type         = toupper(.data$Check_Type),
          Status             = as.character(.data$Status),
          `Similarity Score` = sprintf("%.3f", .data$Cosine_Similarity)
        )

      dms_datatable(tbl, page_length = 10) |>
        DT::formatStyle(
          "Status",
          target = "row",
          backgroundColor = DT::styleEqual(
            c("MATCH", "MISMATCH", "NO_FACE"),
            c("#FFFFFF", "#FEF2F2", "#FFFBEB")
          )
        ) |>
        DT::formatStyle(
          "Status",
          color = DT::styleEqual(
            c("MATCH", "MISMATCH", "NO_FACE"),
            c("#15803D", "#B91C1C", "#B45309")
          ),
          fontWeight = "bold"
        )
    })

    # 3D Head-Pose & EAR Telemetry Replay
    parse_pose_pyr <- function(raw_pose, label_pose) {
      s <- as.character(raw_pose %||% "")
      m <- regexec("^P:\\s*(-?[0-9.]+)\\s*\\|\\s*Y:\\s*(-?[0-9.]+)\\s*\\|\\s*R:\\s*(-?[0-9.]+)$", s)
      parts <- regmatches(s, m)[[1]]
      if (length(parts) >= 4) {
        return(c(pitch = as.numeric(parts[2]), yaw = as.numeric(parts[3]), roll = as.numeric(parts[4])))
      }
      lbl <- as.character(label_pose %||% "Forward")
      switch(
        lbl,
        "Left" = c(pitch = 0, yaw = -28, roll = 0),
        "Right" = c(pitch = 0, yaw = 28, roll = 0),
        "Down" = c(pitch = 22, yaw = 0, roll = 0),
        "Down/Side" = c(pitch = 18, yaw = 24, roll = 0),
        c(pitch = 0, yaw = 0, roll = 0)
      )
    }

    shiny::observeEvent(session_df(), {
      sdf <- session_df()
      n_rows <- max(1L, nrow(sdf))
      shiny::updateSliderInput(session, "replay_idx", min = 1L, max = n_rows, value = 1L, step = 1L)
    })

    replay_row <- shiny::reactive({
      sdf <- session_df()
      shiny::req(nrow(sdf) > 0)
      idx <- max(1L, min(nrow(sdf), as.integer(input$replay_idx %||% 1L)))
      sdf[idx, , drop = FALSE]
    })

    output$replay_status <- shiny::renderText({
      r <- replay_row()
      sprintf("%s | %s | EAR: %s | Pose: %s | Alert: %s",
              r$Timestamp, as.character(r$Behavior),
              if (is.na(r$EAR)) "--" else sprintf("%.3f", r$EAR),
              as.character(r$Head_Pose), as.character(r$Alert))
    })

    output$pose_3d_plot <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed session selected."))
      r <- replay_row()
      pyr <- parse_pose_pyr(r$Raw_Head_Pose, r$Head_Pose)
      p_rad <- pyr[["pitch"]] * pi / 180
      y_rad <- pyr[["yaw"]] * pi / 180
      gx <- sin(y_rad) * cos(p_rad)
      gy <- -sin(p_rad)
      gz <- cos(y_rad) * cos(p_rad)
      col <- safe_behavior_color(as.character(r$Behavior))

      # Simple 3D head oval points + gaze vector
      t_seq <- seq(0, 2 * pi, length.out = 28)
      head_x <- 0.35 * cos(t_seq)
      head_y <- 0.45 * sin(t_seq)
      head_z <- rep(0, length(t_seq))

      plotly::plot_ly() |>
        plotly::add_trace(
          x = head_x, y = head_y, z = head_z,
          type = "scatter3d", mode = "lines",
          line = list(color = "#82827C", width = 4),
          name = "Head Plane", hoverinfo = "none"
        ) |>
        plotly::add_trace(
          x = c(0, gx), y = c(0, gy), z = c(0, gz),
          type = "scatter3d", mode = "lines+markers",
          line = list(color = col, width = 7),
          marker = list(size = c(4, 7), color = col),
          name = sprintf("Gaze (P:%.0f Y:%.0f)", pyr[["pitch"]], pyr[["yaw"]])
        ) |>
        plotly::layout(
          title = list(text = sprintf("3D Head Gaze (Pitch %.1f, Yaw %.1f)", pyr[["pitch"]], pyr[["yaw"]]), font = list(size = 12)),
          showlegend = FALSE,
          scene = list(
            xaxis = list(range = c(-1.1, 1.1), title = "Left / Right"),
            yaxis = list(range = c(-1.1, 1.1), title = "Down / Up"),
            zaxis = list(range = c(-0.3, 1.2), title = "Forward"),
            camera = list(eye = list(x = 1.25, y = 0.65, z = 1.15))
          ),
          margin = list(l = 0, r = 0, t = 30, b = 0),
          paper_bgcolor = "#FFFFFF"
        ) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    output$ear_gauge_plot <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed session selected."))
      r <- replay_row()
      ear_val <- if (is.na(r$EAR)) 0 else as.numeric(r$EAR)
      thresh <- if (is.null(input$ear_threshold) || is.na(input$ear_threshold)) DEFAULT_EAR_THRESHOLD else input$ear_threshold
      bar_col <- if (ear_val < thresh) "#DC2626" else "#15803D"

      plotly::plot_ly(
        type = "indicator",
        mode = "gauge+number",
        value = round(ear_val, 3),
        number = list(valueformat = ".3f", font = list(family = "IBM Plex Mono", size = 28)),
        title = list(text = sprintf("Eye Aspect Ratio (Threshold %.2f)", thresh), font = list(size = 12)),
        gauge = list(
          axis = list(range = list(0, 0.45)),
          bar = list(color = bar_col),
          threshold = list(line = list(color = "#111111", width = 3), thickness = 0.85, value = thresh),
          steps = list(
            list(range = c(0, thresh), color = "#FEE2E2"),
            list(range = c(thresh, 0.45), color = "#F0FDF4")
          )
        )
      ) |>
        plotly::layout(margin = list(l = 25, r = 25, t = 45, b = 15), paper_bgcolor = "#FFFFFF") |>
        plotly::config(displayModeBar = FALSE)
    })
  })
}
