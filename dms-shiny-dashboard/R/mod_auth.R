# View A: Employer Auth Gate (Sign In & Create Employer Account)

mod_auth_ui <- function(id) {
  ns <- shiny::NS(id)

  shiny::div(
    class = "dms-auth-canvas",
    shiny::div(
      class = "dms-auth-card",
      shiny::div(
        class = "dms-auth-header",
        shiny::div("DMS // EMPLOYER PORTAL", class = "dms-brand-mono"),
        shiny::div(
          "Verified Driver Safety & Identity Evaluation",
          class = "dms-auth-sub"
        )
      ),
      shiny::uiOutput(ns("auth_error")),
      bslib::navset_underline(
        id = ns("auth_tabs"),
        bslib::nav_panel(
          "Sign In",
          value = "login",
          shiny::div(
            class = "dms-auth-form",
            shiny::textInput(
              ns("login_email"),
              "Work Email",
              placeholder = "hr@fleetguard.io"
            ),
            shiny::passwordInput(
              ns("login_password"),
              "Password",
              placeholder = "Enter password"
            ),
            shiny::div(
              class = "d-grid gap-2 mt-3",
              shiny::actionButton(
                ns("login_submit"),
                "Sign In to Employer Portal",
                class = "btn-dark btn-sm dms-btn-upper"
              ),
              shiny::actionButton(
                ns("fill_demo"),
                "Fill Demo Employer",
                class = "btn-outline-secondary btn-sm dms-btn-upper"
              )
            )
          )
        ),
        bslib::nav_panel(
          "Create Employer Account",
          value = "signup",
          shiny::div(
            class = "dms-auth-form",
            shiny::textInput(
              ns("signup_name"),
              "Full Name",
              placeholder = "Alex Rivera"
            ),
            shiny::textInput(
              ns("signup_company"),
              "Company Name (Optional)",
              placeholder = "FleetGuard Logistics"
            ),
            shiny::textInput(
              ns("signup_email"),
              "Work Email",
              placeholder = "alex@company.io"
            ),
            shiny::passwordInput(
              ns("signup_password"),
              "Password (min 6 chars)",
              placeholder = "Create password"
            ),
            shiny::div(
              class = "d-grid mt-3",
              shiny::actionButton(
                ns("signup_submit"),
                "Create Account & Enter Portal",
                class = "btn-dark btn-sm dms-btn-upper"
              )
            )
          )
        )
      ),
      shiny::div(
        class = "dms-auth-footer",
        sprintf("API Endpoint: %s", API_BASE_URL)
      )
    )
  )
}

mod_auth_server <- function(id, on_authenticated) {
  shiny::moduleServer(id, function(input, output, session) {
    error_msg <- shiny::reactiveVal(NULL)

    output$auth_error <- shiny::renderUI({
      msg <- error_msg()
      if (is.null(msg) || !nzchar(msg)) return(NULL)
      shiny::div(
        class = "dms-inline-alert dms-inline-alert-danger",
        shiny::strong("AUTH ERROR: "),
        msg
      )
    })

    shiny::observeEvent(input$fill_demo, {
      error_msg(NULL)
      shiny::updateTextInput(session, "login_email", value = "hr@fleetguard.io")
      shiny::updateTextInput(session, "login_password", value = "EmployerPass123!")
    })

    shiny::observeEvent(input$login_submit, {
      email <- trimws(input$login_email %||% "")
      password <- input$login_password %||% ""

      if (!nzchar(email) || !nzchar(password)) {
        error_msg("Please enter both email and password.")
        return()
      }

      res <- api_login(email, password)
      if (!isTRUE(res$ok) || is.null(res$user)) {
        error_msg(res$message %||% "Authentication failed.")
        return()
      }

      role <- toupper(as.character(res$user$role %||% ""))
      if (role != "EMPLOYER") {
        error_msg("Access denied: Employer account required.")
        return()
      }

      error_msg(NULL)
      on_authenticated(res$user)
    })

    shiny::observeEvent(input$signup_submit, {
      full_name <- trimws(input$signup_name %||% "")
      company   <- trimws(input$signup_company %||% "")
      email     <- trimws(input$signup_email %||% "")
      password  <- input$signup_password %||% ""

      if (!nzchar(full_name) || !nzchar(email) || !nzchar(password)) {
        error_msg("Full name, email, and password are required.")
        return()
      }
      if (nchar(password) < 6) {
        error_msg("Password must be at least 6 characters.")
        return()
      }

      res <- api_signup_employer(
        full_name = full_name,
        email = email,
        password = password,
        company_name = if (nzchar(company)) company else NULL
      )
      if (!isTRUE(res$ok) || is.null(res$user)) {
        error_msg(res$message %||% "Could not create employer account.")
        return()
      }

      error_msg(NULL)
      on_authenticated(res$user)
    })
  })
}
