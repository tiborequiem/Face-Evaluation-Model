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
          col_widths = c(3, 3, 3, 3),
          shiny::textInput(
            ns("filter_search"),
            "Search Driver (Name / License ID)",
            placeholder = "e.g. Marcus or CDL-A"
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
            "Min Identity Match (%)",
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

      display_df <- df |>
        dplyr::transmute(
          `Full Name`          = .data$full_name,
          `License ID`         = .data$license_number,
          `Exp (Yrs)`          = .data$years_experience,
          `Completed Sessions` = .data$completed_sessions,
          `Drive Time`         = .data$drive_time_fmt,
          `Safety Score`       = .data$safety_score,
          `Grade`              = .data$grade,
          `Identity Match %`   = .data$identity_match_pct,
          `Mismatches`         = .data$identity_mismatches,
          `Top Violation`      = .data$top_violation
        )

      DT::datatable(
        display_df,
        rownames = FALSE,
        selection = "single",
        class = "cell-border stripe hover compact",
        options = list(
          pageLength = 12,
          scrollX = TRUE,
          autoWidth = FALSE,
          dom = "ftip"
        )
      ) |>
        DT::formatStyle(
          "Safety Score",
          color = DT::styleInterval(c(70, 90), c("#DC2626", "#111111", "#15803D")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Grade",
          color = DT::styleEqual(c("A", "B", "C", "D", "F"), c("#15803D", "#111111", "#D97706", "#DC2626", "#DC2626")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Identity Match %",
          color = DT::styleInterval(95, c("#DC2626", "#15803D")),
          fontWeight = "bold"
        ) |>
        DT::formatStyle(
          "Mismatches",
          color = DT::styleInterval(0, c("#52524E", "#DC2626")),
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
  })
}
