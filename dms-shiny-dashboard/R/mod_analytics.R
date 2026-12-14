# Tab 4 (Consolidated): Analytics & Validation — Drowsiness/Unsafe, Confidence, Model Evaluation

mod_analytics_ui <- function(id) {
  ns <- shiny::NS(id)

  bslib::navset_card_underline(
    id = ns("analytics_subtabs"),
    full_screen = TRUE,

    # --- SUB-TAB 1: Drowsiness & Unsafe Actions ---
    bslib::nav_panel(
      "Drowsiness & Unsafe Actions",
      value = "drowsy_unsafe",
      bslib::layout_columns(
        col_widths = c(7, 5),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header(
            bslib::layout_columns(
              col_widths = c(8, 4),
              shiny::span("Drowsiness & Distraction per Session"),
              shiny::selectInput(
                ns("dd_metric"),
                label = NULL,
                choices = c(
                  "Episode Count" = "count",
                  "Total Duration (s)" = "duration",
                  "Duration Histogram" = "histogram"
                ),
                selected = "count",
                width = "180px",
                selectize = FALSE
              )
            )
          ),
          plotly::plotlyOutput(ns("dd_chart"), height = "340px")
        ),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header("Unsafe Actions per Session"),
          plotly::plotlyOutput(ns("unsafe_bar"), height = "340px")
        )
      )
    ),

    # --- SUB-TAB 2: Confidence Analysis ---
    bslib::nav_panel(
      "Confidence Analysis",
      value = "confidence",
      shiny::div(
        class = "dms-stack",
        bslib::card(
          bslib::card_body(
            bslib::layout_columns(
              col_widths = c(5, 7),
              shiny::sliderInput(
                ns("conf_ref_line"),
                "Confidence Reference Threshold",
                min = 0.0,
                max = 1.0,
                value = 0.75,
                step = 0.05
              ),
              shiny::div(
                class = "d-flex align-items-center small text-muted pt-2",
                "Sets the dashed threshold line on the distribution plot and flags low-confidence predictions in the summary table."
              )
            )
          )
        ),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header("Confidence Distribution by Behavior"),
          plotly::plotlyOutput(ns("confidence_violin"), height = "340px")
        ),
        bslib::card(
          bslib::card_header("Confidence Summary Statistics"),
          DT::DTOutput(ns("confidence_stats_table"))
        )
      )
    ),

    # --- SUB-TAB 3: Model Evaluation ---
    bslib::nav_panel(
      "Model Evaluation",
      value = "eval",
      shiny::div(
        class = "dms-stack",
        bslib::card(
          bslib::card_body(
            bslib::layout_columns(
              col_widths = c(5, 3, 4),
              shiny::fileInput(
                ns("eval_file"),
                "Upload Labeled Evaluation CSV (.csv / .db)",
                accept = c(".csv", ".db", ".sqlite")
              ),
              shiny::div(
                class = "d-flex align-items-end pb-3",
                shiny::actionButton(ns("reset_eval"), "Load Default labeled_eval.csv", class = "btn-outline-dark btn-sm")
              ),
              shiny::div(
                class = "d-flex align-items-end pb-3 text-muted small dms-mono",
                shiny::textOutput(ns("eval_status"))
              )
            )
          )
        ),
        shiny::div(
          class = "dms-kpi-grid",
          style = "grid-template-columns: repeat(4, minmax(0, 1fr));",
          shiny::div(
            class = "dms-kpi-card",
            shiny::div("Overall Accuracy", class = "dms-kpi-label"),
            shiny::div(shiny::textOutput(ns("eval_acc")), class = "dms-kpi-value")
          ),
          shiny::div(
            class = "dms-kpi-card",
            shiny::div("Macro Precision", class = "dms-kpi-label"),
            shiny::div(shiny::textOutput(ns("eval_prec")), class = "dms-kpi-value")
          ),
          shiny::div(
            class = "dms-kpi-card",
            shiny::div("Macro Recall", class = "dms-kpi-label"),
            shiny::div(shiny::textOutput(ns("eval_rec")), class = "dms-kpi-value")
          ),
          shiny::div(
            class = "dms-kpi-card",
            shiny::div("Macro F1-Score", class = "dms-kpi-label"),
            shiny::div(shiny::textOutput(ns("eval_f1")), class = "dms-kpi-value")
          )
        ),
        bslib::layout_columns(
          col_widths = c(6, 6),
          bslib::card(
            full_screen = TRUE,
            bslib::card_header("Confusion Matrix (Count & Row %)"),
            plotly::plotlyOutput(ns("confusion_heatmap"), height = "360px")
          ),
          bslib::card(
            full_screen = TRUE,
            bslib::card_header("Per-Class Precision, Recall & F1-Score"),
            plotly::plotlyOutput(ns("per_class_bars"), height = "360px")
          )
        ),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header(
            bslib::layout_columns(
              col_widths = c(9, 3),
              shiny::span("High-Confidence Misclassifications (Ground Truth != Predicted)"),
              shiny::checkboxInput(ns("show_errors_only"), "Violations Only", value = FALSE)
            )
          ),
          DT::DTOutput(ns("error_table"))
        )
      )
    ),

    # --- SUB-TAB 4: Fatigue Modeling & What-If Simulator ---
    bslib::nav_panel(
      "Fatigue Modeling & Policy Simulator",
      value = "modeling",
      bslib::layout_columns(
        col_widths = c(6, 6),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header(
            shiny::div(
              class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
              shiny::span("R LOESS Fatigue Drift Model (EAR vs. Drive Time)"),
              shiny::div(class = "small dms-mono text-muted", shiny::textOutput(ns("fatigue_slope_txt"), inline = TRUE))
            )
          ),
          plotly::plotlyOutput(ns("fatigue_loess"), height = "340px")
        ),
        bslib::card(
          full_screen = TRUE,
          bslib::card_header(
            shiny::div(
              class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
              shiny::span("Interactive Scoring Policy (What-If) Simulator"),
              shiny::div(class = "small dms-mono fw-semibold", shiny::textOutput(ns("sim_score_txt"), inline = TRUE))
            )
          ),
          bslib::card_body(
            bslib::layout_columns(
              col_widths = c(4, 4, 4),
              shiny::sliderInput(ns("w_drowsy"), "Drowsy Penalty", min = 0.5, max = 6.0, value = 2.5, step = 0.5),
              shiny::sliderInput(ns("w_phone"), "Phone Penalty", min = 0.5, max = 6.0, value = 2.0, step = 0.5),
              shiny::sliderInput(ns("w_distracted"), "Distracted Penalty", min = 0.5, max = 6.0, value = 1.4, step = 0.2)
            ),
            plotly::plotlyOutput(ns("sim_deduction_bar"), height = "250px")
          )
        )
      )
    )
  )
}

mod_analytics_server <- function(id, filtered_data, confidence_threshold = NULL) {
  shiny::moduleServer(id, function(input, output, session) {

    if (!is.null(confidence_threshold)) {
      shiny::observeEvent(confidence_threshold(), {
        val <- confidence_threshold()
        if (!is.null(val) && !is.na(val) && val > 0) {
          shiny::updateSliderInput(session, "conf_ref_line", value = val)
        }
      }, ignoreInit = TRUE)
    }

    # ============================================================
    # SUB-TAB: Drowsiness & Unsafe Actions
    # ============================================================

    output$dd_chart <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No detections match the active filters."))

      metric <- input$dd_metric %||% "count"
      target_behs <- c("Drowsy", "Distracted")

      if (metric == "histogram") {
        eps <- extract_episodes(df, target_behaviors = target_behs)
        shiny::validate(shiny::need(nrow(eps) > 0, "No Drowsy or Distracted episodes to plot."))

        p <- ggplot2::ggplot(
          eps,
          ggplot2::aes(x = .data$Duration_Sec, fill = .data$Behavior)
        ) +
          ggplot2::geom_histogram(
            bins = 15,
            position = "identity",
            alpha = 0.72,
            color = "#FFFFFF"
          ) +
          ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS[target_behs]) +
          ggplot2::labs(
            x = "Episode Duration (sec)",
            y = "Episode Count",
            fill = "Behavior"
          ) +
          theme_dms()

        dms_ggplotly(p, tooltip = c("x", "y", "fill")) |>
          plotly::config(displayModeBar = "hover", displaylogo = FALSE)
      } else {
        eps <- extract_episodes(df, target_behaviors = target_behs)
        shiny::validate(shiny::need(nrow(eps) > 0, "No Drowsy or Distracted episodes in filtered data."))

        if (metric == "count") {
          summary_eps <- eps |>
            dplyr::group_by(.data$Session_ID, .data$Behavior) |>
            dplyr::summarise(Value = dplyr::n(), .groups = "drop") |>
            dplyr::mutate(Metric_Label = "Episodes")
          y_lab <- "Episode Count"
        } else {
          summary_eps <- eps |>
            dplyr::group_by(.data$Session_ID, .data$Behavior) |>
            dplyr::summarise(Value = round(sum(.data$Duration_Sec, na.rm = TRUE), 1), .groups = "drop") |>
            dplyr::mutate(Metric_Label = "Total Duration (s)")
          y_lab <- "Total Duration (sec)"
        }

        summary_eps <- summary_eps |>
          dplyr::mutate(
            Tip = sprintf(
              "<b>%s - %s</b><br>%s: %.1f",
              .data$Session_ID, .data$Behavior, .data$Metric_Label, .data$Value
            )
          )

        p <- ggplot2::ggplot(
          summary_eps,
          ggplot2::aes(x = .data$Session_ID, y = .data$Value, fill = .data$Behavior, text = .data$Tip)
        ) +
          ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.7), width = 0.6) +
          ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS[target_behs]) +
        ggplot2::labs(x = "Completed Session", y = y_lab, fill = "Behavior") +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))

        dms_ggplotly(p, tooltip = "text") |>
          plotly::config(displayModeBar = "hover", displaylogo = FALSE)
      }
    })

    output$unsafe_bar <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No detections match the active filters."))

      sub <- df |>
        dplyr::filter(as.character(.data$Behavior) %in% UNSAFE_ACTION_BEHAVIORS)
      shiny::validate(shiny::need(nrow(sub) > 0, "No Using Phone, Eating, or Drinking events in filtered data."))

      agg <- sub |>
        dplyr::count(.data$Session_ID, .data$Behavior, name = "Count") |>
        dplyr::mutate(
          Tip = sprintf("<b>%s</b><br>%s: %d", .data$Session_ID, .data$Behavior, .data$Count)
        )

      p <- ggplot2::ggplot(
        agg,
        ggplot2::aes(x = .data$Session_ID, y = .data$Count, fill = .data$Behavior, text = .data$Tip)
      ) +
        ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.72), width = 0.62) +
        ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS[UNSAFE_ACTION_BEHAVIORS]) +
        ggplot2::labs(x = "Completed Session", y = "Event Count", fill = "Action") +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    # ============================================================
    # SUB-TAB: Confidence Analysis
    # ============================================================

    output$confidence_violin <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No detections match the active filters."))
      shiny::validate(shiny::need(any(!is.na(df$Confidence)), "No numeric Confidence values available."))

      thresh <- if (is.null(input$conf_ref_line) || is.na(input$conf_ref_line)) 0.75 else input$conf_ref_line

      p <- ggplot2::ggplot(
        df,
        ggplot2::aes(x = .data$Behavior, y = .data$Confidence, fill = .data$Behavior)
      ) +
        ggplot2::geom_violin(alpha = 0.30, color = NA, trim = TRUE) +
        ggplot2::geom_boxplot(width = 0.15, outlier.size = 1.2, color = "#111111", alpha = 0.85) +
        ggplot2::geom_hline(
          yintercept = thresh,
          linetype = "dashed",
          color = "#111111",
          linewidth = 0.65
        ) +
        ggplot2::scale_fill_manual(values = BEHAVIOR_COLORS, drop = FALSE) +
        ggplot2::scale_y_continuous(limits = c(0, 1.02)) +
        ggplot2::labs(x = NULL, y = "Detection Confidence", fill = "Behavior") +
        theme_dms() +
        ggplot2::theme(legend.position = "none")

      dms_ggplotly(p, tooltip = c("x", "y")) |>
        plotly::layout(showlegend = FALSE) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    output$confidence_stats_table <- DT::renderDT({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No data available."))
      shiny::validate(shiny::need(any(!is.na(df$Confidence)), "No Confidence values."))

      thresh <- if (is.null(input$conf_ref_line) || is.na(input$conf_ref_line)) 0.75 else input$conf_ref_line

      stats_df <- df |>
        dplyr::group_by(.data$Behavior) |>
        dplyr::summarise(
          N = dplyr::n(),
          Mean = round(mean(.data$Confidence, na.rm = TRUE), 3),
          Median = round(stats::median(.data$Confidence, na.rm = TRUE), 3),
          IQR = round(stats::IQR(.data$Confidence, na.rm = TRUE), 3),
          `Below Threshold (%)` = round(100 * mean(.data$Confidence < thresh, na.rm = TRUE), 1),
          .groups = "drop"
        ) |>
        dplyr::arrange(.data$Mean)

      dms_datatable(stats_df, page_length = 6) |>
        DT::formatStyle(
          "Below Threshold (%)",
          color = DT::styleInterval(20, c("#15803D", "#B91C1C")),
          fontWeight = "bold"
        )
    })

    # ============================================================
    # SUB-TAB: Model Evaluation
    # ============================================================

    eval_state <- shiny::reactiveVal(list(ok = FALSE, data = NULL, message = "Loading default evaluation dataset..."))

    load_default_eval <- function() {
      if (file.exists(DEFAULT_EVAL_PATH)) {
        res <- load_dms_file(DEFAULT_EVAL_PATH, require_ground_truth = TRUE)
        eval_state(res)
      } else {
        eval_state(list(ok = FALSE, data = NULL, message = paste0("Default file not found: ", DEFAULT_EVAL_PATH)))
      }
    }

    load_default_eval()

    shiny::observeEvent(input$eval_file, {
      req_file <- input$eval_file
      res <- load_dms_file(req_file$datapath, require_ground_truth = TRUE, original_name = req_file$name)
      eval_state(res)
    })

    shiny::observeEvent(input$reset_eval, {
      load_default_eval()
    })

    eval_df <- shiny::reactive({
      st <- eval_state()
      shiny::validate(shiny::need(isTRUE(st$ok) && !is.null(st$data) && nrow(st$data) > 0, st$message %||% "No labeled dataset loaded."))
      st$data
    })

    eval_metrics <- shiny::reactive({
      df <- eval_df()
      m <- compute_eval_metrics(df)
      shiny::validate(shiny::need(!is.null(m), "Could not compute evaluation metrics on this dataset."))
      m
    })

    output$eval_status <- shiny::renderText({
      st <- eval_state()
      if (!isTRUE(st$ok)) {
        return(st$message %||% "Invalid evaluation file")
      }
      sprintf(
        "Loaded %d labeled samples (%s)",
        nrow(st$data),
        if (HAS_YARDSTICK) "yardstick" else "dplyr fallback"
      )
    })

    output$eval_acc <- shiny::renderText({
      st <- eval_state()
      if (!isTRUE(st$ok)) return("--")
      m <- compute_eval_metrics(st$data)
      if (is.null(m)) return("--")
      sprintf("%.2f%%", 100 * m$accuracy)
    })

    output$eval_prec <- shiny::renderText({
      st <- eval_state()
      if (!isTRUE(st$ok)) return("--")
      m <- compute_eval_metrics(st$data)
      if (is.null(m)) return("--")
      sprintf("%.2f%%", 100 * m$macro_precision)
    })

    output$eval_rec <- shiny::renderText({
      st <- eval_state()
      if (!isTRUE(st$ok)) return("--")
      m <- compute_eval_metrics(st$data)
      if (is.null(m)) return("--")
      sprintf("%.2f%%", 100 * m$macro_recall)
    })

    output$eval_f1 <- shiny::renderText({
      st <- eval_state()
      if (!isTRUE(st$ok)) return("--")
      m <- compute_eval_metrics(st$data)
      if (is.null(m)) return("--")
      sprintf("%.2f%%", 100 * m$macro_f1)
    })

    output$confusion_heatmap <- plotly::renderPlotly({
      m <- eval_metrics()
      cm_df <- m$confusion_df |>
        dplyr::mutate(
          TextColor = dplyr::if_else(.data$Row_Pct >= 55, "#FFFFFF", "#111111"),
          Tip = sprintf(
            "<b>True: %s</b><br>Predicted: %s<br>Count: %d (%.1f%%)",
            .data$Truth, .data$Prediction, .data$Count, .data$Row_Pct
          )
        )

      p <- ggplot2::ggplot(
        cm_df,
        ggplot2::aes(x = .data$Prediction, y = .data$Truth, fill = .data$Row_Pct, text = .data$Tip)
      ) +
        ggplot2::geom_tile(color = "#FFFFFF", linewidth = 0.8) +
        ggplot2::geom_text(
          ggplot2::aes(label = .data$Label, color = .data$TextColor),
          family = "IBM Plex Mono",
          size = 3.0,
          show.legend = FALSE
        ) +
        ggplot2::scale_color_identity() +
        ggplot2::scale_fill_gradient(low = "#F5F5F2", high = "#111111", limits = c(0, 100)) +
        ggplot2::labs(x = "Predicted Behavior", y = "Ground Truth", fill = "Row %") +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    output$per_class_bars <- plotly::renderPlotly({
      m <- eval_metrics()
      long_df <- m$per_class |>
        tidyr::pivot_longer(
          cols = c("Precision", "Recall", "F1"),
          names_to = "Metric",
          values_to = "Score"
        ) |>
        dplyr::mutate(
          Tip = sprintf("<b>%s</b><br>%s: %.1f%%<br>Support: %d", .data$Class, .data$Metric, 100 * .data$Score, .data$Support)
        )

      p <- ggplot2::ggplot(
        long_df,
        ggplot2::aes(x = .data$Class, y = .data$Score, fill = .data$Metric, text = .data$Tip)
      ) +
        ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.72), width = 0.62) +
        ggplot2::scale_y_continuous(labels = scales::percent_format(accuracy = 1), limits = c(0, 1.05)) +
        ggplot2::scale_fill_manual(values = c("Precision" = "#111111", "Recall" = "#2563EB", "F1" = "#82827C")) +
        ggplot2::labs(x = NULL, y = "Score", fill = "Metric") +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    output$error_table <- DT::renderDT({
      df <- eval_df()
      show_violations_only <- isTRUE(input$show_errors_only)

      if (show_violations_only) {
        errors <- df |>
          dplyr::filter(
            as.character(.data$Ground_Truth) != as.character(.data$Behavior),
            as.character(.data$Ground_Truth) %in% RISKY_BEHAVIORS
          ) |>
          dplyr::arrange(dplyr::desc(.data$Confidence)) |>
          dplyr::select(
            "Session_ID",
            "Timestamp",
            "Ground_Truth",
            Predicted = "Behavior",
            "Confidence",
            "EAR",
            "Head_Pose"
          )
      } else {
        errors <- df |>
          dplyr::filter(as.character(.data$Ground_Truth) != as.character(.data$Behavior)) |>
          dplyr::arrange(dplyr::desc(.data$Confidence)) |>
          dplyr::select(
            "Session_ID",
            "Timestamp",
            "Ground_Truth",
            Predicted = "Behavior",
            "Confidence",
            "EAR",
            "Head_Pose"
          )
      }

      shiny::validate(shiny::need(nrow(errors) > 0, "Zero misclassifications found! 100% accuracy on this dataset."))

      dms_datatable(errors, page_length = 8) |>
        DT::formatStyle(
          "Confidence",
          color = DT::styleInterval(0.85, c("#52524E", "#B91C1C")),
          fontWeight = "bold"
        )
    })

    # ============================================================
    # SUB-TAB: Fatigue Modeling & What-If Simulator
    # ============================================================

    fatigue_fit <- shiny::reactive({
      df <- filtered_data()
      sub <- df |>
        dplyr::filter(!is.na(.data$EAR), !is.na(.data$Elapsed_Sec)) |>
        dplyr::mutate(Elapsed_Min = .data$Elapsed_Sec / 60.0)
      if (nrow(sub) < 4 || length(unique(sub$Elapsed_Min)) < 3) return(NULL)
      fit <- stats::lm(EAR ~ Elapsed_Min, data = sub)
      coefs <- summary(fit)$coefficients
      if (!("Elapsed_Min" %in% rownames(coefs))) return(NULL)
      slope_10m <- unname(stats::coef(fit)[["Elapsed_Min"]]) * 10.0
      p_val <- coefs["Elapsed_Min", "Pr(>|t|)"]
      list(data = sub, slope_10m = slope_10m, p_val = p_val, r2 = summary(fit)$r.squared)
    })

    output$fatigue_slope_txt <- shiny::renderText({
      f <- fatigue_fit()
      if (is.null(f)) return("Need >= 4 EAR samples")
      sprintf("10-min Drift: %+.4f EAR | R2: %.3f | p = %.3g", f$slope_10m, f$r2, f$p_val)
    })

    output$fatigue_loess <- plotly::renderPlotly({
      f <- fatigue_fit()
      shiny::validate(shiny::need(!is.null(f), "Insufficient EAR data to fit fatigue trend."))
      sub <- f$data
      method_use <- if (length(unique(sub$Elapsed_Min)) >= 8) "loess" else "lm"

      p <- ggplot2::ggplot(sub, ggplot2::aes(x = .data$Elapsed_Min, y = .data$EAR)) +
        ggplot2::geom_point(ggplot2::aes(color = .data$Behavior), alpha = 0.55, size = 1.6) +
        ggplot2::geom_smooth(method = method_use, se = TRUE, color = "#111111", fill = "#D4D4CE", linewidth = 0.9) +
        ggplot2::geom_hline(yintercept = DEFAULT_EAR_THRESHOLD, linetype = "dashed", color = "#DC2626", linewidth = 0.7) +
        ggplot2::scale_color_manual(values = BEHAVIOR_COLORS, drop = FALSE) +
        ggplot2::labs(x = "Elapsed Drive Time (min)", y = "Eye Aspect Ratio (EAR)", color = "Behavior") +
        theme_dms()

      dms_ggplotly(p) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })

    sim_results <- shiny::reactive({
      df <- filtered_data()
      shiny::req(nrow(df) > 0)
      base_ds <- compute_driver_score(df)
      bd <- base_ds$breakdown
      if (nrow(bd) == 0) {
        return(list(base = base_ds$score, sim = base_ds$score, grade = base_ds$grade, df = tibble::tibble()))
      }

      blocks_10m <- max(sum(df$Duration_Sec, na.rm = TRUE) / 600, 0.5)
      mults <- c(
        "Drowsy" = (input$w_drowsy %||% 2.5) / 2.5,
        "Using Phone" = (input$w_phone %||% 2.0) / 2.0,
        "Distracted" = (input$w_distracted %||% 1.4) / 1.4
      )

      sim_bd <- bd |>
        dplyr::rowwise() |>
        dplyr::mutate(
          mult = if (.data$Behavior %in% names(mults)) mults[[.data$Behavior]] else 1.0,
          Sim_Deduction = round(.data$Score_Deduction * .data$mult, 1)
        ) |>
        dplyr::ungroup()

      sim_score <- round(max(0, min(100, 100 - sum(sim_bd$Sim_Deduction, na.rm = TRUE))), 1)
      list(
        base = base_ds$score,
        sim = sim_score,
        grade = score_to_grade(sim_score),
        df = sim_bd
      )
    })

    output$sim_score_txt <- shiny::renderText({
      df <- filtered_data()
      if (nrow(df) == 0) return("--")
      sr <- sim_results()
      sprintf("Baseline: %.1f -> Simulated: %.1f (Grade %s | %+.1f pts)",
              sr$base, sr$sim, sr$grade, sr$sim - sr$base)
    })

    output$sim_deduction_bar <- plotly::renderPlotly({
      df <- filtered_data()
      shiny::validate(shiny::need(nrow(df) > 0, "No completed telemetry available."))
      sr <- sim_results()
      shiny::validate(shiny::need(nrow(sr$df) > 0, "Zero violations — simulated score remains 100.0."))

      long_df <- sr$df |>
        dplyr::select("Behavior", Baseline = "Score_Deduction", Simulated = "Sim_Deduction") |>
        tidyr::pivot_longer(cols = c("Baseline", "Simulated"), names_to = "Policy", values_to = "Points") |>
        dplyr::mutate(Tip = sprintf("<b>%s</b> (%s)<br>Deduction: %.1f pts", .data$Behavior, .data$Policy, .data$Points))

      p <- ggplot2::ggplot(long_df, ggplot2::aes(x = .data$Behavior, y = .data$Points, fill = .data$Policy, text = .data$Tip)) +
        ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.72), width = 0.62) +
        ggplot2::scale_fill_manual(values = c("Baseline" = "#82827C", "Simulated" = "#DC2626")) +
        ggplot2::labs(x = NULL, y = "Score Deduction (pts)", fill = NULL) +
        theme_dms() +
        ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))

      dms_ggplotly(p, tooltip = "text") |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })
  })
}