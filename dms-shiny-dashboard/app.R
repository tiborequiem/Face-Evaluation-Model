# Entry point for Modular R Shiny Employer Evaluation Portal (FastAPI-backed)

source("global.R", local = FALSE)
source("R/data_utils.R", local = FALSE)
source("R/api_client.R", local = FALSE)
source("R/mod_auth.R", local = FALSE)
source("R/mod_directory.R", local = FALSE)
source("R/mod_profile.R", local = FALSE)
source("R/mod_overview.R", local = FALSE)
source("R/mod_session.R", local = FALSE)
source("R/mod_analytics.R", local = FALSE)
source("R/dossier_pdf.R", local = FALSE)

nav_icon_svg <- function(path_d) {
  shiny::tags$svg(
    class = "dms-nav-icon",
    viewBox = "0 0 24 24",
    shiny::HTML(path_d)
  )
}

nav_button <- function(tab_id, label, icon_svg, active = FALSE) {
  shiny::tags$button(
    type = "button",
    class = paste("dms-nav-btn", if (active) "is-active" else ""),
    `data-tab` = tab_id,
    shiny::div(
      class = "dms-nav-btn-inner",
      icon_svg,
      shiny::span(label)
    )
  )
}

build_driver_eval_ui <- function() {
  shiny::div(
    class = "dms-shell",

    # Persistent Sidebar (flat list, no section clutter)
    shiny::tags$aside(
      id = "dms_left_rail",
      class = "dms-rail",
      shiny::div(
        class = "dms-brand-header",
        shiny::div("DMS // EMPLOYER PORTAL", class = "dms-brand-mono")
      ),

      shiny::actionButton(
        "back_to_profile",
        "<- Driver Profile",
        class = "btn-dark btn-sm w-100 dms-btn-upper"
      ),
      shiny::actionButton(
        "back_to_directory",
        "<- Driver Directory",
        class = "btn-outline-dark btn-sm w-100 dms-btn-upper"
      ),

      shiny::div(
        class = "dms-nav-list",
        nav_button(
          "overview",
          "Overview",
          nav_icon_svg('<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>'),
          active = TRUE
        ),
        nav_button(
          "session",
          "Session Inspector",
          nav_icon_svg('<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>')
        ),
        nav_button(
          "analytics",
          "Analytics & Validation",
          nav_icon_svg('<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>')
        )
      ),

      # Collapsible FILTERS accordion (open = FALSE by default)
      shiny::div(
        class = "dms-rail-section",
        shiny::tags$details(
          class = "dms-filters-details",
          shiny::tags$summary(
            shiny::span("FILTERS"),
            shiny::tags$svg(
              width = "13",
              height = "13",
              viewBox = "0 0 24 24",
              fill = "none",
              stroke = "currentColor",
              `stroke-width` = "2",
              shiny::tags$polyline(points = "6 9 12 15 18 9")
            )
          ),
          shiny::selectizeInput(
            "session_filter",
            "Completed Sessions",
            choices = NULL,
            multiple = TRUE
          ),
          shiny::sliderInput(
            "min_confidence",
            "Minimum Confidence",
            min = 0.0,
            max = 1.0,
            value = 0.0,
            step = 0.05
          ),
          shiny::div(
            class = "d-grid gap-2 mt-2",
            shiny::downloadButton("download_filtered", "Export Filtered CSV", class = "btn-dark btn-sm dms-btn-upper")
          )
        )
      ),

      # Employer footer anchored at bottom
      shiny::div(
        class = "dms-rail-footer",
        shiny::div(
          class = "dms-employer-meta",
          shiny::div("Signed In As", class = "dms-meta-label"),
          shiny::div(shiny::textOutput("sidebar_employer_name"), class = "dms-employer-name")
        ),
        shiny::actionButton(
          "eval_signout",
          "Sign Out",
          class = "btn-outline-dark btn-sm w-100 mt-2 dms-btn-upper"
        )
      )
    ),

    # Main Content Canvas
    shiny::tags$main(
      class = "dms-main",
      shiny::div(
        class = "dms-topbar",
        shiny::div(
          class = "d-flex align-items-center gap-3",
          shiny::tags$button(
            id = "dms_mobile_nav_btn",
            type = "button",
            class = "btn btn-outline-dark btn-sm dms-mobile-toggle",
            "MENU"
          ),
          shiny::div(
            shiny::h1(id = "dms_page_title", class = "dms-page-title", "Overview"),
            shiny::p(
              id = "dms_page_sub",
              class = "dms-page-sub",
              "Completed drive safety KPIs, behavior breakdown, and session risk comparison."
            )
          )
        ),
        shiny::div(
          class = "dms-topbar-actions",
          shiny::downloadButton("download_dossier", "Export Safety Dossier (PDF)", class = "btn-dark btn-sm dms-btn-upper"),
          shiny::span("READ-ONLY // COMPLETED SESSIONS", class = "dms-status-tag")
        )
      ),

      # Persistent Top Driver Profile Header Strip
      shiny::uiOutput("driver_profile_strip"),
      shiny::uiOutput("driver_api_error"),

      bslib::navset_hidden(
        id = "main_tabs",
        selected = "overview",
        bslib::nav_panel_hidden("overview", mod_overview_ui("overview")),
        bslib::nav_panel_hidden("session", mod_session_ui("session")),
        bslib::nav_panel_hidden("analytics", mod_analytics_ui("analytics"))
      )
    )
  )
}

ui <- bslib::page_fluid(
  theme = dms_theme,
  title = "DMS // EMPLOYER PORTAL",
  padding = 0,
  shiny::tags$head(
    shiny::tags$link(rel = "stylesheet", type = "text/css", href = "custom.css"),
    shiny::tags$script(src = "dms_motion.js")
  ),
  shiny::uiOutput("app_stage")
)

server <- function(input, output, session) {
  auth_user <- shiny::reactiveVal(NULL)
  selected_driver_id <- shiny::reactiveVal(NULL)
  driver_view_mode <- shiny::reactiveVal("profile")

  # Render View A (Auth Gate) -> View B (Directory) -> View C1 (Profile) -> View C2 (Analytics)
  output$app_stage <- shiny::renderUI({
    user <- auth_user()
    if (is.null(user)) {
      return(mod_auth_ui("auth"))
    }
    drv_id <- selected_driver_id()
    if (is.null(drv_id)) {
      return(mod_directory_ui("directory"))
    }
    if (identical(driver_view_mode(), "profile")) {
      return(mod_profile_ui("driver_profile"))
    }
    build_driver_eval_ui()
  })

  sign_out <- function() {
    options(dms.employer_user_id = NULL)
    selected_driver_id(NULL)
    driver_view_mode("profile")
    auth_user(NULL)
  }

  # View A: Auth Server
  mod_auth_server("auth", on_authenticated = function(user) {
    options(dms.employer_user_id = user$id)
    selected_driver_id(NULL)
    driver_view_mode("profile")
    auth_user(user)
  })

  # View B: Directory Server
  mod_directory_server(
    "directory",
    auth_user = auth_user,
    on_select_driver = function(drv_id) {
      driver_view_mode("profile")
      selected_driver_id(as.integer(drv_id))
    },
    on_signout = sign_out
  )

  # View C Controls
  shiny::observeEvent(input$back_to_profile, {
    driver_view_mode("profile")
  })

  shiny::observeEvent(input$back_to_directory, {
    driver_view_mode("profile")
    selected_driver_id(NULL)
  })

  shiny::observeEvent(input$eval_signout, {
    sign_out()
  })

  shiny::observeEvent(input$active_tab, {
    bslib::nav_select("main_tabs", selected = input$active_tab, session = session)
  })

  output$sidebar_employer_name <- shiny::renderText({
    u <- auth_user()
    if (is.null(u)) return("--")
    as.character(u$full_name %||% u$email)
  })

  summary_tick <- shiny::reactiveVal(0L)

  # Fetch completed summary & completed events for selected driver
  driver_summary_res <- shiny::reactive({
    u <- auth_user()
    drv_id <- selected_driver_id()
    shiny::req(!is.null(u), !is.null(drv_id))
    summary_tick()
    api_get_driver_summary(drv_id, user_id = u$id)
  })

  driver_events_res <- shiny::reactive({
    u <- auth_user()
    drv_id <- selected_driver_id()
    shiny::req(!is.null(u), !is.null(drv_id))
    api_get_driver_events(drv_id, min_confidence = 0.0, user_id = u$id)
  })

  driver_medical_res <- shiny::reactive({
    u <- auth_user()
    drv_id <- selected_driver_id()
    shiny::req(!is.null(u), !is.null(drv_id))
    summary_tick()
    api_get_driver_medical(drv_id, user_id = u$id)
  })

  output$driver_api_error <- shiny::renderUI({
    s_res <- driver_summary_res()
    e_res <- driver_events_res()
    err_msg <- if (!isTRUE(s_res$ok)) s_res$message else if (!isTRUE(e_res$ok)) e_res$message else NULL
    if (is.null(err_msg) || !nzchar(err_msg)) return(NULL)
    shiny::div(
      class = "dms-inline-alert dms-inline-alert-danger mb-3",
      shiny::strong("API CONNECTION ERROR: "),
      err_msg
    )
  })

  # Persistent Top Driver Profile Header Strip
  output$driver_profile_strip <- shiny::renderUI({
    s_res <- driver_summary_res()
    u <- auth_user()
    if (!isTRUE(s_res$ok) || is.null(s_res$driver) || nrow(s_res$driver) == 0) {
      return(NULL)
    }
    drv <- s_res$driver[1, , drop = FALSE]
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

    emp_ids <- strsplit(as.character(drv$employer_ids_csv %||% ""), ",", fixed = TRUE)[[1]]
    emp_ids <- emp_ids[nzchar(emp_ids)]
    is_in_my_fleet <- !is.null(u) && as.character(u$id) %in% emp_ids

    avatar_html <- safe_driver_avatar_html(
      drv$profile_image,
      drv$full_name,
      size_class = "dms-avatar-lg"
    )

    fleet_btn <- if (is_in_my_fleet) {
      shiny::actionButton(
        "release_driver_btn",
        "Release from My Fleet",
        class = "btn-outline-danger btn-sm dms-btn-upper"
      )
    } else {
      shiny::actionButton(
        "claim_driver_btn",
        "Add to My Fleet",
        class = "btn-dark btn-sm dms-btn-upper"
      )
    }

    shiny::div(
      class = "dms-profile-strip",
      shiny::div(
        class = "d-flex align-items-center gap-3",
        shiny::HTML(avatar_html),
        shiny::div(
          class = "dms-profile-primary",
          shiny::div(
            class = "dms-profile-name-row",
            shiny::span(drv$full_name, class = "dms-profile-name"),
            shiny::span(drv$license_number, class = "dms-license-badge"),
            shiny::span(drv$employers_label, class = "dms-employer-badge")
          ),
          shiny::div(
            class = "dms-profile-meta",
            sprintf(
              "Experience: %d yrs  |  Completed Sessions: %d  |  Total Drive Time: %s",
              drv$years_experience,
              drv$completed_sessions,
              drv$drive_time_fmt
            )
          )
        )
      ),
      shiny::div(
        class = "d-flex align-items-center gap-2 flex-wrap",
        fleet_btn,
        shiny::div(class = badge_class, badge_text)
      )
    )
  })

  claim_selected_driver <- function() {
    u <- auth_user()
    drv_id <- selected_driver_id()
    shiny::req(!is.null(u), !is.null(drv_id))
    res <- api_claim_driver(drv_id, user_id = u$id)
    if (isTRUE(res$ok)) {
      summary_tick(summary_tick() + 1L)
      shiny::showNotification("Driver added to your company fleet.", type = "message")
    } else {
      shiny::showNotification(res$message %||% "Unable to add driver to fleet.", type = "error")
    }
  }

  release_selected_driver <- function() {
    u <- auth_user()
    drv_id <- selected_driver_id()
    shiny::req(!is.null(u), !is.null(drv_id))
    res <- api_release_driver(drv_id, user_id = u$id)
    if (isTRUE(res$ok)) {
      summary_tick(summary_tick() + 1L)
      shiny::showNotification("Driver released from your company fleet.", type = "message")
    } else {
      shiny::showNotification(res$message %||% "Unable to release driver.", type = "error")
    }
  }

  enter_eval_tab <- function(tab_id) {
    driver_view_mode("eval")
    session$onFlushed(function() {
      bslib::nav_select("main_tabs", selected = tab_id, session = session)
      session$sendCustomMessage("dms_switch_tab", list(tab = tab_id))
    }, once = TRUE)
  }

  mod_profile_server(
    "driver_profile",
    auth_user = auth_user,
    driver_summary_res = driver_summary_res,
    driver_medical_res = driver_medical_res,
    on_back = function() {
      driver_view_mode("profile")
      selected_driver_id(NULL)
    },
    on_open_analytics = function() { enter_eval_tab("overview") },
    on_open_sessions = function() { enter_eval_tab("session") },
    on_claim = claim_selected_driver,
    on_release = release_selected_driver,
    on_signout = sign_out
  )

  shiny::observeEvent(input$claim_driver_btn, { claim_selected_driver() })
  shiny::observeEvent(input$release_driver_btn, { release_selected_driver() })

  base_driver_events <- shiny::reactive({
    e_res <- driver_events_res()
    if (!isTRUE(e_res$ok) || is.null(e_res$data)) {
      return(empty_events_tibble())
    }
    e_res$data
  })

  shiny::observeEvent(list(base_driver_events(), driver_view_mode()), {
    if (!identical(driver_view_mode(), "eval")) return()
    df <- base_driver_events()
    choices <- ordered_session_choices(df)
    sessions <- unname(choices)
    shiny::updateSelectizeInput(
      session,
      "session_filter",
      choices = choices,
      selected = sessions,
      server = FALSE
    )
  })

  filtered_data <- shiny::reactive({
    df <- base_driver_events()
    if (nrow(df) == 0) return(df)

    sel_sessions <- input$session_filter
    if (!is.null(sel_sessions)) {
      if (length(sel_sessions) == 0) {
        return(df[0, , drop = FALSE])
      }
      df <- df |> dplyr::filter(.data$Session_ID %in% sel_sessions)
    }

    min_conf <- input$min_confidence %||% 0.0
    if (!is.na(min_conf) && min_conf > 0) {
      df <- df |> dplyr::filter(is.na(.data$Confidence) | .data$Confidence >= min_conf)
    }
    df
  })

  output$download_filtered <- shiny::downloadHandler(
    filename = function() {
      drv_id <- selected_driver_id() %||% "driver"
      paste0("dms_driver_", drv_id, "_", format(Sys.Date(), "%Y%m%d"), ".csv")
    },
    content = function(file) {
      df <- filtered_data()
      if (nrow(df) == 0) {
        readr::write_csv(tibble::tibble(), file)
        return()
      }
      out <- df |>
        dplyr::select("Session_ID", "Timestamp", "Behavior", "EAR", "Head_Pose", "Confidence", "Duration_Sec", "Latitude", "Longitude", "Speed_Kmh", "Alert")
      readr::write_csv(out, file)
    }
  )

  output$download_dossier <- shiny::downloadHandler(
    filename = function() {
      drv_id <- selected_driver_id() %||% "driver"
      paste0("dms_safety_dossier_", drv_id, "_", format(Sys.Date(), "%Y%m%d"), ".pdf")
    },
    content = function(file) {
      s_res <- driver_summary_res()
      drv_row <- if (isTRUE(s_res$ok)) s_res$driver else NULL
      generate_safety_dossier_pdf(drv_row, s_res, filtered_data(), file)
    }
  )

  # Driver Evaluation Tab Servers
  mod_overview_server("overview", filtered_data, driver_summary_res)
  mod_session_server(
    "session",
    filtered_data,
    driver_summary_res,
    eval_active = shiny::reactive(identical(driver_view_mode(), "eval"))
  )
  mod_analytics_server(
    "analytics",
    filtered_data,
    confidence_threshold = shiny::reactive(input$min_confidence %||% 0.0)
  )
}

shiny::shinyApp(ui = ui, server = server)
