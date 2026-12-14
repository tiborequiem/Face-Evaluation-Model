# httr2 client wrapping FastAPI /api/auth/* and /api/employer/* endpoints

dms_base_request <- function(path, user_id = NULL) {
  req <- httr2::request(paste0(API_BASE_URL, path)) |>
    httr2::req_timeout(10) |>
    httr2::req_error(is_error = function(resp) FALSE)

  uid <- user_id %||% getOption("dms.employer_user_id", NULL)
  if (!is.null(uid) && !is.na(uid)) {
    req <- httr2::req_headers(req, `X-User-Id` = as.character(uid))
  }
  req
}

extract_api_error <- function(parsed_body, status_code) {
  if (is.list(parsed_body) && !is.null(parsed_body$detail)) {
    det <- parsed_body$detail
    if (is.character(det)) {
      return(paste(det, collapse = "; "))
    }
    if (is.list(det)) {
      msgs <- vapply(det, function(item) {
        as.character(item$msg %||% item$detail %||% "Validation error")
      }, character(1))
      return(paste(msgs, collapse = "; "))
    }
  }
  sprintf("Backend returned HTTP %d.", as.integer(status_code))
}

perform_api_request <- function(req) {
  tryCatch({
    resp <- httr2::req_perform(req)
    status <- httr2::resp_status(resp)
    body_txt <- httr2::resp_body_string(resp)
    parsed <- if (nzchar(body_txt)) {
      tryCatch(
        jsonlite::fromJSON(body_txt, simplifyVector = FALSE),
        error = function(e) NULL
      )
    } else {
      NULL
    }

    if (status >= 200 && status < 300) {
      return(list(ok = TRUE, status = status, data = parsed, message = NULL))
    }

    list(
      ok = FALSE,
      status = status,
      data = parsed,
      message = extract_api_error(parsed, status)
    )
  }, error = function(e) {
    list(
      ok = FALSE,
      status = 0L,
      data = NULL,
      message = paste0(
        "FastAPI backend offline or unreachable at ",
        API_BASE_URL,
        " (",
        conditionMessage(e),
        ")"
      )
    )
  })
}

api_login <- function(email, password) {
  req <- dms_base_request("/api/auth/login") |>
    httr2::req_body_json(list(
      email = trimws(as.character(email)),
      password = as.character(password)
    ))

  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, user = NULL, message = res$message))
  }
  list(ok = TRUE, user = res$data, message = NULL)
}

api_signup_employer <- function(full_name, email, password, company_name = NULL) {
  payload <- list(
    full_name = trimws(as.character(full_name)),
    email = trimws(as.character(email)),
    password = as.character(password)
  )
  if (!is.null(company_name) && nzchar(trimws(as.character(company_name)))) {
    payload$company_name <- trimws(as.character(company_name))
  }

  req <- dms_base_request("/api/auth/employer/signup") |>
    httr2::req_body_json(payload)

  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, user = NULL, message = res$message))
  }
  list(ok = TRUE, user = res$data, message = NULL)
}

api_get_drivers <- function(
    search = NULL,
    min_score = NULL,
    min_experience = NULL,
    min_identity_match = NULL,
    scope = "my_and_open",
    user_id = NULL
) {
  query_params <- list()
  if (!is.null(scope) && nzchar(trimws(as.character(scope)))) {
    query_params$scope <- trimws(as.character(scope))
  }
  if (!is.null(search) && nzchar(trimws(as.character(search)))) {
    query_params$search <- trimws(as.character(search))
  }
  if (!is.null(min_score) && !is.na(min_score) && as.numeric(min_score) > 0) {
    query_params$min_score <- as.numeric(min_score)
  }
  if (!is.null(min_experience) && !is.na(min_experience) && as.integer(min_experience) > 0) {
    query_params$min_experience <- as.integer(min_experience)
  }
  if (!is.null(min_identity_match) && !is.na(min_identity_match) && as.numeric(min_identity_match) > 0) {
    query_params$min_identity_match <- as.numeric(min_identity_match)
  }

  req <- dms_base_request("/api/employer/drivers", user_id = user_id)
  if (length(query_params) > 0) {
    req <- do.call(httr2::req_url_query, c(list(.req = req), query_params))
  }

  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, data = empty_drivers_tibble(), message = res$message))
  }
  list(ok = TRUE, data = parse_drivers_json(res$data), message = NULL)
}

api_claim_driver <- function(driver_id, user_id = NULL) {
  path <- sprintf("/api/employer/drivers/%d/claim", as.integer(driver_id))
  req <- dms_base_request(path, user_id = user_id) |>
    httr2::req_method("POST")
  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, message = res$message))
  }
  list(ok = TRUE, data = res$data, message = NULL)
}

api_release_driver <- function(driver_id, user_id = NULL) {
  path <- sprintf("/api/employer/drivers/%d/claim", as.integer(driver_id))
  req <- dms_base_request(path, user_id = user_id) |>
    httr2::req_method("DELETE")
  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, message = res$message))
  }
  list(ok = TRUE, data = res$data, message = NULL)
}

api_get_driver_summary <- function(driver_id, user_id = NULL) {
  path <- sprintf("/api/employer/drivers/%d/summary", as.integer(driver_id))
  req <- dms_base_request(path, user_id = user_id)
  res <- perform_api_request(req)

  if (!isTRUE(res$ok)) {
    return(list(
      ok = FALSE,
      driver = NULL,
      completed_sessions = empty_sessions_tibble(),
      identity_checks = empty_identity_checks_tibble(),
      identity_summary = list(
        total_checks = 0L,
        passed_checks = 0L,
        failed_checks = 0L,
        identity_match_pct = NA_real_,
        mean_cosine_similarity = NA_real_
      ),
      score_breakdown = list(),
      behavior_counts = list(),
      message = res$message
    ))
  }

  body <- res$data
  driver_tbl <- parse_drivers_json(list(body$driver))
  sessions_tbl <- parse_completed_sessions_json(body$completed_sessions)
  checks_tbl <- parse_identity_checks_json(body$identity_checks)

  list(
    ok = TRUE,
    driver = if (nrow(driver_tbl) > 0) driver_tbl[1, , drop = FALSE] else empty_drivers_tibble(),
    completed_sessions = sessions_tbl,
    identity_checks = checks_tbl,
    identity_summary = body$identity_summary %||% list(),
    score_breakdown = body$score_breakdown %||% list(),
    behavior_counts = body$behavior_counts %||% list(),
    message = NULL
  )
}

api_get_driver_events <- function(
    driver_id,
    session_id = NULL,
    min_confidence = 0.0,
    alerts_only = FALSE,
    limit = 5000L,
    user_id = NULL
) {
  path <- sprintf("/api/employer/drivers/%d/events", as.integer(driver_id))
  query_params <- list(limit = as.integer(limit))
  if (!is.null(session_id) && nzchar(trimws(as.character(session_id)))) {
    query_params$session_id <- trimws(as.character(session_id))
  }
  if (!is.null(min_confidence) && !is.na(min_confidence) && as.numeric(min_confidence) > 0) {
    query_params$min_confidence <- as.numeric(min_confidence)
  }
  if (isTRUE(alerts_only)) {
    query_params$alerts_only <- "true"
  }

  req <- dms_base_request(path, user_id = user_id)
  req <- do.call(httr2::req_url_query, c(list(.req = req), query_params))

  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, total = 0L, data = empty_events_tibble(), message = res$message))
  }

  items <- res$data$items %||% list()
  list(
    ok = TRUE,
    total = as.integer(res$data$total %||% length(items)),
    data = parse_events_json(items),
    message = NULL
  )
}

api_get_driver_medical <- function(driver_id, limit = 20L, user_id = NULL) {
  path <- sprintf("/api/employer/drivers/%d/medical", as.integer(driver_id))
  req <- dms_base_request(path, user_id = user_id) |>
    httr2::req_url_query(limit = as.integer(limit))
  res <- perform_api_request(req)
  if (!isTRUE(res$ok)) {
    return(list(ok = FALSE, data = NULL, message = res$message))
  }
  list(ok = TRUE, data = res$data, message = NULL)
}
