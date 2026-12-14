# View B: Driver Directory (Landing Page After Employer Login)

mod_directory_ui <- function(id) {
  ns <- shiny::NS(id)

  shiny::div(
    class = "dms-directory-shell",

    # Top Header Bar
    shiny::tags$header(
      class = "dms-dir-topbar",
      shiny::div(
        shiny::div("DMS // EMPLOYER PORTAL", class = "dms-brand-mono"),
        shiny::div(
          "Completed Driving History & Verified Identity Directory",
          class = "dms-page-sub"
        )
      ),
      shiny::div(
        class = "dms-topbar-actions",
        shiny::div(
          class = "dms-status-tag",
          shiny::textOutput(ns("employer_badge"), inline = TRUE)
        ),
        shiny::actionButton(
          ns("refresh_btn"),
          "Refresh",
          class = "btn-outline-dark btn-sm dms-btn-upper"
        ),
        shiny::actionButton(
          ns("signout_btn"),
          "Sign Out",
          class = "btn-dark btn-sm dms-btn-upper"
        )
      )
    ),

    shiny::uiOutput(ns("api_error_banner")),

    # Top Pool KPI Row (4 clean value_box cards)
    bslib::layout_columns(
      col_widths = c(3, 3, 3, 3),
      bslib::value_box(
        title = "Evaluated Drivers",
        value = shiny::textOutput(ns("kpi_driver_count"), inline = TRUE),
        p = "Matching current filters"
      ),
      bslib::value_box(
        title = "Pool Avg Safety Score",
        value = shiny::textOutput(ns("kpi_avg_score"), inline = TRUE),
        p = "Completed drives only"
      ),
      bslib::value_box(
        title = "High-Risk Drivers",
        value = shiny::textOutput(ns("kpi_high_risk"), inline = TRUE),
        p = "Safety Score < 70"
      ),
      bslib::value_box(
        title = "Identity-Flagged Drivers",
        value = shiny::textOutput(ns("kpi_id_flagged"), inline = TRUE),
        p = "SFace mismatches > 0"
      )
    ),

    # Compact Horizontal Filter Strip
    bslib::card(
      class = "mt-3",
      bslib::card_body(
        bslib::layout_columns(
          col_widths = c(3, 3, 2, 2, 2),
          shiny::selectInput(
            ns("filter_scope"),
            "Fleet Scope",
            choices = c(
              "My Fleet + Open Pool" = "my_and_open",
              "My Fleet Only" = "my_fleet",
              "Open Pool (Unassigned)" = "open_pool",
              "All Network Drivers" = "all"
            ),
            selected = "my_and_open",
            selectize = FALSE
          ),
          shiny::textInput(
            ns("filter_search"),
            "Search (Name / License / Fleet)",
            placeholder = "e.g. Marcus or NorthStar"
          ),
          shiny::sliderInput(
            ns("filter_min_score"),
            "Min Safety Score",
            min = 0,
            max = 100,
            value = 0,
            step = 5
          ),
          shiny::sliderInput(
            ns("filter_min_exp"),
            "Min Experience (Yrs)",
            min = 0,
            max = 20,
            value = 0,
            step = 1
          ),
          shiny::sliderInput(
            ns("filter_min_id"),
            "Min ID Match (%)",
            min = 0,
            max = 100,
            value = 0,
            step = 5
          )
        )
      )
    ),

    # Driver Directory Table
    bslib::card(
      class = "mt-3",
      bslib::card_header(
        shiny::div(
          class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
          shiny::span("Candidate Driver Directory (Click a row to evaluate)"),
          shiny::actionButton(
            ns("inspect_btn"),
            "Inspect Selected Driver",
            class = "btn-dark btn-sm dms-btn-upper"
          )
        )
      ),
      bslib::card_body(
        DT::DTOutput(ns("directory_table"))
      )
    ),

    # Head-to-Head 6-Axis Candidate Comparison Radar
    bslib::card(
      class = "mt-3",
      full_screen = TRUE,
      bslib::card_header(
        shiny::div(
          class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
          shiny::span("Head-to-Head Candidate Comparison (6-Axis Safety Radar)"),
          shiny::div(class = "small fw-semibold dms-mono", shiny::textOutput(ns("compare_recommendation"), inline = TRUE))
        )
      ),
      bslib::card_body(
        bslib::layout_columns(
          col_widths = c(4, 8),
          shiny::div(
            shiny::selectizeInput(
              ns("compare_drivers"),
              "Select Candidates to Compare (up to 4)",
              choices = NULL,
              multiple = TRUE,
              options = list(maxItems = 4)
            ),
            shiny::p(
              class = "small text-muted mb-2",
              "Compares completed-session safety score, compliant driving share, drowsiness/distraction avoidance, hands-free compliance, and SFace identity integrity."
            ),
            DT::DTOutput(ns("compare_table"))
          ),
          plotly::plotlyOutput(ns("compare_radar"), height = "340px")
        )
      )
    )
  )
}

mod_directory_server <- function(id, auth_user, on_select_driver, on_signout) {
  shiny::moduleServer(id, function(input, output, session) {
    refresh_tick <- shiny::reactiveVal(0L)

    shiny::observeEvent(input$refresh_btn, {
      refresh_tick(refresh_tick() + 1L)
    })

    shiny::observeEvent(input$signout_btn, {
      on_signout()
    })

    output$employer_badge <- shiny::renderText({
      u <- auth_user()
      if (is.null(u)) return("EMPLOYER")
      comp <- u$company_name %||% ""
      if (nzchar(comp)) {
        sprintf("%s (%s)", u$full_name %||% u$email, comp)
      } else {
        as.character(u$full_name %||% u$email)
      }
    })

    drivers_res <- shiny::reactive({
      u <- auth_user()
      shiny::req(!is.null(u))
      refresh_tick()

      api_get_drivers(
        search             = input$filter_search,
        min_score          = input$filter_min_score,
        min_experience     = input$filter_min_exp,
        min_identity_match = input$filter_min_id,
        scope              = input$filter_scope %||% "my_and_open",
        user_id            = u$id
      )
    })

    output$api_error_banner <- shiny::renderUI({
      res <- drivers_res()
      if (isTRUE(res$ok)) return(NULL)
      shiny::div(
        class = "dms-inline-alert dms-inline-alert-danger mt-3",
        shiny::strong("API CONNECTION ERROR: "),
        res$message %||% "Unable to reach FastAPI backend."
      )
    })

    drivers_df <- shiny::reactive({
      res <- drivers_res()
      if (!isTRUE(res$ok) || is.null(res$data)) {
        return(empty_drivers_tibble())
      }
      res$data
    })

    # Pool KPIs
    output$kpi_driver_count <- shiny::renderText({
      df <- drivers_df()
      as.character(nrow(df))
    })

    output$kpi_avg_score <- shiny::renderText({
      df <- drivers_df()
      valid <- df$safety_score[!is.na(df$safety_score)]
      if (length(valid) == 0) return("--")
      sprintf("%.1f / 100", mean(valid))
    })

    output$kpi_high_risk <- shiny::renderText({
      df <- drivers_df()
      cnt <- sum(!is.na(df$safety_score) & df$safety_score < 70)
      as.character(cnt)
    })

    output$kpi_id_flagged <- shiny::renderText({
      df <- drivers_df()
      cnt <- sum(df$identity_mismatches > 0, na.rm = TRUE)
      as.character(cnt)
    })

    # Driver Directory Table
    output$directory_table <- DT::renderDT({
      df <- drivers_df()
      shiny::validate(shiny::need(
        nrow(df) > 0,
        "No evaluated drivers match the active filters (or backend is offline)."
      ))

      avatar_col <- vapply(seq_len(nrow(df)), function(i) {
        safe_driver_avatar_html(df$profile_image[[i]], df$full_name[[i]], "dms-avatar-thumb")
      }, character(1))

      display_df <- df |>
        dplyr::transmute(
          `Profile`            = avatar_col,
          `Full Name`          = htmltools::htmlEscape(.data$full_name),
          `Employer / Fleet`   = htmltools::htmlEscape(.data$employers_label),
          `License ID`         = htmltools::htmlEscape(.data$license_number),
          `Exp (Yrs)`          = .data$years_experience,
          `Medical`            = .data$medical_status,
          `BP (mmHg)`          = htmltools::htmlEscape(.data$latest_bp),
          `Drives`             = .data$completed_sessions,
          `Drive Time`         = .data$drive_time_fmt,
          `Safety Score`       = .data$safety_score,
          `Grade`              = .data$grade,
          `ID Match %`         = .data$identity_match_pct,
          `Mismatches`         = .data$identity_mismatches,
          `Top Violation`      = htmltools::htmlEscape(.data$top_violation)
        )

      DT::datatable(
        display_df,
        rownames = FALSE,
        escape = FALSE,
        selection = "single",
        class = "cell-border stripe hover compact",
        options = list(
          pageLength = 12,
          scrollX = TRUE,
          autoWidth = FALSE,
          dom = "ftip",
          columnDefs = list(
            list(orderable = FALSE, searchable = FALSE, targets = 0L, width = "48px")
          )
        )
      ) |>
        DT::formatStyle(
          "Safety Score",
          color = DT::styleInterval(c(70, 90), c("#B91C1C", "#111111", "#15803D")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Grade",
          color = DT::styleEqual(c("A", "B", "C", "D", "F"), c("#15803D", "#111111", "#B45309", "#B91C1C", "#B91C1C")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "ID Match %",
          color = DT::styleInterval(95, c("#B91C1C", "#15803D")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Medical",
          color = DT::styleEqual(
            c("FIT", "CAUTION", "HOLD", "EXPIRED", "UNRECORDED"),
            c("#15803D", "#B45309", "#B91C1C", "#B91C1C", "#475569")
          ),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Mismatches",
          color = DT::styleInterval(0, c("#52524E", "#B91C1C")),
          fontWeight = "bold"
        )
    })

    # Inspect via row click or Inspect button
    shiny::observeEvent(input$directory_table_rows_selected, {
      idx <- input$directory_table_rows_selected
      df <- drivers_df()
      if (length(idx) == 1 && idx >= 1 && idx <= nrow(df)) {
        on_select_driver(df$driver_id[[idx]])
      }
    }, ignoreInit = TRUE)

    shiny::observeEvent(input$inspect_btn, {
      idx <- input$directory_table_rows_selected
      df <- drivers_df()
      if (length(idx) == 1 && idx >= 1 && idx <= nrow(df)) {
        on_select_driver(df$driver_id[[idx]])
      } else {
        shiny::showNotification("Select a driver row in the table first.", type = "warning")
      }
    })

    # Head-to-Head Candidate Comparison Radar
    shiny::observeEvent(drivers_df(), {
      df <- drivers_df()
      eligible <- df |> dplyr::filter(.data$completed_sessions > 0)
      if (nrow(eligible) == 0) {
        shiny::updateSelectizeInput(session, "compare_drivers", choices = character(0), selected = character(0))
        return()
      }
      ch <- stats::setNames(
        as.character(eligible$driver_id),
        sprintf("%s (%s)", eligible$full_name, eligible$grade)
      )
      ordered <- eligible |> dplyr::arrange(dplyr::desc(.data$safety_score))
      default_sel <- as.character(utils::head(ordered$driver_id, 3))
      shiny::updateSelectizeInput(session, "compare_drivers", choices = ch, selected = default_sel)
    })

    compare_profiles <- shiny::reactive({
      u <- auth_user()
      sel <- input$compare_drivers
      shiny::req(!is.null(u), length(sel) >= 1)
      num_or_zero <- function(val) {
        if (is.null(val) || length(val) == 0 || is.na(val)) 0 else as.numeric(val)
      }
      rows <- lapply(sel, function(did) {
        sr <- api_get_driver_summary(as.integer(did), user_id = u$id)
        if (!isTRUE(sr$ok) || is.null(sr$driver) || nrow(sr$driver) == 0) return(NULL)
        d <- sr$driver[1, , drop = FALSE]
        bc <- sr$behavior_counts %||% list()
        tot <- max(1, sum(vapply(bc, as.numeric, numeric(1))))
        safe_p <- round(100 * num_or_zero(bc$Normal) / tot, 1)
        drowsy_free <- round(100 * (1 - num_or_zero(bc$Drowsy) / tot), 1)
        focus_free <- round(100 * (1 - num_or_zero(bc$Distracted) / tot), 1)
        unsafe_n <- num_or_zero(bc$`Using Phone`) + num_or_zero(bc$Eating) + num_or_zero(bc$Drinking)
        hands_free <- round(100 * (1 - unsafe_n / tot), 1)
        sc_val <- num_or_zero(d$safety_score)
        id_val <- num_or_zero(d$identity_match_pct)
        list(
          name = as.character(d$full_name),
          score = sc_val,
          grade = as.character(d$grade %||% "--"),
          id_pct = id_val,
          axes = c(
            `Safety Score` = sc_val,
            `Safe Driving` = safe_p,
            `Alertness` = drowsy_free,
            `Road Focus` = focus_free,
            `Hands-Free` = hands_free,
            `ID Integrity` = id_val
          )
        )
      })
      Filter(Negate(is.null), rows)
    })

    output$compare_recommendation <- shiny::renderText({
      profs <- compare_profiles()
      if (length(profs) == 0) return("")
      best <- profs[[which.max(vapply(profs, `[[`, numeric(1), "score"))]]
      sprintf("TOP CANDIDATE: %s (%.1f/100 | Grade %s | ID %.1f%%)", best$name, best$score, best$grade, best$id_pct)
    })

    output$compare_table <- DT::renderDT({
      profs <- compare_profiles()
      shiny::validate(shiny::need(length(profs) > 0, "Select drivers with completed sessions."))
      tbl <- dplyr::bind_rows(lapply(profs, function(p) {
        tibble::tibble(
          Driver = p$name,
          Score = p$score,
          Grade = p$grade,
          `ID %` = p$id_pct
        )
      }))
      DT::datatable(tbl, rownames = FALSE, options = list(pageLength = 4, dom = "t", scrollX = TRUE))
    })

    output$compare_radar <- plotly::renderPlotly({
      profs <- compare_profiles()
      shiny::validate(shiny::need(length(profs) > 0, "Select 1 to 4 drivers to compare."))
      palette <- c("#111111", "#2563EB", "#DC2626", "#15803D")
      p <- plotly::plot_ly(type = "scatterpolar", mode = "lines+markers", fill = "toself")
      for (i in seq_along(profs)) {
        pr <- profs[[i]]
        theta_vals <- c(names(pr$axes), names(pr$axes)[1])
        r_vals <- c(unname(pr$axes), unname(pr$axes[1]))
        col <- palette[((i - 1) %% length(palette)) + 1]
        p <- p |> plotly::add_trace(
          r = r_vals,
          theta = theta_vals,
          name = sprintf("%s (%.1f)", pr$name, pr$score),
          line = list(color = col, width = 2),
          marker = list(color = col, size = 5),
          fillcolor = grDevices::adjustcolor(col, alpha.f = 0.12)
        )
      }
      p |>
        plotly::layout(
          polar = list(radialaxis = list(visible = TRUE, range = c(0, 100))),
          legend = list(orientation = "h", y = -0.15),
          margin = list(t = 25, b = 45, l = 45, r = 45),
          font = list(family = "IBM Plex Sans", color = "#111111"),
          paper_bgcolor = "#FFFFFF"
        ) |>
        plotly::config(displayModeBar = "hover", displaylogo = FALSE)
    })
  })
}
