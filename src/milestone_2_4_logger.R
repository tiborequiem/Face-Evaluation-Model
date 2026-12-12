#!/usr/bin/env Rscript
# Milestone 2.4: Structured CSV Event Logger (R implementation)

suppressPackageStartupMessages({
  library(jsonlite)
})

CSV_COLUMNS <- c(
  "Session_ID",
  "Timestamp",
  "Behavior",
  "EAR",
  "Head_Pose",
  "Confidence",
  "Alert"
)

utc_iso_millis <- function(time_val = Sys.time()) {
  t_utc <- as.POSIXct(time_val, tz = "UTC")
  sub("([+-]\\d{2})(\\d{2})$", "\\1:\\2", format(t_utc, "%Y-%m-%dT%H:%M:%OS3+00:00", tz = "UTC"))
}

random_hex <- function(n_chars = 6L) {
  hex_chars <- c(as.character(0:9), letters[1:6])
  paste0(sample(hex_chars, size = n_chars, replace = TRUE), collapse = "")
}

format_csv_field <- function(val) {
  s <- if (is.null(val) || (length(val) == 1L && is.na(val))) "" else as.character(val)[1L]
  if (grepl('[,"\r\n]', s)) {
    paste0('"', gsub('"', '""', s, fixed = TRUE), '"')
  } else {
    s
  }
}

format_csv_row <- function(values) {
  paste0(vapply(values, format_csv_field, character(1L)), collapse = ",")
}

format_head_pose <- function(head_pose) {
  if (is.null(head_pose) || length(head_pose) == 0L) {
    return("")
  }
  if (length(head_pose) == 1L && is.na(head_pose)) {
    return("")
  }
  if (is.character(head_pose) && length(head_pose) == 1L) {
    return(head_pose)
  }
  if (is.list(head_pose) && !is.null(names(head_pose)) &&
      any(c("pitch", "yaw", "roll") %in% names(head_pose))) {
    p <- if (!is.null(head_pose$pitch)) as.numeric(head_pose$pitch) else 0.0
    y <- if (!is.null(head_pose$yaw)) as.numeric(head_pose$yaw) else 0.0
    r <- if (!is.null(head_pose$roll)) as.numeric(head_pose$roll) else 0.0
    return(sprintf("P:%.1f|Y:%.1f|R:%.1f", p, y, r))
  }
  if ((is.numeric(head_pose) || is.list(head_pose)) && length(head_pose) >= 2L) {
    vals <- unlist(head_pose, use.names = FALSE)
    pitch <- as.numeric(vals[1L])
    yaw <- as.numeric(vals[2L])
    roll <- if (length(vals) >= 3L) as.numeric(vals[3L]) else 0.0
    return(sprintf("P:%.1f|Y:%.1f|R:%.1f", pitch, yaw, roll))
  }
  as.character(head_pose)[1L]
}

parse_bool_flag <- function(val) {
  if (is.null(val) || length(val) == 0L) {
    return(FALSE)
  }
  if (is.logical(val)) {
    return(isTRUE(val[1L]))
  }
  if (is.numeric(val)) {
    return(!is.na(val[1L]) && val[1L] != 0)
  }
  tolower(trimws(as.character(val)[1L])) %in% c("true", "1", "yes", "on")
}

create_csv_event_logger <- function(
  log_dir = "logs",
  session_id = NULL,
  flush_every = 10L,
  file_path = NULL,
  defer_write = FALSE
) {
  stamp <- format(as.POSIXct(Sys.time(), tz = "UTC"), "%Y%m%d_%H%M%S", tz = "UTC")
  sid <- if (is.null(session_id) || !nzchar(trimws(as.character(session_id)))) {
    sprintf("sess_%s_%s", stamp, random_hex(6L))
  } else {
    as.character(session_id)[1L]
  }

  flush_n <- max(1L, as.integer(flush_every))
  defer <- isTRUE(defer_write)

  if (!is.null(file_path) && nzchar(trimws(as.character(file_path)))) {
    resolved_file <- as.character(file_path)[1L]
    resolved_dir <- dirname(resolved_file)
  } else {
    resolved_dir <- as.character(log_dir)[1L]
    resolved_file <- file.path(resolved_dir, sprintf("events_%s.csv", sid))
  }

  if (!dir.exists(resolved_dir)) {
    dir.create(resolved_dir, recursive = TRUE, showWarnings = FALSE)
  }

  env <- new.env(parent = emptyenv())
  env$session_id <- sid
  env$file_path <- resolved_file
  env$log_dir <- resolved_dir
  env$flush_every <- flush_n
  env$defer_write <- defer
  env$row_count <- 0L
  env$buffer <- list()
  env$con <- NULL
  env$closed <- FALSE

  if (!defer) {
    needs_header <- !file.exists(resolved_file) || isTRUE(file.info(resolved_file)$size == 0)
    env$con <- file(resolved_file, open = "a", encoding = "UTF-8")
    if (needs_header) {
      writeLines(format_csv_row(CSV_COLUMNS), env$con, useBytes = FALSE)
      flush(env$con)
    }
  }

  env$log_event <- function(
    behavior,
    ear = NULL,
    head_pose = NULL,
    confidence = NULL,
    alert = FALSE,
    timestamp = NULL
  ) {
    ts <- if (is.null(timestamp) || !nzchar(trimws(as.character(timestamp)))) {
      utc_iso_millis()
    } else {
      as.character(timestamp)[1L]
    }

    pose_str <- format_head_pose(head_pose)
    ear_val <- if (is.null(ear) || (length(ear) == 1L && is.na(ear))) {
      ""
    } else {
      format(round(as.numeric(ear)[1L], 4L), scientific = FALSE, trim = TRUE)
    }
    conf_val <- if (is.null(confidence) || (length(confidence) == 1L && is.na(confidence))) {
      ""
    } else {
      format(round(as.numeric(confidence)[1L], 4L), scientific = FALSE, trim = TRUE)
    }
    alert_str <- if (parse_bool_flag(alert)) "True" else "False"

    row_vals <- list(
      env$session_id,
      ts,
      as.character(behavior)[1L],
      ear_val,
      pose_str,
      conf_val,
      alert_str
    )

    env$row_count <- env$row_count + 1L
    if (env$defer_write) {
      env$buffer[[length(env$buffer) + 1L]] <- row_vals
    } else if (!is.null(env$con) && !env$closed) {
      writeLines(format_csv_row(row_vals), env$con, useBytes = FALSE)
      if ((env$row_count %% env$flush_every) == 0L) {
        flush(env$con)
      }
    }

    invisible(list(
      session_id = env$session_id,
      timestamp = ts,
      behavior = as.character(behavior)[1L],
      ear = if (nzchar(ear_val)) as.numeric(ear_val) else NULL,
      head_pose = pose_str,
      confidence = if (nzchar(conf_val)) as.numeric(conf_val) else NULL,
      alert = parse_bool_flag(alert)
    ))
  }

  env$close <- function() {
    if (env$closed) {
      return(invisible(NULL))
    }
    if (env$defer_write) {
      if (length(env$buffer) > 0L) {
        needs_header <- !file.exists(env$file_path) || isTRUE(file.info(env$file_path)$size == 0)
        fh <- file(env$file_path, open = "a", encoding = "UTF-8")
        on.exit(close(fh), add = TRUE)
        if (needs_header) {
          writeLines(format_csv_row(CSV_COLUMNS), fh, useBytes = FALSE)
        }
        lines <- vapply(env$buffer, format_csv_row, character(1L))
        writeLines(lines, fh, useBytes = FALSE)
        flush(fh)
        env$buffer <- list()
      }
    } else if (!is.null(env$con)) {
      tryCatch({
        flush(env$con)
        close(env$con)
      }, error = function(e) NULL)
      env$con <- NULL
    }
    env$closed <- TRUE
    invisible(NULL)
  }

  class(env) <- c("CsvEventLogger", "environment")
  env
}

parse_logger_cli_args <- function(args) {
  opts <- list(
    stream = FALSE,
    append = FALSE,
    log_dir = "logs",
    session_id = NULL,
    file_path = NULL,
    flush_every = 10L,
    defer_write = FALSE,
    behavior = NULL,
    ear = NULL,
    head_pose = NULL,
    confidence = NULL,
    alert = FALSE,
    timestamp = NULL
  )
  i <- 1L
  while (i <= length(args)) {
    flag <- args[i]
    if (flag == "--stream") {
      opts$stream <- TRUE
      i <- i + 1L
    } else if (flag == "--append") {
      opts$append <- TRUE
      i <- i + 1L
    } else if (flag == "--defer-write") {
      opts$defer_write <- TRUE
      i <- i + 1L
    } else if (flag == "--log-dir" && i < length(args)) {
      opts$log_dir <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--session-id" && i < length(args)) {
      opts$session_id <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--file-path" && i < length(args)) {
      opts$file_path <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--flush-every" && i < length(args)) {
      opts$flush_every <- as.integer(args[i + 1L])
      i <- i + 2L
    } else if (flag == "--behavior" && i < length(args)) {
      opts$behavior <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--ear" && i < length(args)) {
      opts$ear <- as.numeric(args[i + 1L])
      i <- i + 2L
    } else if (flag == "--head-pose" && i < length(args)) {
      opts$head_pose <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--confidence" && i < length(args)) {
      opts$confidence <- as.numeric(args[i + 1L])
      i <- i + 2L
    } else if (flag == "--alert" && i < length(args)) {
      opts$alert <- parse_bool_flag(args[i + 1L])
      i <- i + 2L
    } else if (flag == "--timestamp" && i < length(args)) {
      opts$timestamp <- args[i + 1L]
      i <- i + 2L
    } else {
      stop(sprintf("Unknown or incomplete argument: %s", flag))
    }
  }
  opts
}

run_logger_stream <- function(opts) {
  logger <- create_csv_event_logger(
    log_dir = opts$log_dir,
    session_id = opts$session_id,
    flush_every = opts$flush_every,
    file_path = opts$file_path,
    defer_write = opts$defer_write
  )
  on.exit(logger$close(), add = TRUE)

  handshake <- jsonlite::toJSON(
    list(session_id = logger$session_id, file_path = logger$file_path),
    auto_unbox = TRUE
  )
  cat(handshake, "\n", sep = "")
  flush(stdout())

  con <- file("stdin", open = "r", encoding = "UTF-8")
  on.exit(tryCatch(close(con), error = function(e) NULL), add = TRUE)

  repeat {
    line <- readLines(con, n = 1L, warn = FALSE)
    if (length(line) == 0L) {
      break
    }
    trimmed <- trimws(line)
    if (!nzchar(trimmed)) {
      next
    }
    payload <- tryCatch(
      jsonlite::fromJSON(trimmed, simplifyVector = FALSE),
      error = function(e) NULL
    )
    if (is.null(payload)) {
      next
    }
    if (identical(payload$`__cmd__`, "close")) {
      break
    }
    logger$log_event(
      behavior = payload$behavior,
      ear = payload$ear,
      head_pose = payload$head_pose,
      confidence = payload$confidence,
      alert = payload$alert,
      timestamp = payload$timestamp
    )
  }

  logger$close()
}

main_logger <- function() {
  opts <- parse_logger_cli_args(commandArgs(trailingOnly = TRUE))
  if (opts$stream) {
    run_logger_stream(opts)
  } else if (opts$append) {
    if (is.null(opts$behavior) || !nzchar(opts$behavior)) {
      stop("--behavior is required with --append")
    }
    logger <- create_csv_event_logger(
      log_dir = opts$log_dir,
      session_id = opts$session_id,
      flush_every = 1L,
      file_path = opts$file_path,
      defer_write = FALSE
    )
    on.exit(logger$close(), add = TRUE)
    logger$log_event(
      behavior = opts$behavior,
      ear = opts$ear,
      head_pose = opts$head_pose,
      confidence = opts$confidence,
      alert = opts$alert,
      timestamp = opts$timestamp
    )
    logger$close()
  } else {
    cat("Usage: Rscript src/milestone_2_4_logger.R --stream [--log-dir logs] [--session-id ID] [--file-path PATH] [--flush-every 10] [--defer-write]\n")
  }
}

if (sys.nframe() == 0L) {
  main_logger()
}
