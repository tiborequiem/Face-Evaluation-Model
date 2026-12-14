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
    shiny::uiOutput(ns("profile_card_body"))
  )
}

mod_profile_server <- function(
    id,
    auth_user,
    driver_summary_res,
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
  })
}
