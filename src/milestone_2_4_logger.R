#!/usr/bin/env Rscript
# Milestone 2.4: Structured CSV Event Logger (R implementation)

suppressPackageStartupMessages(library(jsonlite))

CSV_COLUMNS <- c("Session_ID", "Timestamp", "Behavior", "EAR", "Head_Pose", "Confidence", "Alert")

utc_iso_millis <- function(t = Sys.time()) {
  format(as.POSIXct(t, tz = "UTC"), "%Y-%m-%dT%H:%M:%OS3+00:00", tz = "UTC")
}

random_hex <- function(n = 6L) {
  paste0(sample(c(0:9, letters[1:6]), n, replace = TRUE), collapse = "")
}

format_csv_field <- function(val) {
  s <- if (is.null(val) || (length(val) == 1L && is.na(val))) "" else as.character(val)[1L]
  if (grepl('[,"\r\n]', s)) paste0('"', gsub('"', '""', s, fixed = TRUE), '"') else s
}

format_csv_row <- function(vals) {
  paste0(vapply(vals, format_csv_field, character(1L)), collapse = ",")
}

format_num4 <- function(x) {
  if (is.null(x) || (length(x) == 1L && is.na(x))) ""
  else format(round(as.numeric(x)[1L], 4L), scientific = FALSE, trim = TRUE)
}

format_head_pose <- function(pose) {
  if (is.null(pose) || length(pose) == 0L || (length(pose) == 1L && is.na(pose))) return("")
  if (is.character(pose) && length(pose) == 1L) return(pose)
  if (is.list(pose) && any(c("pitch", "yaw", "roll") %in% names(pose))) {
    p <- as.numeric(pose$pitch %||% 0)
    y <- as.numeric(pose$yaw %||% 0)
    r <- as.numeric(pose$roll %||% 0)
    return(sprintf("P:%.1f|Y:%.1f|R:%.1f", p, y, r))
  }
  if ((is.numeric(pose) || is.list(pose)) && length(pose) >= 2L) {
    v <- as.numeric(unlist(pose, use.names = FALSE))
    return(sprintf("P:%.1f|Y:%.1f|R:%.1f", v[1L], v[2L], if (length(v) >= 3L) v[3L] else 0))
  }
  as.character(pose)[1L]
}

`%||%` <- function(x, y) if (is.null(x) || length(x) == 0L) y else x

parse_bool_flag <- function(val) {
  if (is.null(val) || length(val) == 0L) return(FALSE)
  if (is.logical(val)) return(isTRUE(val[1L]))
  if (is.numeric(val)) return(!is.na(val[1L]) && val[1L] != 0)
  tolower(trimws(as.character(val)[1L])) %in% c("true", "1", "yes", "on")
}

create_csv_event_logger <- function(log_dir = "logs", session_id = NULL, flush_every = 10L,
                                    file_path = NULL, defer_write = FALSE) {
  stamp <- format(as.POSIXct(Sys.time(), tz = "UTC"), "%Y%m%d_%H%M%S", tz = "UTC")
  sid <- if (is.null(session_id) || !nzchar(trimws(as.character(session_id)))) {
    sprintf("sess_%s_%s", stamp, random_hex(6L))
  } else as.character(session_id)[1L]

  use_file <- !is.null(file_path) && nzchar(trimws(as.character(file_path)))
  resolved_file <- if (use_file) as.character(file_path)[1L] else file.path(log_dir, sprintf("events_%s.csv", sid))
  dir.create(dirname(resolved_file), recursive = TRUE, showWarnings = FALSE)

  env <- new.env(parent = emptyenv())
  env$session_id <- sid
  env$file_path <- resolved_file
  env$flush_every <- max(1L, as.integer(flush_every))
  env$defer_write <- isTRUE(defer_write)
  env$row_count <- 0L
  env$buffer <- list()
  env$closed <- FALSE
  env$con <- NULL

  open_csv <- function() {
    needs_hdr <- !file.exists(resolved_file) || isTRUE(file.info(resolved_file)$size == 0)
    fh <- file(resolved_file, open = "a", encoding = "UTF-8")
    if (needs_hdr) {
      writeLines(format_csv_row(CSV_COLUMNS), fh, useBytes = FALSE)
      flush(fh)
    }
    fh
  }

  if (!env$defer_write) env$con <- open_csv()

  env$log_event <- function(behavior, ear = NULL, head_pose = NULL, confidence = NULL,
                            alert = FALSE, timestamp = NULL) {
    ts <- if (is.null(timestamp) || !nzchar(trimws(as.character(timestamp)))) utc_iso_millis() else as.character(timestamp)[1L]
    pose_str <- format_head_pose(head_pose)
    ear_val <- format_num4(ear)
    conf_val <- format_num4(confidence)
    alert_bool <- parse_bool_flag(alert)
    row_vals <- list(env$session_id, ts, as.character(behavior)[1L], ear_val, pose_str,
                     conf_val, if (alert_bool) "True" else "False")

    env$row_count <- env$row_count + 1L
    if (env$defer_write) {
      env$buffer[[length(env$buffer) + 1L]] <- row_vals
    } else if (!is.null(env$con) && !env$closed) {
      writeLines(format_csv_row(row_vals), env$con, useBytes = FALSE)
      if ((env$row_count %% env$flush_every) == 0L) flush(env$con)
    }

    invisible(list(
      session_id = env$session_id, timestamp = ts, behavior = as.character(behavior)[1L],
      ear = if (nzchar(ear_val)) as.numeric(ear_val) else NULL, head_pose = pose_str,
      confidence = if (nzchar(conf_val)) as.numeric(conf_val) else NULL, alert = alert_bool
    ))
  }

  env$close <- function() {
    if (env$closed) return(invisible(NULL))
    if (env$defer_write && length(env$buffer) > 0L) {
      fh <- open_csv()
      on.exit(close(fh), add = TRUE)
      writeLines(vapply(env$buffer, format_csv_row, character(1L)), fh, useBytes = FALSE)
      flush(fh)
      env$buffer <- list()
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
  opts <- list(stream = FALSE, append = FALSE, defer_write = FALSE, log_dir = "logs",
               session_id = NULL, file_path = NULL, flush_every = 10L, behavior = NULL,
               ear = NULL, head_pose = NULL, confidence = NULL, alert = FALSE, timestamp = NULL)
  val_flags <- c("--log-dir" = "log_dir", "--session-id" = "session_id", "--file-path" = "file_path",
                 "--flush-every" = "flush_every", "--behavior" = "behavior", "--ear" = "ear",
                 "--head-pose" = "head_pose", "--confidence" = "confidence", "--alert" = "alert",
                 "--timestamp" = "timestamp")
  i <- 1L
  while (i <= length(args)) {
    f <- args[i]
    if (f %in% c("--stream", "--append", "--defer-write")) {
      opts[[gsub("-", "_", sub("^--", "", f))]] <- TRUE
      i <- i + 1L
    } else if (f %in% names(val_flags) && i < length(args)) {
      k <- val_flags[[f]]
      v <- args[i + 1L]
      opts[[k]] <- if (k == "flush_every") {
        as.integer(v)
      } else if (k %in% c("ear", "confidence")) {
        as.numeric(v)
      } else if (k == "alert") {
        parse_bool_flag(v)
      } else {
        v
      }
      i <- i + 2L
    } else {
      stop(sprintf("Unknown or incomplete argument: %s", f))
    }
  }
  opts
}

run_logger_stream <- function(opts) {
  logger <- create_csv_event_logger(opts$log_dir, opts$session_id, opts$flush_every,
                                    opts$file_path, opts$defer_write)
  on.exit(logger$close(), add = TRUE)
  cat(jsonlite::toJSON(list(session_id = logger$session_id, file_path = logger$file_path),
                       auto_unbox = TRUE), "\n", sep = "")
  flush(stdout())

  con <- file("stdin", open = "r", encoding = "UTF-8")
  on.exit(tryCatch(close(con), error = function(e) NULL), add = TRUE)
  repeat {
    line <- readLines(con, n = 1L, warn = FALSE)
    if (length(line) == 0L) break
    trimmed <- trimws(line)
    if (!nzchar(trimmed)) next
    p <- tryCatch(jsonlite::fromJSON(trimmed, simplifyVector = FALSE), error = function(e) NULL)
    if (is.null(p)) next
    if (identical(p$`__cmd__`, "close")) break
    logger$log_event(p$behavior, p$ear, p$head_pose, p$confidence, p$alert, p$timestamp)
  }
  logger$close()
}

main_logger <- function() {
  opts <- parse_logger_cli_args(commandArgs(trailingOnly = TRUE))
  if (opts$stream) return(run_logger_stream(opts))
  if (opts$append) {
    if (is.null(opts$behavior) || !nzchar(opts$behavior)) stop("--behavior is required with --append")
    logger <- create_csv_event_logger(opts$log_dir, opts$session_id, 1L, opts$file_path, FALSE)
    on.exit(logger$close(), add = TRUE)
    logger$log_event(opts$behavior, opts$ear, opts$head_pose, opts$confidence, opts$alert, opts$timestamp)
    return(logger$close())
  }
  cat("Usage: Rscript src/milestone_2_4_logger.R --stream [--log-dir logs] [--session-id ID] [--file-path PATH] [--flush-every 10] [--defer-write]\n")
}

if (sys.nframe() == 0L) main_logger()
