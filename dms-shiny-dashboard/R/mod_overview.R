# Driver Tab 1: Overview - 4 KPIs, Behavior Breakdown, Session Comparison, Risk Heatmap & Completed Sessions

mod_overview_ui <- function(id) {
  ns <- shiny::NS(id)

  shiny::div(
    class = "dms-stack",

    # Top Row: 4 Clean KPI Cards (single line, no wrapping)
    shiny::div(
      class = "dms-kpi-grid",
      style = "grid-template-columns: repeat(4, minmax(0, 1fr));",
      shiny::div(
        class = "dms-kpi-card",
        shiny::div("Safety Score", class = "dms-kpi-label"),
        shiny::div(shiny::textOutput(ns("kpi_score")), class = "dms-kpi-value"),
        shiny::div(shiny::textOutput(ns("kpi_grade")), class = "dms-kpi-subtitle")
      ),
      shiny::div(
        class = "dms-kpi-card",
        shiny::div("Safe Driving", class = "dms-kpi-label"),
        shiny::div(shiny::textOutput(ns("kpi_safe_pct")), class = "dms-kpi-value"),
        shiny::div("% compliant events", class = "dms-kpi-subtitle")
      ),
      shiny::div(
        class = "dms-kpi-card",
        shiny::div("Total Alerts", class = "dms-kpi-label"),
        shiny::div(shiny::textOutput(ns("kpi_alerts")), class = "dms-kpi-value"),
        shiny::div("Completed drive violations", class = "dms-kpi-subtitle")
      ),
      shiny::div(
        class = "dms-kpi-card",
        shiny::div("Identity Match", class = "dms-kpi-label"),
        shiny::div(shiny::textOutput(ns("kpi_identity_match")), class = "dms-kpi-value"),
        shiny::div(shiny::textOutput(ns("kpi_identity_sub")), class = "dms-kpi-subtitle")
      )
    ),

    # Middle Row: 2 Charts Side by Side
    bslib::layout_columns(
      col_widths = c(6, 6),

      bslib::card(
        full_screen = TRUE,
        bslib::card_header("Behavior Breakdown"),
        plotly::plotlyOutput(ns("behavior_bar"), height = "300px")
      ),

      bslib::card(
        full_screen = TRUE,
        bslib::card_header(
          bslib::layout_columns(
            col_widths = c(7, 5),
            shiny::span("Session Risk Comparison"),
            shiny::selectInput(
              ns("comparison_mode"),
              label = NULL,
              choices = c(
                "Raw Count" = "raw",
                "Per 10 Min (Normalized)" = "normalized"
              ),
              selected = "raw",
              width = "190px",
              selectize = FALSE
            )
          )
        ),
        plotly::plotlyOutput(ns("session_comparison"), height = "300px")
      )
    ),

    # Bottom Card: When Risks Happen / Completed Sessions
    bslib::navset_card_underline(
      id = ns("overview_subtabs"),
      full_screen = TRUE,
      bslib::nav_panel(
        "When Risks Happen",
        value = "temporal",
        shiny::div(
          class = "d-flex align-items-center justify-content-between mb-2",
          shiny::span(
            "Temporal Risk Heatmap (Risky Behaviors Only)",
            class = "small fw-semibold text-uppercase",
            style = "letter-spacing: 0.06em; color: #52524E;"
          ),
          shiny::selectInput(
            ns("bin_minutes"),
            label = NULL,
            choices = c("1-min bins" = "1", "2-min bins" = "2", "5-min bins" = "5"),
            selected = "2",
            width = "140px",
            selectize = FALSE
          )
        ),
        plotly::plotlyOutput(ns("temporal_heatmap"), height = "320px")
      ),
      bslib::nav_panel(
        "Completed Sessions",
        value = "sessions",
        DT::DTOutput(ns("completed_sessions_table"))
      )
    )
  )
}

mod_overview_server <- function(id, filtered_data, driver_summary_res) {
  shiny::moduleServer(id, function(input, output, session) {
    driver_score_data <- shiny::reactive({
      df <- filtered_data()
      compute_driver_score(df)
    })

    filtered_checks <- shiny::reactive({
      sum_res <- driver_summary_res()
      chks <- sum_res$identity_checks %||% empty_identity_checks_tibble()
      df <- filtered_data()
      if (nrow(chks) == 0 || nrow(df) == 0) return(chks)
      active_sids <- unique(df$Session_ID)
      chks |> dplyr::filter(.data$Session_ID %in% active_sids)
    })

    # KPI Cards
    output$kpi_score <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("--")
      sprintf("%.1f / 100", driver_score_data()$score)
    })

    output$kpi_grade <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("No completed events")
      ds <- driver_score_data()
      sprintf("Grade %s - %s", ds$grade, ds$tier)
    })

    output$kpi_safe_pct <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("--")
      safe_pct <- round(100 * mean(df$Behavior == "Normal", na.rm = TRUE), 1)
      sprintf("%.1f%%", safe_pct)
    })

    output$kpi_alerts <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("0")
      scales::comma(sum(df$Alert == "ON", na.rm = TRUE))
    })

    output$kpi_identity_match <- shiny::renderText({
      chks <- filtered_checks()
      if (nrow(chks) == 0) return("--")
      sprintf("%.1f%%", round(100 * mean(chks$Is_Match, na.rm = TRUE), 1))
    })

    output$kpi_identity_sub <- shiny::renderText({
      chks <- filtered_checks()
      if (nrow(chks) == 0) return("0 checks")
      mismatches <- sum(!chks$Is_Match, na.rm = TRUE)
      sprintf("%d %s (%d checks)", mismatches, if (mismatches == 1) "mismatch" else "mismatches", nrow(chks))
    })

    # Behavior Breakdown - Horizontal bar with count & % labels
    output$behavior_bar <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))

      total_n <- nrow(df)
      counts_df <- df |>
        dplyr::count(.data$Behavior, name = "Count") |>
        dplyr::arrange(.data$Count) |>
        dplyr::mutate(
          Behavior_chr = as.character(.data$Behavior),
          Pct = 100 * .data$Count / total_n,
          Label = sprintf(" %d (%.1f%%)", .data$Count, .data$Pct),
          Color = unname(BEHAVIOR_COLORS[.data$Behavior_chr]),
          Tip = sprintf("<b>%s</b><br>Count: %d<br>Share: %.1f%%", .data$Behavior_chr, .data$Count, .data$Pct)
        )

      counts_df$Behavior_fac <- factor(counts_df$Behavior_chr, levels = counts_df$Behavior_chr)
      max_cnt <- max(counts_df$Count, 1)

      plotly::plot_ly(
        data = counts_df,
        x = ~Count,
        y = ~Behavior_fac,
        type = "bar",
        orientation = "h",
        text = ~Label,
        textposition = "outside",
        cliponaxis = FALSE,
        textfont = list(family = "IBM Plex Mono", color = "#111111", size = 11),
        marker = list(color = counts_df$Color),
        hovertext = ~Tip,
        hoverinfo = "text"
      ) |>
        dms_plotly_layout() |>
        plotly::layout(
          showlegend = FALSE,
          margin = list(l = 105, r = 95, t = 12, b = 45),
          xaxis = list(
            title = "Event Count",
            range = c(0, max_cnt * 1.28),
            gridcolor = "#E5E5DF",
            linecolor = "#111111",
            zeroline = FALSE,
            tickfont = list(family = "IBM Plex Mono", color = "#52524E")
          ),
          yaxis = list(
            title = "",
            linecolor = "#111111",
            tickfont = list(family = "IBM Plex Mono", color = "#52524E")
          )
        ) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Session Comparison - Stacked bar with Raw / Per 10 Min toggle
    output$session_comparison <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))

      mode <- input$comparison_mode %||% "raw"

      if (mode == "normalized") {
        norm_df <- df |>
          dplyr::group_by(.data$Session_ID) |>
          dplyr::mutate(Session_Min = pmax(sum(.data$Duration_Sec, na.rm = TRUE) / 60, 1e-3)) |>
          dplyr::filter(.data$Is_Risky) |>
          dplyr::group_by(.data$Session_ID, .data$Behavior, .data$Session_Min) |>
          dplyr::summarise(Events = dplyr::n(), .groups = "drop") |>
          dplyr::mutate(
            Value = round(.data$Events / (.data$Session_Min / 10), 2),
            Tip = sprintf(
              "<b>%s - %s</b><br>Rate: %.1f / 10 min<br>Raw Events: %d",
              .data$Session_ID, .data$Behavior, .data$Value, .data$Events
            )
          )
        y_lab <- "Risky Events / 10 Min"
      } else {
        norm_df <- df |>
          dplyr::filter(.data$Is_Risky) |>
          dplyr::count(.data$Session_ID, .data$Behavior, name = "Value") |>
          dplyr::mutate(
            Tip = sprintf("<b>%s - %s</b><br>Count: %d", .data$Session_ID, .data$Behavior, .data$Value)
          )
        y_lab <- "Event Count"
      }

      shiny::validate(shiny::need(nrow(norm_df) > 0, "No risky events found across selected completed sessions."))

      norm_df$Behavior_fac <- factor(norm_df$Behavior, levels = rev(RISKY_BEHAVIORS))

      p <- ggplot2::ggplot(
        norm_df,
        ggplot2::aes(x = .data$Session_ID, y = .data$Value, fill = .data$Behavior_fac, text = .data$Tip)
      ) +
        ggplot2::geom_col(width = 0.6) +
        ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS[RISKY_BEHAVIORS], drop = FALSE) +
        ggplot2::labs(x = "Completed Session", y = y_lab, fill = "Behavior") +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Temporal Heatmap (strictly excludes Normal)
    output$temporal_heatmap <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry matches the active filters."))
      risky_only <- df |> dplyr::filter(.data$Is_Risky)
      shiny::validate(shiny::need(nrow(risky_only) > 0, "Zero risky events recorded for this driver."))

      bin_min <- as.numeric(input$bin_minutes %||% "2")
      bin_sec <- bin_min * 60

      binned <- risky_only |>
        dplyr::mutate(
          Bin_Idx = floor(.data$Elapsed_Sec / bin_sec),
          Bin_Label = sprintf("%d-%dm", as.integer(.data$Bin_Idx * bin_min), as.integer((.data$Bin_Idx + 1) * bin_min))
        )
      ordered_bins <- binned |>
        dplyr::distinct(.data$Bin_Idx, .data$Bin_Label) |>
        dplyr::arrange(.data$Bin_Idx) |>
        dplyr::pull("Bin_Label")

      heat_df <- binned |>
        dplyr::mutate(Bin_Label = factor(.data$Bin_Label, levels = ordered_bins)) |>
        dplyr::count(.data$Behavior, .data$Bin_Label, name = "Events") |>
        tidyr::complete(
          Behavior = factor(RISKY_BEHAVIORS, levels = RISKY_BEHAVIORS),
          Bin_Label = factor(ordered_bins, levels = ordered_bins),
          fill = list(Events = 0L)
        ) |>
        dplyr::mutate(
          Behavior = factor(.data$Behavior, levels = rev(RISKY_BEHAVIORS)),
          Tip = sprintf("<b>%s</b><br>Window: %s<br>Events: %d", .data$Behavior, .data$Bin_Label, .data$Events)
        )

      p <- ggplot2::ggplot(
        heat_df,
        ggplot2::aes(x = .data$Bin_Label, y = .data$Behavior, fill = .data$Events, text = .data$Tip)
      ) +
        ggplot2::geom_tile(color = "#FFFFFF", linewidth = 0.8) +
        ggplot2::scale_fill_gradient(low = "#F5F5F2", high = "#DC2626") +
        ggplot2::labs(x = "Elapsed Session Window", y = NULL, fill = "Events") +
        theme_dms()

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # Completed Sessions Table
    output$completed_sessions_table <- DT::renderDT({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed sessions available for the current filters."))

      chks <- filtered_checks()
      summary_df <- compute_session_summary(df, identity_checks_df = chks) |>
        dplyr::select(
          "Recency",
          "Session_ID",
          Date = "Start_Fmt",
          Duration = "Duration_Fmt",
          `Dist (km)` = "Distance_Km",
          `Avg km/h` = "Avg_Speed_Kmh",
          "Alert_Count",
          `Risky %` = "Risky_Pct",
          `Mean EAR` = "Mean_EAR",
          `Safety Score` = "Safety_Score",
          "Grade",
          `Identity Match %` = "Identity_Match_Pct"
        )

      dms_datatable(summary_df, page_length = 10) |>
        DT::formatStyle(
          "Recency",
          backgroundColor = DT::styleEqual(c("Latest", "Previous", "Earlier"), c("#111111", "#ECECE8", "#FFFFFF")),
          color = DT::styleEqual(c("Latest", "Previous", "Earlier"), c("#FFFFFF", "#111111", "#52524E")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Safety Score",
          backgroundColor = DT::styleInterval(c(60, 80), c("#FEF2F2", "#F5F5F2", "#FFFFFF")),
          color = DT::styleInterval(60, c("#B91C1C", "#111111")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Identity Match %",
          color = DT::styleInterval(95, c("#B91C1C", "#15803D")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Alert_Count",
          color = DT::styleInterval(0, c("#52524E", "#B91C1C")),
          fontWeight = "bold"
        )
    })
  })
}
