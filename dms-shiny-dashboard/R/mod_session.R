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
          shiny::selectInput(ns("selected_session"), "Select Completed Session (Newest First)", choices = NULL),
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

mod_session_server <- function(id, filtered_data, driver_summary_res) {
  shiny::moduleServer(id, function(input, output, session) {

    shiny::observeEvent(filtered_data(), {
      df <- filtered_data()
      choices <- ordered_session_choices(df)
      sessions <- unname(choices)
      current <- shiny::isolate(input$selected_session)
      selected <- if (!is.null(current) && current %in% sessions) {
        current
      } else if (length(sessions) > 0) {
        sessions[1]
      } else {
        character(0)
      }
      shiny::updateSelectInput(session, "selected_session", choices = choices, selected = selected)
    }, ignoreNULL = FALSE)

    session_df <- shiny::reactive({
      df <- filtered_data()
      shiny::req(nrow(df) > 0, input$selected_session)
      df |>
        dplyr::filter(.data$Session_ID == input$selected_session) |>
        dplyr::arrange(.data$Timestamp_dt)
    })

    session_checks_df <- shiny::reactive({
      sum_res <- driver_summary_res()
      chks <- sum_res$identity_checks %||% empty_identity_checks_tibble()
      sid <- input$selected_session
      if (nrow(chks) == 0 || is.null(sid) || !nzchar(sid)) {
        return(empty_identity_checks_tibble())
      }
      chks |>
        dplyr::filter(.data$Session_ID == sid) |>
        dplyr::arrange(.data$Timestamp_dt, .data$id)
    })

    output$session_meta <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0 || is.null(input$selected_session) || !nzchar(input$selected_session)) {
        return("No completed session selected.")
      }
      sdf <- df |> dplyr::filter(.data$Session_ID == input$selected_session)
      if (nrow(sdf) == 0) return("No rows for selected session.")
      chks <- session_checks_df()
      id_str <- if (nrow(chks) > 0) {
        sprintf("%.1f%%", round(100 * mean(chks$Is_Match, na.rm = TRUE), 1))
      } else {
        "--"
      }
      sprintf(
        "Duration: %s | Alerts: %d | Risky: %.1f%% | ID Match: %s",
        format_duration(sum(sdf$Duration_Sec, na.rm = TRUE)),
        sum(sdf$Alert == "ON", na.rm = TRUE),
        100 * mean(sdf$Is_Risky, na.rm = TRUE),
        id_str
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
        dplyr::select("Timestamp", "Behavior", "EAR", "Head_Pose", "Confidence", "Duration_Sec", "Alert")

      dms_datatable(out, page_length = 15) |>
        DT::formatStyle(
          "Alert",
          target = "row",
          backgroundColor = DT::styleEqual(c("ON", "OFF"), c("#FEF2F2", "#FFFFFF"))
        ) |>
        DT::formatStyle(
          "Alert",
          color = DT::styleEqual(c("ON", "OFF"), c("#DC2626", "#15803D")),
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
            c("#15803D", "#DC2626", "#D97706")
          ),
          fontWeight = "bold"
        )
    })
  })
}
