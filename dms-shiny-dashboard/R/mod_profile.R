# View C1: Driver Profile Overview (Shown First Upon Selecting a Driver)

mod_profile_ui <- function(id) {
  ns <- shiny::NS(id)

  shiny::div(
    class = "dms-directory-shell",

    # Top Header Bar
    shiny::tags$header(
      class = "dms-dir-topbar",
      shiny::div(
        class = "d-flex align-items-center gap-3 flex-wrap",
        shiny::actionButton(
          ns("back_btn"),
          "<- Back to Directory",
          class = "btn-outline-dark btn-sm dms-btn-upper"
        ),
        shiny::div(
          shiny::div("DMS // DRIVER PROFILE", class = "dms-brand-mono"),
          shiny::div(
            "Registered Identity, Credentials & Driving Record Summary",
            class = "dms-page-sub"
          )
        )
      ),
      shiny::div(
        class = "dms-topbar-actions",
        shiny::actionButton(
          ns("open_analytics_top_btn"),
          "Open Analytics ->",
          class = "btn-dark btn-sm dms-btn-upper"
        ),
        shiny::actionButton(
          ns("signout_btn"),
          "Sign Out",
          class = "btn-outline-dark btn-sm dms-btn-upper"
        )
      )
    ),

    shiny::uiOutput(ns("profile_error_banner")),
    shiny::uiOutput(ns("profile_card_body")),
    shiny::uiOutput(ns("medical_eval_body"))
  )
}

mod_profile_server <- function(
    id,
    auth_user,
    driver_summary_res,
    driver_medical_res,
    on_back,
    on_open_analytics,
    on_open_sessions,
    on_claim,
    on_release,
    on_signout
) {
  shiny::moduleServer(id, function(input, output, session) {
    ns <- session$ns

    shiny::observeEvent(input$back_btn, { on_back() })
    shiny::observeEvent(input$signout_btn, { on_signout() })
    shiny::observeEvent(input$open_analytics_top_btn, { on_open_analytics() })
    shiny::observeEvent(input$open_analytics_btn, { on_open_analytics() })
    shiny::observeEvent(input$open_sessions_btn, { on_open_sessions() })
    shiny::observeEvent(input$claim_btn, { on_claim() })
    shiny::observeEvent(input$release_btn, { on_release() })

    output$profile_error_banner <- shiny::renderUI({
      res <- driver_summary_res()
      if (isTRUE(res$ok)) return(NULL)
      shiny::div(
        class = "dms-inline-alert dms-inline-alert-danger mt-3",
        shiny::strong("API CONNECTION ERROR: "),
        res$message %||% "Unable to load driver profile."
      )
    })

    output$profile_card_body <- shiny::renderUI({
      res <- driver_summary_res()
      u <- auth_user()
      if (!isTRUE(res$ok) || is.null(res$driver) || nrow(res$driver) == 0) {
        return(shiny::div(
          class = "card mt-4",
          shiny::div(class = "card-body text-muted", "Loading driver profile...")
        ))
      }

      drv <- res$driver[1, , drop = FALSE]
      avatar_html <- safe_driver_avatar_html(
        drv$profile_image,
        drv$full_name,
        size_class = "dms-avatar-profile"
      )

      mismatches <- as.integer(drv$identity_mismatches %||% 0L)
      match_pct <- drv$identity_match_pct
      is_flagged <- is.na(match_pct) || match_pct < 95 || mismatches > 0
      badge_class <- if (is_flagged) "dms-trust-badge is-alert" else "dms-trust-badge is-verified"
      badge_text <- if (is.na(match_pct)) {
        "ID UNVERIFIED: No completed checks"
      } else if (is_flagged) {
        sprintf("ID ALERT: %.1f%% (%d %s)", match_pct, mismatches, if (mismatches == 1) "Mismatch" else "Mismatches")
      } else {
        sprintf("ID MATCH: %.1f%% (0 Mismatches)", match_pct)
      }

      face_enrolled_txt <- if (isTRUE(drv$has_face_enrolled)) {
        "SFace 128-D Template Enrolled"
      } else {
        "Not Enrolled"
      }

      emp_ids <- strsplit(as.character(drv$employer_ids_csv %||% ""), ",", fixed = TRUE)[[1]]
      emp_ids <- emp_ids[nzchar(emp_ids)]
      is_in_my_fleet <- !is.null(u) && as.character(u$id) %in% emp_ids

      fleet_action_btn <- if (is_in_my_fleet) {
        shiny::actionButton(
          ns("release_btn"),
          "Release from My Fleet",
          class = "btn-outline-danger btn-sm dms-btn-upper"
        )
      } else {
        shiny::actionButton(
          ns("claim_btn"),
          "Add to My Fleet",
          class = "btn-outline-dark btn-sm dms-btn-upper"
        )
      }

      score_txt <- if (is.na(drv$safety_score)) {
        "--"
      } else {
        sprintf("%.1f / 100 (Grade %s)", drv$safety_score, drv$grade)
      }

      last_drive <- as.character(drv$last_completed_at %||% "--")
      if (nzchar(last_drive) && last_drive != "--") {
        last_drive <- sub("T", " ", substr(last_drive, 1, 16))
      }

      shiny::div(
        class = "dms-profile-hero-card mt-3",

        shiny::div(
          class = "dms-profile-hero-top",

          # Left: Registered Face Portrait + Trust Status
          shiny::div(
            class = "dms-profile-avatar-col",
            shiny::HTML(avatar_html),
            shiny::div(class = paste(badge_class, "text-center w-100 mt-2"), badge_text),
            shiny::div(class = "dms-mono small text-muted text-center mt-1", face_enrolled_txt)
          ),

          # Right: Identity Details & Metadata Grid
          shiny::div(
            class = "dms-profile-details-col",
            shiny::div(
              class = "d-flex align-items-start justify-content-between flex-wrap gap-2",
              shiny::div(
                shiny::h2(drv$full_name, class = "dms-profile-hero-name"),
                shiny::div(drv$email, class = "dms-mono small text-muted")
              ),
              fleet_action_btn
            ),

            shiny::div(
              class = "dms-profile-kv-grid mt-3",
              shiny::div(
                class = "dms-kv-tile",
                shiny::div("LICENSE NUMBER", class = "dms-meta-label"),
                shiny::div(drv$license_number, class = "dms-kv-val dms-mono")
              ),
              shiny::div(
                class = "dms-kv-tile",
                shiny::div("EXPERIENCE", class = "dms-meta-label"),
                shiny::div(sprintf("%d Years", drv$years_experience), class = "dms-kv-val dms-mono")
              ),
              shiny::div(
                class = "dms-kv-tile",
                shiny::div("EMPLOYER / FLEET", class = "dms-meta-label"),
                shiny::div(drv$employers_label, class = "dms-kv-val dms-mono")
              ),
              shiny::div(
                class = "dms-kv-tile",
                shiny::div("LAST COMPLETED DRIVE", class = "dms-meta-label"),
                shiny::div(last_drive, class = "dms-kv-val dms-mono")
              )
            ),

            shiny::div(
              class = "dms-kpi-grid mt-3",
              style = "grid-template-columns: repeat(4, minmax(0, 1fr));",
              shiny::div(
                class = "dms-kpi-card",
                shiny::div("Safety Score", class = "dms-kpi-label"),
                shiny::div(score_txt, class = "dms-kpi-value", style = "font-size: 1.15rem;")
              ),
              shiny::div(
                class = "dms-kpi-card",
                shiny::div("Completed Drives", class = "dms-kpi-label"),
                shiny::div(as.character(drv$completed_sessions), class = "dms-kpi-value", style = "font-size: 1.15rem;")
              ),
              shiny::div(
                class = "dms-kpi-card",
                shiny::div("Total Drive Time", class = "dms-kpi-label"),
                shiny::div(drv$drive_time_fmt, class = "dms-kpi-value", style = "font-size: 1.15rem;")
              ),
              shiny::div(
                class = "dms-kpi-card",
                shiny::div("Distance Traveled", class = "dms-kpi-label"),
                shiny::div(sprintf("%.2f km", drv$total_distance_km), class = "dms-kpi-value", style = "font-size: 1.15rem;")
              )
            )
          )
        ),

        # Bottom Action Bar -> Proceed to Analytics
        shiny::div(
          class = "dms-profile-hero-footer",
          shiny::div(
            class = "small text-muted",
            "Review safety metrics, GPS routes, EAR traces, and 30-second SFace checks in the Analytics workspace."
          ),
          shiny::div(
            class = "d-flex align-items-center gap-2 flex-wrap",
            shiny::actionButton(
              ns("open_sessions_btn"),
              "Inspect Sessions & GPS Map",
              class = "btn-outline-dark btn-sm dms-btn-upper"
            ),
            shiny::actionButton(
              ns("open_analytics_btn"),
              "Open Analytics Dashboard ->",
              class = "btn-dark btn-sm dms-btn-upper"
            )
          )
        )
      )
    })

    output$medical_eval_body <- shiny::renderUI({
      med_res <- driver_medical_res()
      if (!isTRUE(med_res$ok) || is.null(med_res$data)) {
        return(NULL)
      }
      m <- med_res$data
      status_str <- as.character(m$medical_status %||% "UNRECORDED")
      status_col <- switch(
        status_str,
        "FIT" = "#15803D",
        "CAUTION" = "#B45309",
        "HOLD" = "#B91C1C",
        "EXPIRED" = "#B91C1C",
        "#475569"
      )
      cert_txt <- as.character(m$medical_cert_expiry %||% "--")
      if (!is.null(m$medical_cert_days_remaining)) {
        d_rem <- as.integer(m$medical_cert_days_remaining)
        cert_txt <- if (d_rem >= 0) sprintf("%s (%dd left)", cert_txt, d_rem) else sprintf("%s (Expired)", cert_txt)
      }
      conds <- vapply(m$monitored_conditions %||% list(), as.character, character(1))
      conds_txt <- if (length(conds) > 0) paste(conds, collapse = ", ") else "None Declared"

      latest <- m$latest_check
      bp_txt <- if (!is.null(latest)) {
        sprintf("%d/%d mmHg (%s)", as.integer(latest$systolic_bp), as.integer(latest$diastolic_bp), as.character(latest$bp_category %||% ""))
      } else "--"
      glu_txt <- if (!is.null(latest) && !is.null(latest$blood_glucose_mgdl)) {
        sprintf("%.0f mg/dL (%s)", as.numeric(latest$blood_glucose_mgdl), as.character(latest$glucose_category %||% ""))
      } else "Not Tested"
      sleep_txt <- if (!is.null(latest)) sprintf("%.1f hrs", as.numeric(latest$hours_slept)) else "--"
      incap_n <- as.integer(m$incapacitation_alerts %||% 0L)

      checks <- m$recent_checks %||% list()
      check_rows <- if (length(checks) > 0) {
        lapply(checks, function(c) {
          c_status <- as.character(c$clearance_status %||% "FIT")
          c_col <- switch(c_status, "FIT" = "#15803D", "CAUTION" = "#B45309", "HOLD" = "#B91C1C", "#475569")
          c_glu <- if (!is.null(c$blood_glucose_mgdl)) sprintf("%.0f mg/dL", as.numeric(c$blood_glucose_mgdl)) else "--"
          c_reasons <- paste(vapply(c$clearance_reasons %||% list(), as.character, character(1)), collapse = "; ")
          shiny::tags$tr(
            shiny::tags$td(sub("T", " ", substr(as.character(c$checked_at %||% ""), 1, 16)), class = "dms-mono dms-med-nowrap"),
            shiny::tags$td(sprintf("%d/%d (%s)", as.integer(c$systolic_bp), as.integer(c$diastolic_bp), as.character(c$bp_category %||% "")), class = "dms-mono dms-med-nowrap"),
            shiny::tags$td(c_glu, class = "dms-mono dms-med-nowrap"),
            shiny::tags$td(sprintf("%.1f h", as.numeric(c$hours_slept)), class = "dms-mono dms-med-nowrap"),
            shiny::tags$td(c_status, style = sprintf("font-weight:700; color:%s;", c_col), class = "dms-mono dms-med-nowrap"),
            shiny::tags$td(c_reasons)
          )
        })
      } else {
        list(shiny::tags$tr(shiny::tags$td(colspan = 6, class = "text-muted", "No pre-shift health checks recorded yet.")))
      }

      bslib::card(
        class = "mt-3",
        bslib::card_header(
          class = "d-flex align-items-center justify-content-between flex-wrap gap-2",
          shiny::span("MEDICAL EVALUATION & FITNESS CLEARANCE"),
          shiny::span(
            sprintf("STATUS: %s", status_str),
            class = "dms-mono",
            style = sprintf("font-weight:700; color:%s;", status_col)
          )
        ),
        bslib::card_body(
          shiny::div(
            class = "dms-profile-kv-grid mb-3",
            shiny::div(
              class = "dms-kv-tile",
              shiny::div("MONITORED CONDITIONS", class = "dms-meta-label"),
              shiny::div(conds_txt, class = "dms-kv-val dms-mono")
            ),
            shiny::div(
              class = "dms-kv-tile",
              shiny::div("MEDICAL CERT EXPIRY", class = "dms-meta-label"),
              shiny::div(cert_txt, class = "dms-kv-val dms-mono")
            ),
            shiny::div(
              class = "dms-kv-tile",
              shiny::div("LATEST BLOOD PRESSURE", class = "dms-meta-label"),
              shiny::div(bp_txt, class = "dms-kv-val dms-mono")
            ),
            shiny::div(
              class = "dms-kv-tile",
              shiny::div("GLUCOSE / SLEEP / INCAPACITATION", class = "dms-meta-label"),
              shiny::div(
                sprintf("%s  |  %s  |  %d Slump Alerts", glu_txt, sleep_txt, incap_n),
                class = "dms-kv-val dms-mono",
                style = if (incap_n > 0) "color:#B91C1C; font-weight:700;" else ""
              )
            )
          ),
          shiny::div(
            class = "table-responsive",
            shiny::tags$table(
              class = "table table-striped align-middle mb-0 dms-med-table",
              shiny::tags$thead(
                shiny::tags$tr(
                  shiny::tags$th("CHECKED AT"),
                  shiny::tags$th("BLOOD PRESSURE"),
                  shiny::tags$th("GLUCOSE"),
                  shiny::tags$th("SLEEP"),
                  shiny::tags$th("CLEARANCE"),
                  shiny::tags$th("CLINICAL NOTES / REASONS")
                )
              ),
              shiny::tags$tbody(check_rows)
            )
          )
        )
      )
    })
  })
}
