#!/usr/bin/env Rscript
# Milestone 2.5: Statistical Analysis & Visualization Dashboard (R implementation)

suppressPackageStartupMessages({
  library(ggplot2)
  library(grid)
  library(jsonlite)
  library(lubridate)
  library(readr)
})

REQUIRED_COLUMNS <- c(
  "Session_ID",
  "Timestamp",
  "Behavior",
  "EAR",
  "Head_Pose",
  "Confidence",
  "Alert"
)

NON_RISKY_BEHAVIORS <- c("Normal", "Calibrating")
KEY_RISKY_BEHAVIORS <- c(
  "Drowsy",
  "Distracted",
  "Using Phone",
  "Eating",
  "Drinking",
  "No Driver"
)

empty_named_list <- function() {
  structure(list(), names = character(0))
}

round_num <- function(x, digits = 2L) {
  if (is.null(x) || length(x) == 0L || is.na(x)) {
    return(NULL)
  }
  round(as.numeric(x), digits)
}

parse_dms_timestamps <- function(x) {
  raw <- trimws(as.character(x))
  parsed <- rep(as.POSIXct(NA_real_, origin = "1970-01-01", tz = "UTC"), length(raw))
  if (length(raw) == 0L) {
    return(parsed)
  }

  raw[is.na(raw)] <- ""

  iso_mask <- nzchar(raw) & grepl("T", raw, fixed = TRUE)
  if (any(iso_mask)) {
    iso_vals <- suppressWarnings(lubridate::ymd_hms(raw[iso_mask], tz = "UTC", quiet = TRUE))
    parsed[iso_mask] <- iso_vals
  }

  dt_mask <- nzchar(raw) & !iso_mask & grepl("\\d{4}-\\d{2}-\\d{2}", raw)
  if (any(dt_mask)) {
    dt_vals <- suppressWarnings(
      lubridate::parse_date_time(
        raw[dt_mask],
        orders = c("Ymd HMS", "Ymd HM", "Ymd HMS OS", "Ymd HMSz"),
        tz = "UTC",
        quiet = TRUE
      )
    )
    parsed[dt_mask] <- dt_vals
  }

  time_mask <- nzchar(raw) & !iso_mask & !dt_mask & grepl("^\\d{1,2}:\\d{2}(:\\d{2}(\\.\\d+)?)?$", raw)
  if (any(time_mask)) {
    today_str <- format(as.Date(Sys.time(), tz = "UTC"), "%Y-%m-%d")
    time_vals <- suppressWarnings(
      lubridate::parse_date_time(
        paste(today_str, raw[time_mask]),
        orders = c("Ymd HMS", "Ymd HM", "Ymd HMS OS"),
        tz = "UTC",
        quiet = TRUE
      )
    )
    parsed[time_mask] <- time_vals
  }

  parsed
}

parse_freq_seconds <- function(freq = "10s") {
  s <- tolower(trimws(as.character(freq)[1L]))
  m <- regexec("^([0-9]+(?:\\.[0-9]+)?)\\s*([a-z]*)$", s)
  parts <- regmatches(s, m)[[1L]]
  if (length(parts) >= 3L) {
    val <- as.numeric(parts[2L])
    unit <- parts[3L]
    mult <- if (unit %in% c("", "s", "sec", "secs", "second", "seconds")) {
      1
    } else if (unit %in% c("m", "min", "mins", "minute", "minutes", "t")) {
      60
    } else if (unit %in% c("h", "hr", "hrs", "hour", "hours")) {
      3600
    } else {
      1
    }
    return(max(1L, as.integer(round(val * mult))))
  }
  10L
}

load_events <- function(csv_path) {
  path <- as.character(csv_path)[1L]
  df <- readr::read_csv(
    path,
    col_types = readr::cols(.default = readr::col_character()),
    show_col_types = FALSE,
    progress = FALSE
  )
  df <- as.data.frame(df, stringsAsFactors = FALSE)

  missing <- setdiff(REQUIRED_COLUMNS, names(df))
  if (length(missing) > 0L) {
    stop(sprintf("Missing required CSV columns: %s", paste(missing, collapse = ", ")))
  }

  df$Timestamp_dt <- parse_dms_timestamps(df$Timestamp)
  df$EAR_num <- suppressWarnings(as.numeric(df$EAR))
  df$Confidence_num <- suppressWarnings(as.numeric(df$Confidence))
  df$Alert_bool <- tolower(trimws(ifelse(is.na(df$Alert), "", as.character(df$Alert)))) %in%
    c("true", "1", "yes", "on")
  df$Behavior <- trimws(ifelse(is.na(df$Behavior), "", as.character(df$Behavior)))
  df$Session_ID <- trimws(ifelse(is.na(df$Session_ID), "", as.character(df$Session_ID)))
  df
}

load_multiple_events <- function(csv_paths) {
  paths <- as.character(csv_paths)
  if (length(paths) == 0L) {
    stop("No CSV paths provided.")
  }
  frames <- lapply(paths, load_events)
  all_cols <- unique(unlist(lapply(frames, names)))
  aligned <- lapply(frames, function(f) {
    for (col in setdiff(all_cols, names(f))) {
      f[[col]] <- NA
    }
    f[, all_cols, drop = FALSE]
  })
  do.call(rbind, aligned)
}

extract_behavior_episodes <- function(df, gap_threshold_sec = 5.0) {
  empty_df <- data.frame(
    Session_ID = character(0),
    Behavior = character(0),
    start_time = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    end_time = as.POSIXct(numeric(0), origin = "1970-01-01", tz = "UTC"),
    duration_sec = numeric(0),
    row_count = integer(0),
    alert_any = logical(0),
    stringsAsFactors = FALSE
  )
  if (nrow(df) == 0L) {
    return(empty_df)
  }

  session_order <- unique(df$Session_ID)
  ep_rows <- list()

  for (sid in session_order) {
    sdf <- df[df$Session_ID == sid, , drop = FALSE]
    if (nrow(sdf) == 0L) next

    sdf$.orig_idx <- seq_len(nrow(sdf))
    if (any(!is.na(sdf$Timestamp_dt))) {
      ord <- order(sdf$Timestamp_dt, sdf$.orig_idx, na.last = TRUE)
      sdf <- sdf[ord, , drop = FALSE]
    }

    behaviors <- sdf$Behavior
    timestamps <- sdf$Timestamp_dt
    alerts <- sdf$Alert_bool
    n <- nrow(sdf)

    ep_start <- 1L
    for (i in 2:(n + 1L)) {
      split <- (i > n)
      if (!split) {
        same_behavior <- identical(behaviors[i], behaviors[i - 1L])
        t_prev <- timestamps[i - 1L]
        t_curr <- timestamps[i]
        if (!is.na(t_prev) && !is.na(t_curr)) {
          gap <- as.numeric(difftime(t_curr, t_prev, units = "secs"))
          small_gap <- gap <= gap_threshold_sec
        } else {
          small_gap <- TRUE
        }
        split <- !(same_behavior && small_gap)
      }

      if (split) {
        idx_range <- ep_start:(i - 1L)
        ep_ts <- timestamps[idx_range]
        ep_ts_valid <- ep_ts[!is.na(ep_ts)]
        start_ts <- if (length(ep_ts_valid) > 0L) ep_ts_valid[1L] else as.POSIXct(NA_real_, origin = "1970-01-01", tz = "UTC")
        end_ts <- if (length(ep_ts_valid) > 0L) ep_ts_valid[length(ep_ts_valid)] else as.POSIXct(NA_real_, origin = "1970-01-01", tz = "UTC")
        duration <- if (!is.na(start_ts) && !is.na(end_ts)) {
          round(max(0.0, as.numeric(difftime(end_ts, start_ts, units = "secs"))), 2L)
        } else {
          0.0
        }
        ep_rows[[length(ep_rows) + 1L]] <- data.frame(
          Session_ID = sid,
          Behavior = behaviors[ep_start],
          start_time = start_ts,
          end_time = end_ts,
          duration_sec = duration,
          row_count = length(idx_range),
          alert_any = any(alerts[idx_range]),
          stringsAsFactors = FALSE
        )
        ep_start <- i
      }
    }
  }

  if (length(ep_rows) == 0L) {
    return(empty_df)
  }
  do.call(rbind, ep_rows)
}

summarize_behavior_episodes <- function(episodes_df, behavior) {
  sub <- episodes_df[episodes_df$Behavior == behavior, , drop = FALSE]
  if (nrow(sub) == 0L) {
    return(list(
      events = 0L,
      total_duration_sec = 0.0,
      mean_duration_sec = 0.0,
      max_duration_sec = 0.0
    ))
  }
  list(
    events = as.integer(nrow(sub)),
    total_duration_sec = round(sum(sub$duration_sec), 2L),
    mean_duration_sec = round(mean(sub$duration_sec), 2L),
    max_duration_sec = round(max(sub$duration_sec), 2L)
  )
}

compute_confidence_by_behavior <- function(df) {
  behaviors <- unique(df$Behavior)
  if (length(behaviors) == 0L) {
    return(empty_named_list())
  }
  result <- list()
  for (beh in behaviors) {
    conf <- df$Confidence_num[df$Behavior == beh]
    conf <- conf[!is.na(conf)]
    if (length(conf) == 0L) {
      result[[beh]] <- list(
        count = 0L,
        mean = NULL,
        std = NULL,
        min = NULL,
        q25 = NULL,
        median = NULL,
        q75 = NULL,
        max = NULL
      )
    } else {
      mu <- mean(conf)
      pop_std <- sqrt(mean((conf - mu)^2))
      qs <- as.numeric(stats::quantile(conf, probs = c(0.25, 0.5, 0.75), names = FALSE))
      result[[beh]] <- list(
        count = as.integer(length(conf)),
        mean = round(mu, 4L),
        std = round(pop_std, 4L),
        min = round(min(conf), 4L),
        q25 = round(qs[1L], 4L),
        median = round(qs[2L], 4L),
        q75 = round(qs[3L], 4L),
        max = round(max(conf), 4L)
      )
    }
  }
  result
}

compute_time_patterns <- function(df) {
  ts_df <- df[!is.na(df$Timestamp_dt), , drop = FALSE]
  if (nrow(ts_df) == 0L) {
    return(list(
      peak_risky_hour_utc = NULL,
      risky_by_hour_utc = empty_named_list(),
      risky_by_session_minute = empty_named_list()
    ))
  }

  risky <- ts_df[!(ts_df$Behavior %in% NON_RISKY_BEHAVIORS), , drop = FALSE]
  if (nrow(risky) == 0L) {
    return(list(
      peak_risky_hour_utc = NULL,
      risky_by_hour_utc = empty_named_list(),
      risky_by_session_minute = empty_named_list()
    ))
  }

  hours <- format(risky$Timestamp_dt, "%H:00", tz = "UTC")
  hour_tbl <- table(hours)
  hour_keys <- sort(names(hour_tbl))
  by_hour <- stats::setNames(
    lapply(hour_keys, function(k) as.integer(hour_tbl[[k]])),
    hour_keys
  )
  peak_hour <- if (length(hour_keys) > 0L) {
    hour_keys[which.max(as.integer(hour_tbl[hour_keys]))]
  } else {
    NULL
  }

  session_starts <- tapply(ts_df$Timestamp_dt, ts_df$Session_ID, min)
  starts_for_risky <- as.POSIXct(
    as.numeric(session_starts[risky$Session_ID]),
    origin = "1970-01-01",
    tz = "UTC"
  )
  elapsed_min <- as.integer(floor(as.numeric(difftime(risky$Timestamp_dt, starts_for_risky, units = "secs")) / 60.0))
  min_tbl <- table(elapsed_min)
  min_nums <- sort(as.integer(names(min_tbl)))
  by_min <- stats::setNames(
    lapply(min_nums, function(k) as.integer(min_tbl[[as.character(k)]])),
    sprintf("min_%d", min_nums)
  )

  list(
    peak_risky_hour_utc = peak_hour,
    risky_by_hour_utc = by_hour,
    risky_by_session_minute = by_min
  )
}

sorted_counts_list <- function(vec) {
  if (length(vec) == 0L) {
    return(empty_named_list())
  }
  tbl <- sort(table(vec), decreasing = TRUE)
  stats::setNames(lapply(as.integer(tbl), identity), names(tbl))
}

build_session_report <- function(df, gap_threshold_sec = 5.0) {
  total_events <- as.integer(nrow(df))
  total_alerts <- as.integer(sum(df$Alert_bool))
  alert_rate_pct <- if (total_events > 0L) round(total_alerts / total_events * 100.0, 2L) else 0.0

  episodes_df <- extract_behavior_episodes(df, gap_threshold_sec = gap_threshold_sec)

  valid_ts <- df$Timestamp_dt[!is.na(df$Timestamp_dt)]
  if (length(valid_ts) >= 2L) {
    session_spans <- vapply(unique(df$Session_ID), function(sid) {
      s_ts <- df$Timestamp_dt[df$Session_ID == sid]
      s_ts <- s_ts[!is.na(s_ts)]
      if (length(s_ts) >= 2L) {
        as.numeric(difftime(max(s_ts), min(s_ts), units = "secs"))
      } else {
        0.0
      }
    }, numeric(1L))
    duration_sec <- round(sum(session_spans), 2L)
  } else {
    duration_sec <- 0.0
  }

  ear_vals <- df$EAR_num[!is.na(df$EAR_num)]
  ear_summary <- if (length(ear_vals) > 0L) {
    ear_sd <- if (length(ear_vals) >= 2L) round(stats::sd(ear_vals), 4L) else NULL
    list(
      mean = round(mean(ear_vals), 4L),
      std = ear_sd,
      min = round(min(ear_vals), 4L),
      max = round(max(ear_vals), 4L)
    )
  } else {
    list(mean = NULL, std = NULL, min = NULL, max = NULL)
  }

  conf_vals <- df$Confidence_num[!is.na(df$Confidence_num)]
  conf_mean <- if (length(conf_vals) > 0L) round(mean(conf_vals), 4L) else NULL

  behavior_counts <- sorted_counts_list(df$Behavior)
  behavior_percentages <- if (length(behavior_counts) > 0L) {
    stats::setNames(
      lapply(names(behavior_counts), function(k) {
        if (total_events > 0L) round(behavior_counts[[k]] / total_events * 100.0, 2L) else 0.0
      }),
      names(behavior_counts)
    )
  } else {
    empty_named_list()
  }

  behavior_summary <- if (length(behavior_counts) > 0L) {
    stats::setNames(
      lapply(names(behavior_counts), function(beh) {
        ep_stats <- summarize_behavior_episodes(episodes_df, beh)
        alert_cnt <- as.integer(sum(df$Behavior == beh & df$Alert_bool))
        list(
          count = behavior_counts[[beh]],
          percentage = behavior_percentages[[beh]],
          alert_count = alert_cnt,
          episode_count = ep_stats$events,
          total_duration_sec = ep_stats$total_duration_sec,
          mean_episode_duration_sec = ep_stats$mean_duration_sec,
          max_episode_duration_sec = ep_stats$max_duration_sec
        )
      }),
      names(behavior_counts)
    )
  } else {
    empty_named_list()
  }

  confidence_by_behavior <- compute_confidence_by_behavior(df)
  drowsiness_summary <- summarize_behavior_episodes(episodes_df, "Drowsy")
  distraction_summary <- summarize_behavior_episodes(episodes_df, "Distracted")

  unsafe_targets <- c("Using Phone", "Eating", "Drinking")
  unsafe_behaviors_summary <- stats::setNames(
    lapply(unsafe_targets, function(beh) {
      ep_stats <- summarize_behavior_episodes(episodes_df, beh)
      rows_val <- if (!is.null(behavior_counts[[beh]])) behavior_counts[[beh]] else 0L
      pct_val <- if (!is.null(behavior_percentages[[beh]])) behavior_percentages[[beh]] else 0.0
      c(list(rows = rows_val, percentage = pct_val), ep_stats)
    }),
    unsafe_targets
  )

  time_patterns <- compute_time_patterns(df)

  session_ids <- unique(df$Session_ID)
  sessions <- lapply(session_ids, function(sid) {
    sdf <- df[df$Session_ID == sid, , drop = FALSE]
    s_total <- as.integer(nrow(sdf))
    s_alerts <- as.integer(sum(sdf$Alert_bool))
    s_ts <- sdf$Timestamp_dt[!is.na(sdf$Timestamp_dt)]
    s_dur <- if (length(s_ts) >= 2L) {
      round(as.numeric(difftime(max(s_ts), min(s_ts), units = "secs")), 2L)
    } else {
      0.0
    }
    s_counts <- sorted_counts_list(sdf$Behavior)
    s_pcts <- if (length(s_counts) > 0L) {
      stats::setNames(
        lapply(names(s_counts), function(k) {
          if (s_total > 0L) round(s_counts[[k]] / s_total * 100.0, 2L) else 0.0
        }),
        names(s_counts)
      )
    } else {
      empty_named_list()
    }
    top_n <- min(3L, length(s_counts))
    top_behaviors <- if (top_n > 0L) s_counts[seq_len(top_n)] else empty_named_list()

    s_eps <- episodes_df[episodes_df$Session_ID == sid, , drop = FALSE]
    s_risky <- as.integer(sum(!(sdf$Behavior %in% NON_RISKY_BEHAVIORS)))

    list(
      session_id = sid,
      events = s_total,
      alerts = s_alerts,
      alert_rate_pct = if (s_total > 0L) round(s_alerts / s_total * 100.0, 2L) else 0.0,
      duration_sec = s_dur,
      risky_events = s_risky,
      risky_rate_pct = if (s_total > 0L) round(s_risky / s_total * 100.0, 2L) else 0.0,
      top_behaviors = top_behaviors,
      behavior_counts = s_counts,
      behavior_percentages = s_pcts,
      drowsiness_events = summarize_behavior_episodes(s_eps, "Drowsy"),
      distraction_events = summarize_behavior_episodes(s_eps, "Distracted"),
      unsafe_behavior_events = stats::setNames(
        lapply(unsafe_targets, function(beh) summarize_behavior_episodes(s_eps, beh)),
        unsafe_targets
      )
    )
  })

  list(
    total_events = total_events,
    total_alerts = total_alerts,
    alert_rate_pct = alert_rate_pct,
    duration_sec = duration_sec,
    mean_confidence = conf_mean,
    ear_summary = ear_summary,
    behavior_counts = behavior_counts,
    behavior_percentages = behavior_percentages,
    behavior_summary = behavior_summary,
    drowsiness_summary = drowsiness_summary,
    distraction_summary = distraction_summary,
    unsafe_behaviors_summary = unsafe_behaviors_summary,
    confidence_by_behavior = confidence_by_behavior,
    time_patterns = time_patterns,
    sessions = unname(sessions)
  )
}

compute_classification_metrics <- function(y_true, y_pred) {
  y_true_s <- trimws(as.character(y_true))
  y_pred_s <- trimws(as.character(y_pred))
  labels <- sort(unique(c(y_true_s, y_pred_s)))

  cm <- table(
    True = factor(y_true_s, levels = labels),
    Predicted = factor(y_pred_s, levels = labels)
  )
  cm_mat <- unclass(cm)
  dimnames(cm_mat) <- NULL

  total <- sum(cm_mat)
  accuracy <- if (total > 0L) sum(diag(cm_mat)) / total else 0.0

  per_class <- list()
  precisions <- numeric(0)
  recalls <- numeric(0)
  f1s <- numeric(0)
  supports <- integer(0)

  for (idx in seq_along(labels)) {
    lbl <- labels[idx]
    tp <- as.integer(cm_mat[idx, idx])
    fp <- as.integer(sum(cm_mat[, idx]) - tp)
    fn <- as.integer(sum(cm_mat[idx, ]) - tp)
    support <- as.integer(sum(cm_mat[idx, ]))

    precision <- if ((tp + fp) > 0L) tp / (tp + fp) else 0.0
    recall <- if ((tp + fn) > 0L) tp / (tp + fn) else 0.0
    f1 <- if ((precision + recall) > 0.0) 2.0 * precision * recall / (precision + recall) else 0.0

    per_class[[lbl]] <- list(
      support = support,
      precision = round(precision, 4L),
      recall = round(recall, 4L),
      f1 = round(f1, 4L)
    )
    if (support > 0L) {
      precisions <- c(precisions, precision)
      recalls <- c(recalls, recall)
      f1s <- c(f1s, f1)
      supports <- c(supports, support)
    }
  }

  macro_p <- if (length(precisions) > 0L) mean(precisions) else 0.0
  macro_r <- if (length(recalls) > 0L) mean(recalls) else 0.0
  macro_f1 <- if (length(f1s) > 0L) mean(f1s) else 0.0

  total_support <- sum(supports)
  weighted_p <- if (total_support > 0L) stats::weighted.mean(precisions, supports) else 0.0
  weighted_r <- if (total_support > 0L) stats::weighted.mean(recalls, supports) else 0.0
  weighted_f1 <- if (total_support > 0L) stats::weighted.mean(f1s, supports) else 0.0

  matrix_rows <- lapply(seq_len(nrow(cm_mat)), function(r) as.integer(cm_mat[r, ]))

  list(
    accuracy = round(accuracy, 4L),
    macro_precision = round(macro_p, 4L),
    macro_recall = round(macro_r, 4L),
    macro_f1 = round(macro_f1, 4L),
    weighted_precision = round(weighted_p, 4L),
    weighted_recall = round(weighted_r, 4L),
    weighted_f1 = round(weighted_f1, 4L),
    per_class = per_class,
    labels = as.list(labels),
    matrix = matrix_rows
  )
}

dashboard_theme <- function() {
  ggplot2::theme_minimal(base_size = 11) +
    ggplot2::theme(
      plot.title = ggplot2::element_text(face = "bold", size = 12),
      panel.grid.minor = ggplot2::element_blank(),
      panel.grid.major.x = ggplot2::element_blank(),
      panel.grid.major.y = ggplot2::element_line(linetype = "dashed", color = "#D0D5DD"),
      plot.background = ggplot2::element_rect(fill = "white", color = NA),
      panel.background = ggplot2::element_rect(fill = "white", color = NA)
    )
}

plot_behavior_distribution <- function(df, out_path) {
  counts_tbl <- sort(table(df$Behavior), decreasing = TRUE)
  beh_order <- names(counts_tbl)
  total <- max(1L, nrow(df))

  alert_tbl <- table(df$Behavior[df$Alert_bool])
  alert_vals <- vapply(beh_order, function(b) {
    if (b %in% names(alert_tbl)) as.integer(alert_tbl[[b]]) else 0L
  }, integer(1L))
  total_vals <- as.integer(counts_tbl)

  plot_df <- rbind(
    data.frame(
      Behavior = factor(beh_order, levels = beh_order),
      Metric = "Total Events",
      Count = total_vals,
      Label = sprintf("%.1f%%", total_vals / total * 100.0),
      stringsAsFactors = FALSE
    ),
    data.frame(
      Behavior = factor(beh_order, levels = beh_order),
      Metric = "Alert Events",
      Count = alert_vals,
      Label = "",
      stringsAsFactors = FALSE
    )
  )
  plot_df$Metric <- factor(plot_df$Metric, levels = c("Total Events", "Alert Events"))

  y_max <- max(1, max(total_vals) * 1.15)
  p <- ggplot2::ggplot(plot_df, ggplot2::aes(x = Behavior, y = Count, fill = Metric)) +
    ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.8), width = 0.72) +
    ggplot2::geom_text(
      data = plot_df[plot_df$Metric == "Total Events", , drop = FALSE],
      ggplot2::aes(label = Label),
      position = ggplot2::position_dodge(width = 0.8),
      vjust = -0.35,
      size = 3.2
    ) +
    ggplot2::scale_fill_manual(values = c("Total Events" = "#1F77B4", "Alert Events" = "#FF7F0E")) +
    ggplot2::scale_y_continuous(limits = c(0, y_max), expand = c(0, 0)) +
    ggplot2::labs(
      title = "Behavior Frequency & Percentage Distribution",
      x = "Behavior",
      y = "Event Count",
      fill = NULL
    ) +
    dashboard_theme() +
    ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))

  ggplot2::ggsave(out_path, plot = p, width = 10, height = 5.5, dpi = 150, bg = "white")
}

empty_message_plot <- function(msg) {
  ggplot2::ggplot() +
    ggplot2::annotate("text", x = 0.5, y = 0.5, label = msg, size = 4.2) +
    ggplot2::xlim(0, 1) +
    ggplot2::ylim(0, 1) +
    ggplot2::theme_void() +
    ggplot2::theme(plot.background = ggplot2::element_rect(fill = "white", color = NA))
}

plot_time_patterns <- function(df, out_path, freq = "10s") {
  ts_df <- df[!is.na(df$Timestamp_dt), , drop = FALSE]
  ts_df <- ts_df[order(ts_df$Timestamp_dt), , drop = FALSE]

  if (nrow(ts_df) > 0L) {
    session_starts <- tapply(ts_df$Timestamp_dt, ts_df$Session_ID, min)
    starts_vec <- as.POSIXct(
      as.numeric(session_starts[ts_df$Session_ID]),
      origin = "1970-01-01",
      tz = "UTC"
    )
    ts_df$elapsed_sec <- as.numeric(difftime(ts_df$Timestamp_dt, starts_vec, units = "secs"))
    bucket_sec <- parse_freq_seconds(freq)
    ts_df$bucket_label <- as.integer(floor(ts_df$elapsed_sec / bucket_sec) * bucket_sec)

    risky <- ts_df[!(ts_df$Behavior %in% NON_RISKY_BEHAVIORS), , drop = FALSE]
    if (nrow(risky) > 0L) {
      agg <- as.data.frame(table(bucket_label = risky$bucket_label, Behavior = risky$Behavior), stringsAsFactors = FALSE)
      agg$Count <- as.integer(agg$Freq)
      agg <- agg[agg$Count > 0L, , drop = FALSE]
      agg$bucket_factor <- factor(agg$bucket_label, levels = sort(unique(as.integer(agg$bucket_label))))

      p1 <- ggplot2::ggplot(agg, ggplot2::aes(x = bucket_factor, y = Count, fill = Behavior)) +
        ggplot2::geom_col(width = 0.8) +
        ggplot2::labs(
          title = sprintf("Risky Behaviors by Elapsed Session Time (%ds buckets)", bucket_sec),
          x = "Elapsed Session Time (s)",
          y = "Risky Event Count",
          fill = "Behavior"
        ) +
        dashboard_theme()
    } else {
      p1 <- empty_message_plot("No risky behaviors detected")
    }

    ear_valid <- ts_df[!is.na(ts_df$EAR_num), , drop = FALSE]
    if (nrow(ear_valid) > 0L) {
      ear_valid$Session_ID <- factor(ear_valid$Session_ID, levels = unique(ear_valid$Session_ID))
      ear_layer <- if (any(table(ear_valid$Session_ID) > 1L)) {
        ggplot2::geom_line(linewidth = 0.55, alpha = 0.85)
      } else {
        ggplot2::geom_point(size = 2.0, alpha = 0.85)
      }
      p2 <- ggplot2::ggplot(ear_valid, ggplot2::aes(x = elapsed_sec, y = EAR_num, color = Session_ID, group = Session_ID)) +
        ear_layer +
        ggplot2::labs(
          title = "EAR Over Elapsed Session Time",
          x = "Elapsed Session Time (s)",
          y = "EAR",
          color = NULL
        ) +
        dashboard_theme() +
        ggplot2::theme(panel.grid.major.x = ggplot2::element_line(linetype = "dashed", color = "#D0D5DD"))
    } else {
      p2 <- empty_message_plot("No numeric EAR values available")
    }
  } else {
    p1 <- empty_message_plot("No valid timestamps available")
    p2 <- empty_message_plot("")
  }

  grDevices::png(filename = out_path, width = 10.5, height = 7, units = "in", res = 150, bg = "white")
  on.exit(grDevices::dev.off(), add = TRUE)
  grid::grid.newpage()
  grid::pushViewport(grid::viewport(layout = grid::grid.layout(2L, 1L)))
  print(p1, vp = grid::viewport(layout.pos.row = 1L, layout.pos.col = 1L))
  print(p2, vp = grid::viewport(layout.pos.row = 2L, layout.pos.col = 1L))
}

plot_confidence_distribution <- function(df, out_path) {
  sub <- df[!is.na(df$Confidence_num), , drop = FALSE]
  if (nrow(sub) == 0L) {
    p <- empty_message_plot("No numeric confidence scores available")
  } else {
    beh_order <- names(sort(table(sub$Behavior), decreasing = TRUE))
    sub$Behavior <- factor(sub$Behavior, levels = beh_order)

    p <- ggplot2::ggplot(sub, ggplot2::aes(x = Behavior, y = Confidence_num)) +
      ggplot2::geom_boxplot(fill = "#E8EEF5", color = "#1F2937", outlier.size = 1.4) +
      ggplot2::stat_summary(
        fun = mean,
        geom = "point",
        shape = 17,
        size = 2.6,
        color = "#15803D"
      ) +
      ggplot2::coord_cartesian(ylim = c(-0.05, 1.08)) +
      ggplot2::labs(
        title = "Confidence Score Distribution by Behavior Category",
        x = "Behavior",
        y = "Confidence Score"
      ) +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))
  }

  ggplot2::ggsave(out_path, plot = p, width = 10, height = 5.5, dpi = 150, bg = "white")
}

plot_session_comparison <- function(df, out_path, gap_threshold_sec = 5.0) {
  session_ids <- unique(df$Session_ID)
  episodes_df <- extract_behavior_episodes(df, gap_threshold_sec = gap_threshold_sec)

  if (length(session_ids) == 0L) {
    p1 <- empty_message_plot("No sessions available")
    p2 <- empty_message_plot("")
  } else {
    session_labels <- vapply(session_ids, function(sid) {
      n <- nchar(sid)
      if (n > 14L) substr(sid, n - 11L, n) else sid
    }, character(1L))
    label_map <- stats::setNames(session_labels, session_ids)

    present_risky <- KEY_RISKY_BEHAVIORS[KEY_RISKY_BEHAVIORS %in% unique(df$Behavior)]
    if (length(present_risky) == 0L) {
      present_risky <- c("Drowsy", "Distracted", "Using Phone")
    }

    risky_rows <- list()
    for (sid in session_ids) {
      sdf <- df[df$Session_ID == sid, , drop = FALSE]
      for (beh in present_risky) {
        risky_rows[[length(risky_rows) + 1L]] <- data.frame(
          Session = factor(label_map[[sid]], levels = session_labels),
          Behavior = factor(beh, levels = present_risky),
          Count = as.integer(sum(sdf$Behavior == beh)),
          stringsAsFactors = FALSE
        )
      }
    }
    risky_df <- do.call(rbind, risky_rows)

    p1 <- ggplot2::ggplot(risky_df, ggplot2::aes(x = Session, y = Count, fill = Behavior)) +
      ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.8), width = 0.72) +
      ggplot2::labs(
        title = "Risky Behavior Frequency Across Sessions",
        x = NULL,
        y = "Logged Event Count",
        fill = NULL
      ) +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))

    ep_rows <- list()
    for (sid in session_ids) {
      s_eps <- episodes_df[episodes_df$Session_ID == sid, , drop = FALSE]
      ep_rows[[length(ep_rows) + 1L]] <- data.frame(
        Session = factor(label_map[[sid]], levels = session_labels),
        Type = "Drowsiness Episodes",
        Count = as.integer(sum(s_eps$Behavior == "Drowsy")),
        stringsAsFactors = FALSE
      )
      ep_rows[[length(ep_rows) + 1L]] <- data.frame(
        Session = factor(label_map[[sid]], levels = session_labels),
        Type = "Distraction Episodes",
        Count = as.integer(sum(s_eps$Behavior == "Distracted")),
        stringsAsFactors = FALSE
      )
    }
    ep_df <- do.call(rbind, ep_rows)
    ep_df$Type <- factor(ep_df$Type, levels = c("Drowsiness Episodes", "Distraction Episodes"))

    p2 <- ggplot2::ggplot(ep_df, ggplot2::aes(x = Session, y = Count, fill = Type)) +
      ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.72), width = 0.65) +
      ggplot2::scale_fill_manual(values = c("Drowsiness Episodes" = "#1F77B4", "Distraction Episodes" = "#FF7F0E")) +
      ggplot2::labs(
        title = "Drowsiness & Distraction Episodes per Session",
        x = NULL,
        y = "Episode Count",
        fill = NULL
      ) +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))
  }

  grDevices::png(filename = out_path, width = 12, height = 5, units = "in", res = 150, bg = "white")
  on.exit(grDevices::dev.off(), add = TRUE)
  grid::grid.newpage()
  grid::pushViewport(grid::viewport(layout = grid::grid.layout(1L, 2L)))
  print(p1, vp = grid::viewport(layout.pos.row = 1L, layout.pos.col = 1L))
  print(p2, vp = grid::viewport(layout.pos.row = 1L, layout.pos.col = 2L))
}

plot_confusion_matrix <- function(df, out_path, truth_col = NULL) {
  if (is.null(truth_col) || !nzchar(truth_col) || !(truth_col %in% names(df))) {
    return(NULL)
  }

  valid_mask <- !is.na(df[[truth_col]]) & nzchar(trimws(as.character(df[[truth_col]]))) &
    !is.na(df$Behavior) & nzchar(trimws(as.character(df$Behavior)))
  sub <- df[valid_mask, , drop = FALSE]
  if (nrow(sub) == 0L) {
    return(NULL)
  }

  metrics <- compute_classification_metrics(sub[[truth_col]], sub$Behavior)
  labels <- unlist(metrics$labels)
  mat <- do.call(rbind, metrics$matrix)

  grid_df <- expand.grid(
    TrueIdx = seq_along(labels),
    PredIdx = seq_along(labels)
  )
  grid_df$True <- factor(labels[grid_df$TrueIdx], levels = rev(labels))
  grid_df$Predicted <- factor(labels[grid_df$PredIdx], levels = labels)
  grid_df$Count <- mapply(function(r, c) mat[r, c], grid_df$TrueIdx, grid_df$PredIdx)

  thresh <- if (length(grid_df$Count) > 0L) max(grid_df$Count) / 2.0 else 0
  grid_df$TextColor <- ifelse(grid_df$Count > thresh, "white", "black")

  title_txt <- sprintf(
    "Confusion Matrix (Acc: %.2f%% | Macro P: %.2f%% | R: %.2f%%)",
    metrics$accuracy * 100.0,
    metrics$macro_precision * 100.0,
    metrics$macro_recall * 100.0
  )

  p <- ggplot2::ggplot(grid_df, ggplot2::aes(x = Predicted, y = True, fill = Count)) +
    ggplot2::geom_tile(color = "white", linewidth = 0.5) +
    ggplot2::geom_text(ggplot2::aes(label = Count, color = TextColor), size = 3.8, show.legend = FALSE) +
    ggplot2::scale_color_identity() +
    ggplot2::scale_fill_gradient(low = "#F7FBFF", high = "#08519C") +
    ggplot2::labs(
      title = title_txt,
      x = "Predicted Behavior",
      y = "True Behavior",
      fill = "Count"
    ) +
    dashboard_theme() +
    ggplot2::theme(
      panel.grid.major.y = ggplot2::element_blank(),
      axis.text.x = ggplot2::element_text(angle = 25, hjust = 1)
    )

  ggplot2::ggsave(out_path, plot = p, width = 7.5, height = 6.5, dpi = 150, bg = "white")
  metrics
}

fmt_or_none <- function(val) {
  if (is.null(val) || (length(val) == 1L && is.na(val))) "None" else as.character(val)
}

build_markdown_report <- function(report, cm_info = NULL) {
  ear_s <- report$ear_summary
  ear_str <- sprintf(
    "{'mean': %s, 'std': %s, 'min': %s, 'max': %s}",
    fmt_or_none(ear_s$mean),
    fmt_or_none(ear_s$std),
    fmt_or_none(ear_s$min),
    fmt_or_none(ear_s$max)
  )

  lines <- c(
    "# Face-Evaluation-Model Session Report",
    sprintf("- **Sessions Analyzed:** %d", length(report$sessions)),
    sprintf("- **Total Events:** %d", report$total_events),
    sprintf("- **Total Alerts:** %d (%s%%)", report$total_alerts, report$alert_rate_pct),
    sprintf("- **Duration (sec):** %s", report$duration_sec),
    sprintf("- **Mean Confidence:** %s", fmt_or_none(report$mean_confidence)),
    sprintf("- **EAR Summary:** %s", ear_str),
    "",
    "## Behavior Frequency & Percentage",
    "| Behavior | Count | Percentage | Episodes | Total Duration (s) | Alerts |",
    "|---|---:|---:|---:|---:|---:|"
  )

  for (beh in names(report$behavior_summary)) {
    info <- report$behavior_summary[[beh]]
    lines <- c(lines, sprintf(
      "| %s | %d | %s%% | %d | %s | %d |",
      beh, info$count, info$percentage, info$episode_count, info$total_duration_sec, info$alert_count
    ))
  }

  dr <- report$drowsiness_summary
  ds <- report$distraction_summary
  lines <- c(
    lines,
    "",
    "## Drowsiness & Distraction Episode Summary",
    sprintf(
      "- **Drowsy:** %d episodes, total %ss (mean %ss, max %ss)",
      dr$events, dr$total_duration_sec, dr$mean_duration_sec, dr$max_duration_sec
    ),
    sprintf(
      "- **Distracted:** %d episodes, total %ss (mean %ss, max %ss)",
      ds$events, ds$total_duration_sec, ds$mean_duration_sec, ds$max_duration_sec
    ),
    "",
    "## Confidence Score Distribution by Behavior",
    "| Behavior | Count | Mean | Std | Min | Median | Max |",
    "|---|---:|---:|---:|---:|---:|---:|"
  )

  for (beh in names(report$confidence_by_behavior)) {
    cinfo <- report$confidence_by_behavior[[beh]]
    lines <- c(lines, sprintf(
      "| %s | %d | %s | %s | %s | %s | %s |",
      beh, cinfo$count, fmt_or_none(cinfo$mean), fmt_or_none(cinfo$std),
      fmt_or_none(cinfo$min), fmt_or_none(cinfo$median), fmt_or_none(cinfo$max)
    ))
  }

  lines <- c(
    lines,
    "",
    "## Session Comparison",
    "| Session_ID | Events | Alerts | Alert Rate | Duration (s) | Drowsy Episodes | Distracted Episodes | Risky Rate |",
    "|---|---:|---:|---:|---:|---:|---:|---:|"
  )

  for (s in report$sessions) {
    lines <- c(lines, sprintf(
      "| %s | %d | %d | %s%% | %s | %d | %d | %s%% |",
      s$session_id, s$events, s$alerts, s$alert_rate_pct,
      s$duration_sec, s$drowsiness_events$events, s$distraction_events$events, s$risky_rate_pct
    ))
  }

  if (!is.null(cm_info)) {
    lines <- c(
      lines,
      "",
      "## Classification Evaluation Metrics",
      sprintf("- **Accuracy:** %.2f%%", cm_info$accuracy * 100.0),
      sprintf(
        "- **Macro Precision / Recall / F1:** %.2f%% / %.2f%% / %.2f%%",
        cm_info$macro_precision * 100.0, cm_info$macro_recall * 100.0, cm_info$macro_f1 * 100.0
      ),
      sprintf(
        "- **Weighted Precision / Recall / F1:** %.2f%% / %.2f%% / %.2f%%",
        cm_info$weighted_precision * 100.0, cm_info$weighted_recall * 100.0, cm_info$weighted_f1 * 100.0
      ),
      "",
      "| Class | Support | Precision | Recall | F1 |",
      "|---|---:|---:|---:|---:|"
    )
    for (cls in names(cm_info$per_class)) {
      m <- cm_info$per_class[[cls]]
      lines <- c(lines, sprintf(
        "| %s | %d | %.2f%% | %.2f%% | %.2f%% |",
        cls, m$support, m$precision * 100.0, m$recall * 100.0, m$f1 * 100.0
      ))
    }
  }

  paste(lines, collapse = "\n")
}

run_dashboard <- function(
  csv_path,
  out_dir = "reports",
  truth_col = NULL,
  bucket_freq = "10s",
  gap_threshold_sec = 5.0
) {
  if (!dir.exists(out_dir)) {
    dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
  }

  paths <- as.character(csv_path)
  df <- if (length(paths) > 1L) load_multiple_events(paths) else load_events(paths[1L])

  report <- build_session_report(df, gap_threshold_sec = gap_threshold_sec)
  plot_behavior_distribution(df, file.path(out_dir, "behavior_distribution.png"))
  plot_time_patterns(df, file.path(out_dir, "time_patterns.png"), freq = bucket_freq)
  plot_confidence_distribution(df, file.path(out_dir, "confidence_distribution.png"))
  plot_session_comparison(df, file.path(out_dir, "session_comparison.png"), gap_threshold_sec = gap_threshold_sec)

  cm_info <- plot_confusion_matrix(df, file.path(out_dir, "confusion_matrix.png"), truth_col = truth_col)
  if (!is.null(cm_info)) {
    report$confusion_matrix <- cm_info
  }

  json_txt <- jsonlite::toJSON(report, auto_unbox = TRUE, pretty = TRUE, null = "null")
  writeLines(json_txt, file.path(out_dir, "session_report.json"), useBytes = FALSE)
  writeLines(build_markdown_report(report, cm_info), file.path(out_dir, "session_report.md"), useBytes = FALSE)

  report
}

resolve_csv_path <- function(
  csv_path = NULL,
  session_id = NULL,
  use_latest = FALSE,
  log_dir = "logs"
) {
  if (!is.null(csv_path) && nzchar(trimws(as.character(csv_path)))) {
    return(as.character(csv_path)[1L])
  }

  if (!is.null(session_id) && nzchar(trimws(as.character(session_id)))) {
    exact <- file.path(log_dir, sprintf("events_%s.csv", session_id))
    if (file.exists(exact)) {
      return(exact)
    }
    all_files <- sort(list.files(log_dir, pattern = "^events_.*\\.csv$", full.names = TRUE))
    matches <- all_files[grepl(session_id, basename(all_files), fixed = TRUE)]
    if (length(matches) == 1L) {
      return(matches[1L])
    }
    if (length(matches) > 1L) {
      stop(sprintf(
        "Multiple log files matched '%s': %s",
        session_id,
        paste(basename(matches), collapse = ", ")
      ))
    }
    stop(sprintf("No CSV log found for session '%s' in %s", session_id, log_dir))
  }

  if (isTRUE(use_latest)) {
    files <- list.files(log_dir, pattern = "^events_.*\\.csv$", full.names = TRUE)
    if (length(files) == 0L) {
      stop(sprintf("No session CSV files found in %s", log_dir))
    }
    mtimes <- file.info(files)$mtime
    return(files[order(mtimes, decreasing = TRUE)][1L])
  }

  stop("Provide --csv <path>, --session <id>, --latest, or --all.")
}

resolve_csv_paths <- function(
  csv_paths = NULL,
  session_id = NULL,
  use_latest = FALSE,
  use_all = FALSE,
  log_dir = "logs"
) {
  if (!is.null(csv_paths) && length(csv_paths) > 0L) {
    return(as.character(csv_paths))
  }
  if (isTRUE(use_all)) {
    files <- sort(list.files(log_dir, pattern = "^events_.*\\.csv$", full.names = TRUE))
    if (length(files) == 0L) {
      stop(sprintf("No session CSV files found in %s", log_dir))
    }
    return(files)
  }
  c(resolve_csv_path(NULL, session_id = session_id, use_latest = use_latest, log_dir = log_dir))
}

parse_dashboard_cli_args <- function(args) {
  opts <- list(
    csv = character(0),
    session = NULL,
    latest = FALSE,
    all = FALSE,
    log_dir = "logs",
    out = "reports",
    truth_col = NULL,
    bucket = "10s",
    gap_sec = 5.0
  )

  i <- 1L
  while (i <= length(args)) {
    flag <- args[i]
    if (flag == "--csv") {
      i <- i + 1L
      while (i <= length(args) && !startsWith(args[i], "--")) {
        opts$csv <- c(opts$csv, args[i])
        i <- i + 1L
      }
      if (length(opts$csv) == 0L) {
        stop("--csv requires at least one path")
      }
    } else if (flag == "--session" && i < length(args)) {
      opts$session <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--latest") {
      opts$latest <- TRUE
      i <- i + 1L
    } else if (flag == "--all") {
      opts$all <- TRUE
      i <- i + 1L
    } else if (flag == "--log-dir" && i < length(args)) {
      opts$log_dir <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--out" && i < length(args)) {
      opts$out <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--truth-col" && i < length(args)) {
      opts$truth_col <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--bucket" && i < length(args)) {
      opts$bucket <- args[i + 1L]
      i <- i + 2L
    } else if (flag == "--gap-sec" && i < length(args)) {
      opts$gap_sec <- as.numeric(args[i + 1L])
      i <- i + 2L
    } else if (flag %in% c("-h", "--help")) {
      cat(paste(
        "Usage: Rscript src/milestone_2_5_dashboard.R [OPTIONS]",
        "  --csv PATH [PATH ...]  One or more logged event CSV paths",
        "  --session ID           Session ID (full or unique suffix)",
        "  --latest               Use the most recent CSV file in logs/",
        "  --all                  Combine and compare all session CSVs in logs/",
        "  --log-dir DIR          Directory holding session CSV logs (default: logs)",
        "  --out DIR              Output report directory (default: reports)",
        "  --truth-col COL        Optional ground-truth column name",
        "  --bucket FREQ          Time bucket size (e.g., 10s, 1min; default: 10s)",
        "  --gap-sec SEC          Max gap (s) to merge same-behavior episodes (default: 5.0)",
        sep = "\n"
      ), "\n")
      quit(save = "no", status = 0L)
    } else {
      stop(sprintf("Unknown or incomplete argument: %s", flag))
    }
  }
  opts
}

main_dashboard <- function() {
  opts <- parse_dashboard_cli_args(commandArgs(trailingOnly = TRUE))
  targets <- resolve_csv_paths(
    csv_paths = if (length(opts$csv) > 0L) opts$csv else NULL,
    session_id = opts$session,
    use_latest = opts$latest,
    use_all = opts$all,
    log_dir = opts$log_dir
  )
  report <- run_dashboard(
    csv_path = targets,
    out_dir = opts$out,
    truth_col = opts$truth_col,
    bucket_freq = opts$bucket,
    gap_threshold_sec = opts$gap_sec
  )
  cat(jsonlite::toJSON(report, auto_unbox = TRUE, pretty = TRUE, null = "null"), "\n")
}

if (sys.nframe() == 0L) {
  main_dashboard()
}
