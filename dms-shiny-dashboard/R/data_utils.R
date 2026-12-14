# Data parsing, JSON-to-tibble transformers, episode grouping, and metric helpers

REQUIRED_COLUMNS <- c(
  "Session_ID",
  "Timestamp",
  "Behavior",
  "EAR",
  "Head_Pose",
  "Confidence",
  "Alert"
)

empty_drivers_tibble <- function() {
  tibble::tibble(
    driver_id                = integer(0),
    full_name                = character(0),
    email                    = character(0),
    license_number           = character(0),
    years_experience         = integer(0),
    has_face_enrolled        = logical(0),
    employer_id              = integer(0),
    employer_name            = character(0),
    employers_label          = character(0),
    employer_ids_csv         = character(0),
    has_profile_image        = logical(0),
    profile_image            = character(0),
    completed_sessions       = integer(0),
    total_drive_duration_sec = numeric(0),
    total_distance_km        = numeric(0),
    drive_time_fmt           = character(0),
    total_completed_events   = integer(0),
    safety_score             = numeric(0),
    grade                    = character(0),
    risk_tier                = character(0),
    identity_match_pct       = numeric(0),
    identity_mismatches      = integer(0),
    top_violation            = character(0),
    last_completed_at        = character(0),
    medical_status           = character(0),
    medical_cert_expiry      = character(0),
    medical_cert_days        = integer(0),
    monitored_conditions_lbl = character(0),
    latest_bp                = character(0),
    latest_glucose_mgdl      = numeric(0),
    incapacitation_alerts    = integer(0)
  )
}

empty_sessions_tibble <- function() {
  tibble::tibble(
    Session_ID         = character(0),
    Driver_ID          = integer(0),
    Status             = character(0),
    Started_At         = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    Ended_At           = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    Start_Fmt          = character(0),
    Total_Events       = integer(0),
    Duration_Sec       = numeric(0),
    Duration_Fmt       = character(0),
    Distance_Km        = numeric(0),
    Avg_Speed_Kmh      = numeric(0),
    Max_Speed_Kmh      = numeric(0),
    Safety_Score       = numeric(0),
    Grade              = character(0),
    Risk_Tier          = character(0),
    Identity_Match_Pct = numeric(0),
    Alert_Count        = integer(0),
    Risky_Events       = integer(0),
    Safe_Pct           = numeric(0),
    Risky_Pct          = numeric(0),
    Top_Violation      = character(0),
    Violation_Episodes = integer(0)
  )
}

empty_events_tibble <- function() {
  tibble::tibble(
    id            = integer(0),
    Session_ID    = character(0),
    Timestamp_dt  = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    Timestamp     = character(0),
    Raw_Behavior  = character(0),
    Behavior      = factor(character(0), levels = BEHAVIOR_LEVELS),
    EAR           = numeric(0),
    Head_Pose     = factor(character(0)),
    Raw_Head_Pose = character(0),
    Confidence    = numeric(0),
    Alert         = factor(character(0), levels = c("ON", "OFF")),
    Duration_Sec  = numeric(0),
    Latitude      = numeric(0),
    Longitude     = numeric(0),
    Speed_Kmh     = numeric(0),
    Session_Start = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    Elapsed_Sec   = numeric(0),
    Is_Risky      = logical(0)
  )
}

empty_identity_checks_tibble <- function() {
  tibble::tibble(
    id                = integer(0),
    Session_ID        = character(0),
    driver_id         = integer(0),
    Timestamp_dt      = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    Timestamp         = character(0),
    Check_Type        = character(0),
    Cosine_Similarity = numeric(0),
    Threshold         = numeric(0),
    Is_Match          = logical(0),
    Face_Detected     = logical(0),
    Status            = factor(character(0), levels = c("MATCH", "MISMATCH", "NO_FACE"))
  )
}

parse_dms_timestamp <- function(x) {
  raw <- trimws(as.character(x))
  parsed <- rep(as.POSIXct(NA_real_, origin = "1970-01-01", tz = "UTC"), length(raw))
  if (length(raw) == 0) {
    return(parsed)
  }

  iso_mask <- grepl("T", raw, fixed = TRUE)
  if (any(iso_mask)) {
    iso_vals <- suppressWarnings(lubridate::ymd_hms(raw[iso_mask], tz = "UTC", quiet = TRUE))
    parsed[iso_mask] <- iso_vals
  }

  dt_mask <- !iso_mask & grepl("\\d{4}-\\d{2}-\\d{2}", raw)
  if (any(dt_mask)) {
    dt_vals <- suppressWarnings(
      lubridate::parse_date_time(
        raw[dt_mask],
        orders = c("Ymd HMS", "Ymd HM", "Ymd HMS OS", "Ymd HMSz"),
        tz = "UTC"
      )
    )
    parsed[dt_mask] <- dt_vals
  }

  time_mask <- !iso_mask & !dt_mask & grepl("^\\d{1,2}:\\d{2}(:\\d{2})?$", raw)
  if (any(time_mask)) {
    today_str <- format(Sys.Date(), "%Y-%m-%d")
    time_vals <- suppressWarnings(
      lubridate::parse_date_time(
        paste(today_str, raw[time_mask]),
        orders = c("Ymd HMS", "Ymd HM"),
        tz = "UTC"
      )
    )
    parsed[time_mask] <- time_vals
  }

  parsed
}

classify_head_pose <- function(x) {
  vals <- trimws(as.character(x))
  if (length(vals) == 0) return(character(0))

  vapply(vals, function(v) {
    if (is.na(v) || !nzchar(v)) return("Unavailable")
    if (v %in% c("Forward", "Left", "Right", "Down", "Down/Side", "Unavailable")) {
      return(v)
    }
    m <- regexec("^P:(-?[0-9.]+)\\|Y:(-?[0-9.]+)\\|R:(-?[0-9.]+)$", v)
    parts <- regmatches(v, m)[[1]]
    if (length(parts) >= 4) {
      pitch <- suppressWarnings(as.numeric(parts[2]))
      yaw   <- suppressWarnings(as.numeric(parts[3]))
      if (is.na(pitch) || is.na(yaw)) return("Unavailable")
      if (abs(pitch) > 14 && abs(yaw) > 14) return("Down/Side")
      if (pitch > 12) return("Down")
      if (yaw <= -15) return("Left")
      if (yaw >= 15) return("Right")
      return("Forward")
    }
    v
  }, character(1), USE.NAMES = FALSE)
}

normalize_alert_values <- function(x) {
  vals <- toupper(trimws(as.character(x)))
  out <- ifelse(
    vals %in% c("ON", "TRUE", "1", "YES"), "ON",
    ifelse(vals %in% c("OFF", "FALSE", "0", "NO"), "OFF", NA_character_)
  )
  factor(out, levels = c("ON", "OFF"))
}

normalize_behavior_values <- function(x) {
  vals <- trimws(as.character(x))
  lower_vals <- tolower(vals)
  mapped <- dplyr::case_when(
    lower_vals %in% c("normal") ~ "Normal",
    lower_vals %in% c("drowsy", "drowsiness", "sleepy", "fatigue") ~ "Drowsy",
    lower_vals %in% c("distracted", "distraction", "no driver", "possible child") ~ "Distracted",
    lower_vals %in% c("using phone", "phone", "using_phone", "mobile phone") ~ "Using Phone",
    lower_vals %in% c("eating", "eat") ~ "Eating",
    lower_vals %in% c("drinking", "drink") ~ "Drinking",
    TRUE ~ vals
  )
  factor(mapped, levels = BEHAVIOR_LEVELS)
}

format_duration <- function(total_seconds) {
  if (length(total_seconds) == 0) return(character(0))
  vapply(total_seconds, function(val) {
    if (is.na(val)) return("--")
    secs <- max(0, round(as.numeric(val)))
    hrs <- secs %/% 3600
    mins <- (secs %% 3600) %/% 60
    rem <- secs %% 60
    if (hrs > 0) {
      sprintf("%02d:%02d:%02d", hrs, mins, rem)
    } else {
      sprintf("%02d:%02d", mins, rem)
    }
  }, character(1))
}

score_to_grade <- function(score) {
  dplyr::case_when(
    score >= 90 ~ "A",
    score >= 75 ~ "B",
    score >= 60 ~ "C",
    score >= 40 ~ "D",
    TRUE ~ "F"
  )
}

score_to_tier <- function(score) {
  dplyr::case_when(
    score >= 90 ~ "Safe",
    score >= 75 ~ "Guarded",
    score >= 60 ~ "Caution",
    score >= 40 ~ "High Risk",
    TRUE ~ "Critical"
  )
}

# ---------------------------------------------------------------------------
# FastAPI JSON -> Typed Tibble Parsers
# ---------------------------------------------------------------------------

parse_drivers_json <- function(items) {
  if (is.null(items) || length(items) == 0) {
    return(empty_drivers_tibble())
  }
  rows <- lapply(items, function(d) {
    dur <- as.numeric(d$total_drive_duration_sec %||% 0)
    emp_list <- d$employers %||% list()
    emp_names <- vapply(emp_list, function(e) {
      comp <- trimws(as.character(e$company_name %||% ""))
      fname <- trimws(as.character(e$full_name %||% ""))
      if (nzchar(comp)) comp else fname
    }, character(1))
    emp_names <- emp_names[nzchar(emp_names)]
    emp_ids <- vapply(emp_list, function(e) as.character(e$id %||% ""), character(1))
    emp_ids <- emp_ids[nzchar(emp_ids)]
    primary_emp <- trimws(as.character(d$employer_name %||% ""))
    employers_lbl <- if (length(emp_names) > 0) {
      paste(emp_names, collapse = ", ")
    } else if (nzchar(primary_emp)) {
      primary_emp
    } else {
      "Open Pool"
    }
    if (length(emp_ids) == 0 && !is.null(d$employer_id)) {
      emp_ids <- as.character(d$employer_id)
    }

    prof_img <- d$profile_image
    prof_img_chr <- if (is.null(prof_img) || !nzchar(as.character(prof_img))) {
      NA_character_
    } else {
      as.character(prof_img)
    }

    cond_list <- vapply(d$monitored_conditions %||% list(), as.character, character(1))
    cond_lbl <- if (length(cond_list) > 0) paste(cond_list, collapse = ", ") else "None Declared"

    tibble::tibble(
      driver_id                = as.integer(d$driver_id %||% NA_integer_),
      full_name                = as.character(d$full_name %||% ""),
      email                    = as.character(d$email %||% ""),
      license_number           = as.character(d$license_number %||% "--"),
      years_experience         = as.integer(d$years_experience %||% 0L),
      has_face_enrolled        = isTRUE(d$has_face_enrolled),
      employer_id              = if (is.null(d$employer_id)) NA_integer_ else as.integer(d$employer_id),
      employer_name            = if (nzchar(primary_emp)) primary_emp else "Open Pool",
      employers_label          = employers_lbl,
      employer_ids_csv         = paste(emp_ids, collapse = ","),
      has_profile_image        = isTRUE(d$has_profile_image) || !is.na(prof_img_chr),
      profile_image            = prof_img_chr,
      completed_sessions       = as.integer(d$completed_sessions %||% 0L),
      total_drive_duration_sec = dur,
      total_distance_km        = round(as.numeric(d$total_distance_km %||% 0), 2),
      drive_time_fmt           = format_duration(dur),
      total_completed_events   = as.integer(d$total_completed_events %||% 0L),
      safety_score             = if (is.null(d$safety_score)) NA_real_ else round(as.numeric(d$safety_score), 1),
      grade                    = if (is.null(d$grade)) "--" else as.character(d$grade),
      risk_tier                = if (is.null(d$risk_tier)) "Unrated" else as.character(d$risk_tier),
      identity_match_pct       = if (is.null(d$identity_match_pct)) NA_real_ else round(as.numeric(d$identity_match_pct), 1),
      identity_mismatches      = as.integer(d$identity_mismatches %||% 0L),
      top_violation            = if (is.null(d$top_violation)) "None" else as.character(d$top_violation),
      last_completed_at        = if (is.null(d$last_completed_at)) "--" else as.character(d$last_completed_at),
      medical_status           = as.character(d$medical_status %||% "UNRECORDED"),
      medical_cert_expiry      = if (is.null(d$medical_cert_expiry)) "--" else as.character(d$medical_cert_expiry),
      medical_cert_days        = if (is.null(d$medical_cert_days_remaining)) NA_integer_ else as.integer(d$medical_cert_days_remaining),
      monitored_conditions_lbl = cond_lbl,
      latest_bp                = if (is.null(d$latest_bp)) "--" else as.character(d$latest_bp),
      latest_glucose_mgdl      = if (is.null(d$latest_glucose_mgdl)) NA_real_ else round(as.numeric(d$latest_glucose_mgdl), 0),
      incapacitation_alerts    = as.integer(d$incapacitation_alerts %||% 0L)
    )
  })
  dplyr::bind_rows(rows)
}

safe_driver_avatar_html <- function(profile_image, full_name, size_class = "dms-avatar-thumb") {
  is_valid_uri <- !is.null(profile_image) &&
    !is.na(profile_image) &&
    grepl("^data:image/(jpeg|png);base64,[A-Za-z0-9+/=]+$", profile_image)
  if (is_valid_uri) {
    alt_txt <- htmltools::htmlEscape(as.character(full_name %||% "Driver"))
    return(sprintf('<img src="%s" class="%s" alt="%s">', profile_image, size_class, alt_txt))
  }
  parts <- strsplit(trimws(as.character(full_name %||% "")), "\\s+")[[1]]
  parts <- parts[nzchar(parts)]
  initials <- if (length(parts) == 0) {
    "DR"
  } else if (length(parts) == 1) {
    toupper(substr(parts[1], 1, 2))
  } else {
    toupper(paste0(substr(parts[1], 1, 1), substr(parts[length(parts)], 1, 1)))
  }
  fb_class <- if (grepl("profile", size_class, fixed = TRUE)) {
    "dms-avatar-fallback dms-avatar-profile"
  } else if (grepl("lg", size_class, fixed = TRUE)) {
    "dms-avatar-fallback dms-avatar-lg"
  } else {
    "dms-avatar-fallback"
  }
  sprintf('<span class="%s">%s</span>', fb_class, htmltools::htmlEscape(initials))
}

parse_completed_sessions_json <- function(items) {
  if (is.null(items) || length(items) == 0) {
    return(empty_sessions_tibble())
  }
  rows <- lapply(items, function(s) {
    st_dt <- parse_dms_timestamp(s$started_at %||% "")
    en_dt <- parse_dms_timestamp(s$ended_at %||% "")
    dur <- as.numeric(s$duration_sec %||% 0)
    tot_ev <- as.integer(s$total_events %||% 0L)
    risky_ev <- as.integer(s$risky_events %||% 0L)
    safe_pct <- if (!is.null(s$safe_pct)) as.numeric(s$safe_pct) else if (tot_ev > 0) round(100 * (1 - risky_ev / tot_ev), 1) else 100.0
    tibble::tibble(
      Session_ID         = as.character(s$session_id %||% ""),
      Driver_ID          = as.integer(s$driver_id %||% NA_integer_),
      Status             = as.character(s$status %||% "COMPLETED"),
      Started_At         = st_dt,
      Ended_At           = en_dt,
      Start_Fmt          = ifelse(is.na(st_dt), "--", format(st_dt, "%Y-%m-%d %H:%M")),
      Total_Events       = tot_ev,
      Duration_Sec       = round(dur, 1),
      Duration_Fmt       = format_duration(dur),
      Distance_Km        = round(as.numeric(s$distance_km %||% 0), 2),
      Avg_Speed_Kmh      = if (is.null(s$avg_speed_kmh)) NA_real_ else round(as.numeric(s$avg_speed_kmh), 1),
      Max_Speed_Kmh      = if (is.null(s$max_speed_kmh)) NA_real_ else round(as.numeric(s$max_speed_kmh), 1),
      Safety_Score       = if (is.null(s$safety_score)) NA_real_ else round(as.numeric(s$safety_score), 1),
      Grade              = if (is.null(s$grade)) "--" else as.character(s$grade),
      Risk_Tier          = if (is.null(s$risk_tier)) "Unrated" else as.character(s$risk_tier),
      Identity_Match_Pct = if (is.null(s$identity_match_pct)) NA_real_ else round(as.numeric(s$identity_match_pct), 1),
      Alert_Count        = as.integer(s$alert_count %||% 0L),
      Risky_Events       = risky_ev,
      Safe_Pct           = round(safe_pct, 1),
      Risky_Pct          = round(100 - safe_pct, 1),
      Top_Violation      = if (is.null(s$top_violation)) "None" else as.character(s$top_violation),
      Violation_Episodes = as.integer(s$violation_episodes %||% 0L)
    )
  })
  dplyr::bind_rows(rows) |>
    dplyr::arrange(dplyr::desc(.data$Ended_At), dplyr::desc(.data$Started_At))
}

parse_events_json <- function(items) {
  if (is.null(items) || length(items) == 0) {
    return(empty_events_tibble())
  }
  raw_df <- dplyr::bind_rows(lapply(items, function(ev) {
    tibble::tibble(
      id           = as.integer(ev$id %||% NA_integer_),
      Session_ID   = as.character(ev$session_id %||% ""),
      Timestamp    = as.character(ev$timestamp %||% ""),
      Behavior     = as.character(ev$behavior %||% ""),
      EAR          = if (is.null(ev$ear)) NA_real_ else as.numeric(ev$ear),
      Head_Pose    = if (is.null(ev$head_pose)) "" else as.character(ev$head_pose),
      Confidence   = if (is.null(ev$confidence)) NA_real_ else as.numeric(ev$confidence),
      Alert        = if (isTRUE(ev$alert)) "ON" else "OFF",
      Duration_Sec = if (is.null(ev$duration_sec)) 1.0 else as.numeric(ev$duration_sec),
      Latitude     = if (is.null(ev$latitude)) NA_real_ else as.numeric(ev$latitude),
      Longitude    = if (is.null(ev$longitude)) NA_real_ else as.numeric(ev$longitude),
      Speed_Kmh    = if (is.null(ev$speed_kmh)) NA_real_ else as.numeric(ev$speed_kmh)
    )
  }))

  normalize_dms_data(raw_df, require_ground_truth = FALSE)
}

parse_identity_checks_json <- function(items) {
  if (is.null(items) || length(items) == 0) {
    return(empty_identity_checks_tibble())
  }
  rows <- lapply(items, function(chk) {
    ts_dt <- parse_dms_timestamp(chk$checked_at %||% "")
    face_det <- isTRUE(chk$face_detected)
    is_m <- isTRUE(chk$is_match)
    st <- if (!face_det) "NO_FACE" else if (is_m) "MATCH" else "MISMATCH"
    tibble::tibble(
      id                = as.integer(chk$id %||% NA_integer_),
      Session_ID        = as.character(chk$session_id %||% ""),
      driver_id         = as.integer(chk$driver_id %||% NA_integer_),
      Timestamp_dt      = ts_dt,
      Timestamp         = ifelse(is.na(ts_dt), "--", format(ts_dt, "%Y-%m-%d %H:%M:%S")),
      Check_Type        = as.character(chk$check_type %||% "periodic"),
      Cosine_Similarity = round(as.numeric(chk$cosine_similarity %||% 0), 4),
      Threshold         = round(as.numeric(chk$threshold %||% SFACE_COSINE_THRESHOLD), 3),
      Is_Match          = is_m,
      Face_Detected     = face_det,
      Status            = factor(st, levels = c("MATCH", "MISMATCH", "NO_FACE"))
    )
  })
  dplyr::bind_rows(rows) |>
    dplyr::arrange(.data$Timestamp_dt, .data$id)
}

# ---------------------------------------------------------------------------
# Local Labeled Evaluation CSV Validation & Normalization
# ---------------------------------------------------------------------------

validate_dms_schema <- function(df, require_ground_truth = FALSE) {
  if (!is.data.frame(df)) {
    return(list(valid = FALSE, message = "Uploaded source did not return a tabular dataset."))
  }
  if (nrow(df) == 0) {
    return(list(valid = FALSE, message = "The loaded dataset contains 0 rows."))
  }

  req <- if (require_ground_truth) c(REQUIRED_COLUMNS, "Ground_Truth") else REQUIRED_COLUMNS
  missing_cols <- setdiff(req, names(df))
  if (length(missing_cols) > 0) {
    return(list(
      valid = FALSE,
      message = paste0(
        "Missing required column(s): ",
        paste(missing_cols, collapse = ", "),
        ". Expected: ",
        paste(req, collapse = ", ")
      )
    ))
  }

  parsed_ts <- parse_dms_timestamp(df$Timestamp)
  if (all(is.na(parsed_ts))) {
    return(list(
      valid = FALSE,
      message = "Malformed 'Timestamp' column. Expected 'YYYY-MM-DD HH:MM:SS' or ISO8601."
    ))
  }

  parsed_beh <- normalize_behavior_values(df$Behavior)
  has_calibrating <- any(tolower(trimws(as.character(df$Behavior))) == "calibrating", na.rm = TRUE)
  if (all(is.na(parsed_beh)) && !has_calibrating) {
    return(list(
      valid = FALSE,
      message = paste0(
        "Malformed 'Behavior' column. Supported levels: ",
        paste(BEHAVIOR_LEVELS, collapse = ", ")
      )
    ))
  }

  parsed_alert <- normalize_alert_values(df$Alert)
  if (all(is.na(parsed_alert))) {
    return(list(
      valid = FALSE,
      message = "Malformed 'Alert' column. Expected 'ON' or 'OFF'."
    ))
  }

  if (require_ground_truth) {
    parsed_gt <- normalize_behavior_values(df$Ground_Truth)
    if (all(is.na(parsed_gt))) {
      return(list(
        valid = FALSE,
        message = "Malformed 'Ground_Truth' column. Expected valid DMS behavior labels."
      ))
    }
  }

  list(valid = TRUE, message = NULL)
}

normalize_dms_data <- function(df, require_ground_truth = FALSE) {
  has_id <- "id" %in% names(df)
  has_lat <- "Latitude" %in% names(df)
  has_lon <- "Longitude" %in% names(df)
  has_spd <- "Speed_Kmh" %in% names(df)
  out <- df |>
    dplyr::mutate(
      id            = if (has_id) as.integer(.data$id) else seq_len(dplyr::n()),
      Session_ID    = trimws(as.character(.data$Session_ID)),
      Timestamp_dt  = parse_dms_timestamp(.data$Timestamp),
      Timestamp     = format(.data$Timestamp_dt, "%Y-%m-%d %H:%M:%S"),
      Raw_Behavior  = trimws(as.character(.data$Behavior)),
      Behavior      = normalize_behavior_values(.data$Behavior),
      EAR           = suppressWarnings(as.numeric(.data$EAR)),
      Raw_Head_Pose = dplyr::if_else(
        is.na(.data$Head_Pose) | !nzchar(trimws(as.character(.data$Head_Pose))),
        "Unavailable",
        trimws(as.character(.data$Head_Pose))
      ),
      Head_Pose     = factor(classify_head_pose(.data$Raw_Head_Pose)),
      Confidence    = pmin(1.0, pmax(0.0, suppressWarnings(as.numeric(.data$Confidence)))),
      Alert         = normalize_alert_values(.data$Alert),
      Latitude      = if (has_lat) suppressWarnings(as.numeric(.data$Latitude)) else NA_real_,
      Longitude     = if (has_lon) suppressWarnings(as.numeric(.data$Longitude)) else NA_real_,
      Speed_Kmh     = if (has_spd) suppressWarnings(as.numeric(.data$Speed_Kmh)) else NA_real_
    ) |>
    dplyr::filter(
      !is.na(.data$Session_ID),
      nzchar(.data$Session_ID),
      !is.na(.data$Timestamp_dt),
      !is.na(.data$Behavior),
      !is.na(.data$Alert)
    )

  if (require_ground_truth && "Ground_Truth" %in% names(out)) {
    out <- out |>
      dplyr::mutate(Ground_Truth = normalize_behavior_values(.data$Ground_Truth)) |>
      dplyr::filter(!is.na(.data$Ground_Truth))
  }

  if (nrow(out) == 0) {
    return(empty_events_tibble())
  }

  has_duration <- "Duration_Sec" %in% names(out) && any(!is.na(suppressWarnings(as.numeric(out$Duration_Sec))))
  out <- out |>
    dplyr::arrange(.data$Session_ID, .data$Timestamp_dt) |>
    dplyr::group_by(.data$Session_ID)

  if (has_duration) {
    out <- out |>
      dplyr::mutate(
        Duration_Sec = suppressWarnings(as.numeric(.data$Duration_Sec)),
        Duration_Sec = dplyr::if_else(is.na(.data$Duration_Sec) | .data$Duration_Sec <= 0, 1.0, .data$Duration_Sec)
      )
  } else {
    out <- out |>
      dplyr::mutate(
        next_ts = dplyr::lead(.data$Timestamp_dt),
        raw_gap = as.numeric(difftime(.data$next_ts, .data$Timestamp_dt, units = "secs")),
        Duration_Sec = dplyr::if_else(is.na(.data$raw_gap) | .data$raw_gap <= 0 | .data$raw_gap > 5, 1.0, .data$raw_gap)
      ) |>
      dplyr::select(-"next_ts", -"raw_gap")
  }

  out |>
    dplyr::mutate(
      Session_Start = min(.data$Timestamp_dt),
      Elapsed_Sec   = as.numeric(difftime(.data$Timestamp_dt, .data$Session_Start, units = "secs")),
      Is_Risky      = as.character(.data$Behavior) != "Normal"
    ) |>
    dplyr::ungroup()
}

load_dms_file <- function(path, require_ground_truth = FALSE, original_name = NULL) {
  if (is.null(path) || !nzchar(path) || !file.exists(path)) {
    return(list(ok = FALSE, data = NULL, message = paste0("File not found: ", path)))
  }

  ext <- tolower(tools::file_ext(if (!is.null(original_name) && nzchar(original_name)) original_name else path))
  raw <- tryCatch({
    if (ext == "csv") {
      readr::read_csv(path, show_col_types = FALSE, progress = FALSE)
    } else {
      stop("Unsupported file extension. Please upload a .csv file.")
    }
  }, error = function(e) {
    e
  })

  if (inherits(raw, "error")) {
    return(list(ok = FALSE, data = NULL, message = paste0("Failed to read file: ", raw$message)))
  }

  chk <- validate_dms_schema(raw, require_ground_truth = require_ground_truth)
  if (!chk$valid) {
    return(list(ok = FALSE, data = NULL, message = chk$message))
  }

  cleaned <- normalize_dms_data(raw, require_ground_truth = require_ground_truth)
  if (nrow(cleaned) == 0) {
    return(list(ok = FALSE, data = NULL, message = "No valid rows remained after schema normalization."))
  }

  list(ok = TRUE, raw_rows = nrow(raw), data = cleaned, message = NULL)
}

# ---------------------------------------------------------------------------
# Episode Extraction, Safety Scoring & Evaluation Metrics
# ---------------------------------------------------------------------------

extract_episodes <- function(df, target_behaviors = NULL, gap_sec = 5.0) {
  if (nrow(df) == 0) {
    return(tibble::tibble())
  }
  sub <- df
  if (!is.null(target_behaviors)) {
    sub <- sub |> dplyr::filter(as.character(.data$Behavior) %in% target_behaviors)
  }
  if (nrow(sub) == 0) {
    return(tibble::tibble())
  }

  sub |>
    dplyr::arrange(.data$Session_ID, .data$Timestamp_dt) |>
    dplyr::group_by(.data$Session_ID) |>
    dplyr::mutate(
      prev_beh = dplyr::lag(as.character(.data$Behavior)),
      prev_ts  = dplyr::lag(.data$Timestamp_dt),
      gap      = as.numeric(difftime(.data$Timestamp_dt, .data$prev_ts, units = "secs")),
      new_ep   = is.na(.data$prev_beh) | as.character(.data$Behavior) != .data$prev_beh | is.na(.data$gap) | .data$gap > gap_sec,
      Episode_ID = cumsum(.data$new_ep)
    ) |>
    dplyr::group_by(.data$Session_ID, .data$Episode_ID, .data$Behavior) |>
    dplyr::summarise(
      Start_Time    = min(.data$Timestamp_dt),
      End_Time      = max(.data$Timestamp_dt) + dplyr::last(.data$Duration_Sec),
      Start_Elapsed = min(.data$Elapsed_Sec),
      End_Elapsed   = max(.data$Elapsed_Sec) + dplyr::last(.data$Duration_Sec),
      Duration_Sec  = round(sum(.data$Duration_Sec, na.rm = TRUE), 1),
      Row_Count     = dplyr::n(),
      Alert_Any     = any(.data$Alert == "ON"),
      .groups       = "drop"
    )
}

compute_violation_breakdown <- function(df, gap_sec = 5.0) {
  if (nrow(df) == 0) {
    return(tibble::tibble(
      Behavior = character(0),
      Violation = character(0),
      Severity = character(0),
      Episodes = integer(0),
      Duration_Sec = numeric(0),
      Duration_Fmt = character(0),
      Primary_Pose = character(0),
      Score_Deduction = numeric(0)
    ))
  }

  total_dur_sec <- sum(df$Duration_Sec, na.rm = TRUE)
  blocks_10m <- max(total_dur_sec / 600, 0.5)

  eps <- extract_episodes(df, target_behaviors = RISKY_BEHAVIORS, gap_sec = gap_sec)
  if (nrow(eps) == 0) {
    return(tibble::tibble(
      Behavior = character(0),
      Violation = character(0),
      Severity = character(0),
      Episodes = integer(0),
      Duration_Sec = numeric(0),
      Duration_Fmt = character(0),
      Primary_Pose = character(0),
      Score_Deduction = numeric(0)
    ))
  }

  risky_rows <- df |>
    dplyr::filter(as.character(.data$Behavior) %in% RISKY_BEHAVIORS)

  pose_by_beh <- risky_rows |>
    dplyr::count(.data$Behavior, .data$Head_Pose, sort = TRUE) |>
    dplyr::group_by(.data$Behavior) |>
    dplyr::slice(1) |>
    dplyr::ungroup() |>
    dplyr::transmute(Behavior = as.character(.data$Behavior), Primary_Pose = as.character(.data$Head_Pose))

  eps |>
    dplyr::mutate(Behavior_chr = as.character(.data$Behavior)) |>
    dplyr::group_by(.data$Behavior_chr) |>
    dplyr::summarise(
      Episodes     = dplyr::n(),
      Duration_Sec = round(sum(.data$Duration_Sec, na.rm = TRUE), 1),
      .groups      = "drop"
    ) |>
    dplyr::rename(Behavior = "Behavior_chr") |>
    dplyr::left_join(pose_by_beh, by = "Behavior") |>
    dplyr::rowwise() |>
    dplyr::mutate(
      spec = list(get_violation_spec(.data$Behavior)),
      Violation = .data$spec$title,
      Severity = .data$spec$severity,
      Duration_Fmt = format_duration(.data$Duration_Sec),
      raw_pen = .data$Episodes * .data$spec$ep_penalty + .data$Duration_Sec * .data$spec$sec_penalty,
      Score_Deduction = round(.data$raw_pen / blocks_10m, 1),
      Primary_Pose = dplyr::if_else(is.na(.data$Primary_Pose), "Forward", .data$Primary_Pose)
    ) |>
    dplyr::ungroup() |>
    dplyr::select(
      "Behavior",
      "Violation",
      "Severity",
      "Episodes",
      "Duration_Sec",
      "Duration_Fmt",
      "Primary_Pose",
      "Score_Deduction"
    ) |>
    dplyr::arrange(dplyr::desc(.data$Score_Deduction), dplyr::desc(.data$Episodes))
}

compute_driver_score <- function(df, gap_sec = 5.0) {
  if (nrow(df) == 0) {
    return(list(
      score = 100.0,
      grade = "A",
      tier = "Safe",
      total_deduction = 0.0,
      violation_episodes = 0L,
      top_violation = "None",
      breakdown = compute_violation_breakdown(df, gap_sec = gap_sec)
    ))
  }

  bd <- compute_violation_breakdown(df, gap_sec = gap_sec)
  total_ded <- round(sum(bd$Score_Deduction, na.rm = TRUE), 1)
  score <- round(max(0.0, min(100.0, 100.0 - total_ded)), 1)
  top_viol <- if (nrow(bd) > 0) {
    sprintf("%s (-%.1f pts)", bd$Behavior[[1]], bd$Score_Deduction[[1]])
  } else {
    "None"
  }

  list(
    score = score,
    grade = score_to_grade(score),
    tier = score_to_tier(score),
    total_deduction = total_ded,
    violation_episodes = as.integer(sum(bd$Episodes, na.rm = TRUE)),
    top_violation = top_viol,
    breakdown = bd
  )
}

haversine_km_vec <- function(lats, lons) {
  valid <- !is.na(lats) & !is.na(lons)
  lats <- lats[valid]
  lons <- lons[valid]
  n <- length(lats)
  if (n < 2L) return(0.0)
  r <- 6371.0
  p1 <- lats[-n] * pi / 180
  p2 <- lats[-1L] * pi / 180
  dp <- (lats[-1L] - lats[-n]) * pi / 180
  dl <- (lons[-1L] - lons[-n]) * pi / 180
  a <- sin(dp / 2)^2 + cos(p1) * cos(p2) * sin(dl / 2)^2
  steps <- 2 * r * atan2(sqrt(a), sqrt(pmax(0, 1 - a)))
  round(sum(steps[steps <= 5.0], na.rm = TRUE), 2)
}

compute_session_summary <- function(df, identity_checks_df = NULL) {
  if (nrow(df) == 0) {
    return(tibble::tibble())
  }

  session_ids <- unique(df$Session_ID)
  score_rows <- lapply(session_ids, function(sid) {
    sdf <- df[df$Session_ID == sid, , drop = FALSE]
    ds <- compute_driver_score(sdf)
    top_b <- if (nrow(ds$breakdown) > 0) ds$breakdown$Behavior[[1]] else "None"
    id_pct <- NA_real_
    if (!is.null(identity_checks_df) && nrow(identity_checks_df) > 0) {
      chk_sub <- identity_checks_df[identity_checks_df$Session_ID == sid, , drop = FALSE]
      if (nrow(chk_sub) > 0) {
        id_pct <- round(100 * mean(chk_sub$Is_Match, na.rm = TRUE), 1)
      }
    }
    dist_km <- haversine_km_vec(sdf$Latitude, sdf$Longitude)
    spd_valid <- sdf$Speed_Kmh[!is.na(sdf$Speed_Kmh)]
    avg_spd <- if (length(spd_valid) > 0) round(mean(spd_valid), 1) else NA_real_
    tibble::tibble(
      Session_ID         = sid,
      Safety_Score       = ds$score,
      Grade              = ds$grade,
      Violation_Episodes = ds$violation_episodes,
      Top_Violation      = top_b,
      Identity_Match_Pct = id_pct,
      Distance_Km        = dist_km,
      Avg_Speed_Kmh      = avg_spd
    )
  }) |>
    dplyr::bind_rows()

  df |>
    dplyr::group_by(.data$Session_ID) |>
    dplyr::summarise(
      Start_Time        = min(.data$Timestamp_dt, na.rm = TRUE),
      End_Time          = max(.data$Timestamp_dt, na.rm = TRUE),
      Start_Fmt         = format(min(.data$Timestamp_dt, na.rm = TRUE), "%Y-%m-%d %H:%M"),
      Total_Events      = dplyr::n(),
      Duration_Sec      = round(sum(.data$Duration_Sec, na.rm = TRUE), 1),
      Duration_Fmt      = format_duration(.data$Duration_Sec),
      Alert_Count       = sum(.data$Alert == "ON", na.rm = TRUE),
      Risky_Events      = sum(.data$Is_Risky, na.rm = TRUE),
      Risky_Pct         = round(100 * .data$Risky_Events / .data$Total_Events, 1),
      Safe_Pct          = round(100 - .data$Risky_Pct, 1),
      Mean_EAR          = round(mean(.data$EAR, na.rm = TRUE), 3),
      Mean_Confidence   = round(mean(.data$Confidence, na.rm = TRUE), 3),
      .groups = "drop"
    ) |>
    dplyr::left_join(score_rows, by = "Session_ID") |>
    dplyr::arrange(dplyr::desc(.data$End_Time), dplyr::desc(.data$Start_Time)) |>
    dplyr::mutate(
      Recency = dplyr::case_when(
        dplyr::row_number() == 1 ~ "Latest",
        dplyr::row_number() == 2 ~ "Previous",
        TRUE ~ "Earlier"
      )
    )
}

ordered_session_choices <- function(df) {
  if (nrow(df) == 0) {
    return(character(0))
  }
  ordered <- df |>
    dplyr::group_by(.data$Session_ID) |>
    dplyr::summarise(End_Time = max(.data$Timestamp_dt, na.rm = TRUE), .groups = "drop") |>
    dplyr::arrange(dplyr::desc(.data$End_Time))

  ids <- ordered$Session_ID
  labels <- vapply(seq_along(ids), function(i) {
    if (i == 1) paste0(ids[i], " (Latest)")
    else if (i == 2) paste0(ids[i], " (Previous)")
    else ids[i]
  }, character(1))
  stats::setNames(ids, labels)
}

compute_eval_metrics <- function(df, truth_col = "Ground_Truth", pred_col = "Behavior") {
  sub <- df |>
    dplyr::mutate(
      Truth = factor(.data[[truth_col]], levels = BEHAVIOR_LEVELS),
      Pred  = factor(.data[[pred_col]], levels = BEHAVIOR_LEVELS)
    ) |>
    dplyr::filter(!is.na(.data$Truth), !is.na(.data$Pred))

  if (nrow(sub) == 0) {
    return(NULL)
  }

  cm_table <- table(Truth = sub$Truth, Prediction = sub$Pred)
  cm_mat <- as.matrix(cm_table)
  total <- sum(cm_mat)
  accuracy <- if (total > 0) sum(diag(cm_mat)) / total else 0

  if (HAS_YARDSTICK) {
    acc_ys <- yardstick::accuracy_vec(sub$Truth, sub$Pred)
    if (!is.na(acc_ys)) accuracy <- acc_ys
  }

  per_class <- lapply(BEHAVIOR_LEVELS, function(lbl) {
    tp <- cm_mat[lbl, lbl]
    fp <- sum(cm_mat[, lbl]) - tp
    fn <- sum(cm_mat[lbl, ]) - tp
    sup <- sum(cm_mat[lbl, ])

    prec <- if ((tp + fp) > 0) tp / (tp + fp) else 0
    rec  <- if ((tp + fn) > 0) tp / (tp + fn) else 0
    f1   <- if ((prec + rec) > 0) 2 * prec * rec / (prec + rec) else 0

    tibble::tibble(
      Class     = factor(lbl, levels = BEHAVIOR_LEVELS),
      Support   = as.integer(sup),
      Precision = round(prec, 4),
      Recall    = round(rec, 4),
      F1        = round(f1, 4)
    )
  }) |>
    dplyr::bind_rows()

  active <- per_class |> dplyr::filter(.data$Support > 0)
  macro_p <- if (nrow(active) > 0) mean(active$Precision) else 0
  macro_r <- if (nrow(active) > 0) mean(active$Recall) else 0
  macro_f1 <- if (nrow(active) > 0) mean(active$F1) else 0

  if (HAS_YARDSTICK) {
    mp <- suppressWarnings(yardstick::precision_vec(sub$Truth, sub$Pred, estimator = "macro"))
    mr <- suppressWarnings(yardstick::recall_vec(sub$Truth, sub$Pred, estimator = "macro"))
    mf <- suppressWarnings(yardstick::f_meas_vec(sub$Truth, sub$Pred, estimator = "macro"))
    if (!is.na(mp)) macro_p <- mp
    if (!is.na(mr)) macro_r <- mr
    if (!is.na(mf)) macro_f1 <- mf
  }

  cm_df <- as.data.frame(cm_table, stringsAsFactors = FALSE) |>
    dplyr::rename(Count = "Freq") |>
    dplyr::mutate(
      Truth      = factor(.data$Truth, levels = rev(BEHAVIOR_LEVELS)),
      Prediction = factor(.data$Prediction, levels = BEHAVIOR_LEVELS)
    ) |>
    dplyr::group_by(.data$Truth) |>
    dplyr::mutate(
      Row_Total = sum(.data$Count),
      Row_Pct   = dplyr::if_else(.data$Row_Total > 0, round(100 * .data$Count / .data$Row_Total, 1), 0.0),
      Label     = sprintf("%d\n(%.1f%%)", .data$Count, .data$Row_Pct)
    ) |>
    dplyr::ungroup()

  list(
    accuracy        = round(accuracy, 4),
    macro_precision = round(macro_p, 4),
    macro_recall    = round(macro_r, 4),
    macro_f1        = round(macro_f1, 4),
    per_class       = per_class,
    confusion_df    = cm_df
  )
}
