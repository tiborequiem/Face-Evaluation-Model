#!/usr/bin/env Rscript
# Milestone 2.5A: Statistical Analytics, Episode Grouping & Evaluation Metrics (R)

suppressPackageStartupMessages(invisible(lapply(
  c("dplyr", "lubridate", "readr"),
  library, character.only = TRUE
)))

REQUIRED_COLUMNS <- c("Session_ID", "Timestamp", "Behavior", "EAR", "Head_Pose", "Confidence", "Alert")
NON_RISKY_BEHAVIORS <- c("Normal", "Calibrating")
UNSAFE_TARGETS <- c("Using Phone", "Eating", "Drinking")

`%||%` <- function(x, y) if (is.null(x) || !length(x)) y else x
empty_named_list <- function() structure(list(), names = character(0))
fmt_or_none <- function(val) if (is.null(val) || (length(val) == 1L && is.na(val))) "None" else as.character(val)

parse_dms_timestamps <- function(x) {
  raw <- trimws(ifelse(is.na(x), "", as.character(x)))
  raw <- ifelse(grepl("^\\d{1,2}:\\d{2}", raw), paste(Sys.Date(), raw), raw)
  suppressWarnings(lubridate::parse_date_time(
    raw, c("Ymd HMSz", "Ymd HMS OS", "Ymd HMS", "Ymd HM"), tz = "UTC", quiet = TRUE
  ))
}

parse_freq_seconds <- function(freq = "10s") {
  s <- tolower(trimws(as.character(freq)[1L]))
  m <- regmatches(s, regexec("^([0-9]+(?:\\.[0-9]+)?)\\s*([a-z]*)$", s))[[1L]]
  if (length(m) < 3L) return(10L)
  mult <- if (grepl("^m|^t$", m[3L])) 60 else if (grepl("^h", m[3L])) 3600 else 1
  max(1L, as.integer(round(as.numeric(m[2L]) * mult)))
}

load_events <- function(csv_path) {
  df <- dplyr::bind_rows(lapply(as.character(csv_path), function(p) {
    part <- as.data.frame(readr::read_csv(
      p, col_types = readr::cols(.default = readr::col_character()), show_col_types = FALSE, progress = FALSE
    ), stringsAsFactors = FALSE)
    missing <- setdiff(REQUIRED_COLUMNS, names(part))
    if (length(missing) > 0L) stop(sprintf("Missing required CSV columns: %s", paste(missing, collapse = ", ")))
    part
  }))
  df$Timestamp_dt <- parse_dms_timestamps(df$Timestamp)
  df$EAR_num <- suppressWarnings(as.numeric(df$EAR))
  df$Confidence_num <- suppressWarnings(as.numeric(df$Confidence))
  df$Alert_bool <- tolower(trimws(ifelse(is.na(df$Alert), "", df$Alert))) %in% c("true", "1", "yes", "on")
  df$Behavior <- trimws(ifelse(is.na(df$Behavior), "", df$Behavior))
  df$Session_ID <- trimws(ifelse(is.na(df$Session_ID), "", df$Session_ID))
  df
}

load_multiple_events <- function(csv_paths) {
  if (!length(csv_paths)) stop("No CSV paths provided.")
  load_events(csv_paths)
}

extract_behavior_episodes <- function(df, gap_threshold_sec = 5.0) {
  if (!nrow(df)) return(data.frame(Session_ID = character(), Behavior = character(), duration_sec = numeric()))
  df$.ord <- seq_len(nrow(df))
  df |>
    dplyr::group_by(Session_ID) |>
    dplyr::arrange(Timestamp_dt, .ord, .by_group = TRUE) |>
    dplyr::mutate(
      gap = as.numeric(difftime(Timestamp_dt, dplyr::lag(Timestamp_dt), units = "secs")),
      ep_id = cumsum(is.na(dplyr::lag(Behavior)) | Behavior != dplyr::lag(Behavior) | (!is.na(gap) & gap > gap_threshold_sec))
    ) |>
    dplyr::group_by(Session_ID, ep_id, Behavior) |>
    dplyr::summarise(
      start_time = { v <- Timestamp_dt[!is.na(Timestamp_dt)]; if (length(v)) v[1L] else as.POSIXct(NA) },
      end_time = { v <- Timestamp_dt[!is.na(Timestamp_dt)]; if (length(v)) v[length(v)] else as.POSIXct(NA) },
      duration_sec = if (!is.na(start_time) && !is.na(end_time)) round(max(0, as.numeric(difftime(end_time, start_time, units = "secs"))), 2L) else 0,
      row_count = dplyr::n(),
      alert_any = any(Alert_bool),
      .groups = "drop"
    )
}

summarize_behavior_episodes <- function(episodes_df, behavior) {
  sub <- episodes_df[episodes_df$Behavior == behavior, , drop = FALSE]
  if (!nrow(sub)) return(list(events = 0L, total_duration_sec = 0, mean_duration_sec = 0, max_duration_sec = 0))
  list(
    events = as.integer(nrow(sub)),
    total_duration_sec = round(sum(sub$duration_sec), 2L),
    mean_duration_sec = round(mean(sub$duration_sec), 2L),
    max_duration_sec = round(max(sub$duration_sec), 2L)
  )
}

sorted_counts_list <- function(vec) {
  if (!length(vec)) return(empty_named_list())
  tbl <- sort(table(vec), decreasing = TRUE)
  stats::setNames(lapply(as.integer(tbl), identity), names(tbl))
}

pct_map <- function(counts, total) {
  if (!length(counts)) return(empty_named_list())
  stats::setNames(lapply(counts, function(k) if (total > 0L) round(k / total * 100, 2L) else 0), names(counts))
}

compute_confidence_by_behavior <- function(df) {
  behaviors <- unique(df$Behavior)
  if (!length(behaviors)) return(empty_named_list())
  stats::setNames(lapply(behaviors, function(b) {
    vals <- df$Confidence_num[df$Behavior == b & !is.na(df$Confidence_num)]
    if (!length(vals)) return(list(count = 0L, mean = NULL, std = NULL, min = NULL, q25 = NULL, median = NULL, q75 = NULL, max = NULL))
    qs <- as.numeric(stats::quantile(vals, c(0.25, 0.5, 0.75), names = FALSE))
    list(
      count = as.integer(length(vals)), mean = round(mean(vals), 4L),
      std = round(sqrt(mean((vals - mean(vals))^2)), 4L), min = round(min(vals), 4L),
      q25 = round(qs[1L], 4L), median = round(qs[2L], 4L), q75 = round(qs[3L], 4L), max = round(max(vals), 4L)
    )
  }), behaviors)
}

compute_time_patterns <- function(df) {
  ts_df <- df[!is.na(df$Timestamp_dt), , drop = FALSE]
  risky <- ts_df[!(ts_df$Behavior %in% NON_RISKY_BEHAVIORS), , drop = FALSE]
  if (!nrow(risky)) return(list(peak_risky_hour_utc = NULL, risky_by_hour_utc = empty_named_list(), risky_by_session_minute = empty_named_list()))

  hr_tbl <- table(format(risky$Timestamp_dt, "%H:00", tz = "UTC"))
  hr_keys <- sort(names(hr_tbl))
  starts <- tapply(ts_df$Timestamp_dt, ts_df$Session_ID, min)
  starts_vec <- as.POSIXct(as.numeric(starts[risky$Session_ID]), origin = "1970-01-01", tz = "UTC")
  min_tbl <- table(as.integer(floor(as.numeric(difftime(risky$Timestamp_dt, starts_vec, units = "secs")) / 60)))
  min_nums <- sort(as.integer(names(min_tbl)))
  list(
    peak_risky_hour_utc = hr_keys[which.max(as.integer(hr_tbl[hr_keys]))],
    risky_by_hour_utc = stats::setNames(lapply(hr_keys, function(k) as.integer(hr_tbl[[k]])), hr_keys),
    risky_by_session_minute = stats::setNames(lapply(min_nums, function(k) as.integer(min_tbl[[as.character(k)]])), sprintf("min_%d", min_nums))
  )
}

build_session_report <- function(df, gap_threshold_sec = 5.0) {
  eps <- extract_behavior_episodes(df, gap_threshold_sec)
  n <- as.integer(nrow(df))
  alerts <- as.integer(sum(df$Alert_bool))
  counts <- sorted_counts_list(df$Behavior)
  pcts <- pct_map(counts, n)

  beh_sum <- if (length(counts)) stats::setNames(lapply(names(counts), function(b) {
    ep <- summarize_behavior_episodes(eps, b)
    list(count = counts[[b]], percentage = pcts[[b]], alert_count = as.integer(sum(df$Behavior == b & df$Alert_bool)),
         episode_count = ep$events, total_duration_sec = ep$total_duration_sec,
         mean_episode_duration_sec = ep$mean_duration_sec, max_episode_duration_sec = ep$max_duration_sec)
  }), names(counts)) else empty_named_list()

  ear <- df$EAR_num[!is.na(df$EAR_num)]
  conf <- df$Confidence_num[!is.na(df$Confidence_num)]
  sessions <- lapply(unique(df$Session_ID), function(sid) {
    s <- df[df$Session_ID == sid, , drop = FALSE]
    se <- eps[eps$Session_ID == sid, , drop = FALSE]
    st <- s$Timestamp_dt[!is.na(s$Timestamp_dt)]
    sc <- sorted_counts_list(s$Behavior)
    sn <- nrow(s)
    sa <- sum(s$Alert_bool)
    sr <- sum(!(s$Behavior %in% NON_RISKY_BEHAVIORS))
    list(
      session_id = sid, events = as.integer(sn), alerts = as.integer(sa),
      alert_rate_pct = if (sn) round(sa / sn * 100, 2L) else 0,
      duration_sec = if (length(st) >= 2L) round(as.numeric(difftime(max(st), min(st), units = "secs")), 2L) else 0,
      risky_events = as.integer(sr), risky_rate_pct = if (sn) round(sr / sn * 100, 2L) else 0,
      top_behaviors = if (length(sc)) sc[seq_len(min(3L, length(sc)))] else empty_named_list(),
      behavior_counts = sc, behavior_percentages = pct_map(sc, sn),
      drowsiness_events = summarize_behavior_episodes(se, "Drowsy"),
      distraction_events = summarize_behavior_episodes(se, "Distracted"),
      unsafe_behavior_events = stats::setNames(lapply(UNSAFE_TARGETS, function(b) summarize_behavior_episodes(se, b)), UNSAFE_TARGETS)
    )
  })

  list(
    total_events = n, total_alerts = alerts, alert_rate_pct = if (n) round(alerts / n * 100, 2L) else 0,
    duration_sec = round(sum(vapply(sessions, `[[`, numeric(1L), "duration_sec")), 2L),
    mean_confidence = if (length(conf)) round(mean(conf), 4L) else NULL,
    ear_summary = if (length(ear)) list(mean = round(mean(ear), 4L), std = if (length(ear) >= 2L) round(stats::sd(ear), 4L) else NULL, min = round(min(ear), 4L), max = round(max(ear), 4L)) else list(mean = NULL, std = NULL, min = NULL, max = NULL),
    behavior_counts = counts, behavior_percentages = pcts, behavior_summary = beh_sum,
    drowsiness_summary = summarize_behavior_episodes(eps, "Drowsy"),
    distraction_summary = summarize_behavior_episodes(eps, "Distracted"),
    unsafe_behaviors_summary = stats::setNames(lapply(UNSAFE_TARGETS, function(b) c(list(rows = counts[[b]] %||% 0L, percentage = pcts[[b]] %||% 0), summarize_behavior_episodes(eps, b))), UNSAFE_TARGETS),
    confidence_by_behavior = compute_confidence_by_behavior(df),
    time_patterns = compute_time_patterns(df),
    sessions = unname(sessions)
  )
}

compute_classification_metrics <- function(y_true, y_pred) {
  yt <- trimws(as.character(y_true))
  yp <- trimws(as.character(y_pred))
  lbls <- sort(unique(c(yt, yp)))
  cm <- unclass(table(factor(yt, lbls), factor(yp, lbls)))
  tp <- diag(cm)
  sup <- rowSums(cm)
  prec <- ifelse(colSums(cm) > 0L, tp / colSums(cm), 0)
  rec <- ifelse(sup > 0L, tp / sup, 0)
  f1 <- ifelse((prec + rec) > 0, 2 * prec * rec / (prec + rec), 0)
  act <- sup > 0L
  list(
    accuracy = round(if (sum(cm)) sum(tp) / sum(cm) else 0, 4L),
    macro_precision = round(mean(prec[act]), 4L), macro_recall = round(mean(rec[act]), 4L), macro_f1 = round(mean(f1[act]), 4L),
    weighted_precision = round(stats::weighted.mean(prec[act], sup[act]), 4L),
    weighted_recall = round(stats::weighted.mean(rec[act], sup[act]), 4L),
    weighted_f1 = round(stats::weighted.mean(f1[act], sup[act]), 4L),
    per_class = stats::setNames(lapply(seq_along(lbls), function(i) {
      list(support = as.integer(sup[i]), precision = unname(round(prec[i], 4L)), recall = unname(round(rec[i], 4L)), f1 = unname(round(f1[i], 4L)))
    }), lbls),
    labels = as.list(lbls),
    matrix = lapply(seq_len(nrow(cm)), function(r) as.integer(cm[r, ]))
  )
}

build_markdown_report <- function(report, cm_info = NULL) {
  es <- report$ear_summary
  dr <- report$drowsiness_summary
  ds <- report$distraction_summary
  lines <- c(
    "# Face-Evaluation-Model Session Report",
    sprintf("- **Sessions:** %d | **Events:** %d | **Alerts:** %d (%s%%) | **Duration:** %ss | **Mean Conf:** %s",
            length(report$sessions), report$total_events, report$total_alerts, report$alert_rate_pct, report$duration_sec, fmt_or_none(report$mean_confidence)),
    sprintf("- **EAR Summary:** mean=%s, std=%s, min=%s, max=%s", fmt_or_none(es$mean), fmt_or_none(es$std), fmt_or_none(es$min), fmt_or_none(es$max)),
    "", "## Behavior Frequency & Percentage",
    "| Behavior | Count | % | Episodes | Duration (s) | Alerts |", "|---|---:|---:|---:|---:|---:|",
    vapply(names(report$behavior_summary), function(b) {
      i <- report$behavior_summary[[b]]
      sprintf("| %s | %d | %s%% | %d | %s | %d |", b, i$count, i$percentage, i$episode_count, i$total_duration_sec, i$alert_count)
    }, character(1L)),
    "", "## Drowsiness & Distraction Summary",
    sprintf("- **Drowsy:** %d episodes, total %ss (mean %ss, max %ss)", dr$events, dr$total_duration_sec, dr$mean_duration_sec, dr$max_duration_sec),
    sprintf("- **Distracted:** %d episodes, total %ss (mean %ss, max %ss)", ds$events, ds$total_duration_sec, ds$mean_duration_sec, ds$max_duration_sec),
    "", "## Confidence Score by Behavior",
    "| Behavior | Count | Mean | Std | Min | Median | Max |", "|---|---:|---:|---:|---:|---:|---:|",
    vapply(names(report$confidence_by_behavior), function(b) {
      c <- report$confidence_by_behavior[[b]]
      sprintf("| %s | %d | %s | %s | %s | %s | %s |", b, c$count, fmt_or_none(c$mean), fmt_or_none(c$std), fmt_or_none(c$min), fmt_or_none(c$median), fmt_or_none(c$max))
    }, character(1L)),
    "", "## Session Comparison",
    "| Session_ID | Events | Alerts | Alert Rate | Duration (s) | Drowsy Eps | Distracted Eps | Risky Rate |", "|---|---:|---:|---:|---:|---:|---:|---:|",
    vapply(report$sessions, function(s) {
      sprintf("| %s | %d | %d | %s%% | %s | %d | %d | %s%% |", s$session_id, s$events, s$alerts, s$alert_rate_pct, s$duration_sec, s$drowsiness_events$events, s$distraction_events$events, s$risky_rate_pct)
    }, character(1L))
  )
  if (!is.null(cm_info)) {
    lines <- c(
      lines, "", "## Classification Evaluation Metrics",
      sprintf("- **Accuracy:** %.2f%% | **Macro P/R/F1:** %.2f%% / %.2f%% / %.2f%%",
              cm_info$accuracy * 100, cm_info$macro_precision * 100, cm_info$macro_recall * 100, cm_info$macro_f1 * 100),
      "", "| Class | Support | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|",
      vapply(names(cm_info$per_class), function(cls) {
        m <- cm_info$per_class[[cls]]
        sprintf("| %s | %d | %.2f%% | %.2f%% | %.2f%% |", cls, m$support, m$precision * 100, m$recall * 100, m$f1 * 100)
      }, character(1L))
    )
  }
  paste(lines, collapse = "\n")
}
