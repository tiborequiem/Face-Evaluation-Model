#!/usr/bin/env Rscript
# Milestone 2.5B: ggplot2 Report Diagrams & CLI Orchestrator (R)

suppressPackageStartupMessages(invisible(lapply(
  c("ggplot2", "grid", "jsonlite"),
  library, character.only = TRUE
)))

get_script_dir <- function() {
  args <- commandArgs(trailingOnly = FALSE)
  file_arg <- grep("^--file=", args, value = TRUE)
  if (length(file_arg)) return(dirname(normalizePath(gsub("~\\+~", " ", sub("^--file=", "", file_arg[1L])))))
  for (i in rev(seq_len(sys.nframe()))) {
    ofile <- sys.frame(i)$ofile
    if (!is.null(ofile)) return(dirname(normalizePath(ofile)))
  }
  if (file.exists("src/milestone_2_5_analytics.R")) return(normalizePath("src"))
  "."
}

source(file.path(get_script_dir(), "milestone_2_5_analytics.R"), local = FALSE)

KEY_RISKY_BEHAVIORS <- c("Drowsy", "Distracted", "Using Phone", "Eating", "Drinking", "No Driver")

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

empty_message_plot <- function(msg) {
  ggplot2::ggplot() +
    ggplot2::annotate("text", x = 0.5, y = 0.5, label = msg, size = 4.2) +
    ggplot2::xlim(0, 1) +
    ggplot2::ylim(0, 1) +
    ggplot2::theme_void() +
    ggplot2::theme(plot.background = ggplot2::element_rect(fill = "white", color = NA))
}

save_grid_png <- function(plots, out_path, width, height, nrow = 1L, ncol = 1L) {
  grDevices::png(filename = out_path, width = width, height = height, units = "in", res = 150, bg = "white")
  on.exit(grDevices::dev.off(), add = TRUE)
  grid::grid.newpage()
  grid::pushViewport(grid::viewport(layout = grid::grid.layout(nrow, ncol)))
  for (idx in seq_along(plots)) {
    r <- ((idx - 1L) %/% ncol) + 1L
    c <- ((idx - 1L) %% ncol) + 1L
    print(plots[[idx]], vp = grid::viewport(layout.pos.row = r, layout.pos.col = c))
  }
}

plot_behavior_distribution <- function(df, out_path) {
  counts_tbl <- sort(table(df$Behavior), decreasing = TRUE)
  beh_order <- names(counts_tbl)
  total <- max(1L, nrow(df))
  total_vals <- as.integer(counts_tbl)
  alert_vals <- vapply(beh_order, function(b) as.integer(sum(df$Behavior == b & df$Alert_bool)), integer(1L))
  plot_df <- rbind(
    data.frame(Behavior = factor(beh_order, beh_order), Metric = "Total Events", Count = total_vals,
               Label = sprintf("%.1f%%", total_vals / total * 100), stringsAsFactors = FALSE),
    data.frame(Behavior = factor(beh_order, beh_order), Metric = "Alert Events", Count = alert_vals,
               Label = "", stringsAsFactors = FALSE)
  )
  plot_df$Metric <- factor(plot_df$Metric, levels = c("Total Events", "Alert Events"))

  p <- ggplot2::ggplot(plot_df, ggplot2::aes(Behavior, Count, fill = Metric)) +
    ggplot2::geom_col(position = ggplot2::position_dodge(0.8), width = 0.72) +
    ggplot2::geom_text(data = plot_df[plot_df$Metric == "Total Events", , drop = FALSE],
                       ggplot2::aes(label = Label), position = ggplot2::position_dodge(0.8), vjust = -0.35, size = 3.2) +
    ggplot2::scale_fill_manual(values = c("Total Events" = "#1F77B4", "Alert Events" = "#FF7F0E")) +
    ggplot2::scale_y_continuous(limits = c(0, max(1, max(total_vals) * 1.15)), expand = c(0, 0)) +
    ggplot2::labs(title = "Behavior Frequency & Percentage Distribution", x = "Behavior", y = "Event Count", fill = NULL) +
    dashboard_theme() +
    ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))
  ggplot2::ggsave(out_path, plot = p, width = 10, height = 5.5, dpi = 150, bg = "white")
}

plot_time_patterns <- function(df, out_path, freq = "10s") {
  ts_df <- df[!is.na(df$Timestamp_dt), , drop = FALSE]
  ts_df <- ts_df[order(ts_df$Timestamp_dt), , drop = FALSE]
  if (!nrow(ts_df)) {
    save_grid_png(list(empty_message_plot("No valid timestamps available"), empty_message_plot("")), out_path, 10.5, 7, 2L, 1L)
    return(invisible(NULL))
  }
  starts <- tapply(ts_df$Timestamp_dt, ts_df$Session_ID, min)
  starts_vec <- as.POSIXct(as.numeric(starts[ts_df$Session_ID]), origin = "1970-01-01", tz = "UTC")
  ts_df$elapsed_sec <- as.numeric(difftime(ts_df$Timestamp_dt, starts_vec, units = "secs"))
  bucket_sec <- parse_freq_seconds(freq)
  ts_df$bucket <- factor(as.integer(floor(ts_df$elapsed_sec / bucket_sec) * bucket_sec))
  risky <- ts_df[!(ts_df$Behavior %in% NON_RISKY_BEHAVIORS), , drop = FALSE]
  p1 <- if (nrow(risky)) {
    ggplot2::ggplot(risky, ggplot2::aes(bucket, fill = Behavior)) +
      ggplot2::geom_bar(width = 0.8) +
      ggplot2::labs(title = sprintf("Risky Behaviors by Elapsed Time (%ds buckets)", bucket_sec),
                    x = "Elapsed Session Time (s)", y = "Risky Event Count", fill = "Behavior") +
      dashboard_theme()
  } else empty_message_plot("No risky behaviors detected")

  ear_df <- ts_df[!is.na(ts_df$EAR_num), , drop = FALSE]
  p2 <- if (nrow(ear_df)) {
    ear_df$Session_ID <- factor(ear_df$Session_ID, levels = unique(ear_df$Session_ID))
    layer <- if (any(table(ear_df$Session_ID) > 1L)) ggplot2::geom_line(linewidth = 0.55, alpha = 0.85) else ggplot2::geom_point(size = 2, alpha = 0.85)
    ggplot2::ggplot(ear_df, ggplot2::aes(elapsed_sec, EAR_num, color = Session_ID, group = Session_ID)) +
      layer +
      ggplot2::labs(title = "EAR Over Elapsed Session Time", x = "Elapsed Session Time (s)", y = "EAR", color = NULL) +
      dashboard_theme() +
      ggplot2::theme(panel.grid.major.x = ggplot2::element_line(linetype = "dashed", color = "#D0D5DD"))
  } else empty_message_plot("No numeric EAR values available")

  save_grid_png(list(p1, p2), out_path, 10.5, 7, nrow = 2L, ncol = 1L)
}

plot_confidence_distribution <- function(df, out_path) {
  sub <- df[!is.na(df$Confidence_num), , drop = FALSE]
  p <- if (!nrow(sub)) {
    empty_message_plot("No numeric confidence scores available")
  } else {
    sub$Behavior <- factor(sub$Behavior, levels = names(sort(table(sub$Behavior), decreasing = TRUE)))
    ggplot2::ggplot(sub, ggplot2::aes(Behavior, Confidence_num)) +
      ggplot2::geom_boxplot(fill = "#E8EEF5", color = "#1F2937", outlier.size = 1.4) +
      ggplot2::stat_summary(fun = mean, geom = "point", shape = 17, size = 2.6, color = "#15803D") +
      ggplot2::coord_cartesian(ylim = c(-0.05, 1.08)) +
      ggplot2::labs(title = "Confidence Score Distribution by Behavior Category", x = "Behavior", y = "Confidence Score") +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 20, hjust = 1))
  }
  ggplot2::ggsave(out_path, plot = p, width = 10, height = 5.5, dpi = 150, bg = "white")
}

plot_session_comparison <- function(df, out_path, gap_threshold_sec = 5.0) {
  session_ids <- unique(df$Session_ID)
  if (!length(session_ids)) {
    save_grid_png(list(empty_message_plot("No sessions available"), empty_message_plot("")), out_path, 12, 5, 1L, 2L)
    return(invisible(NULL))
  }
  eps <- extract_behavior_episodes(df, gap_threshold_sec)
  labels <- vapply(session_ids, function(s) if (nchar(s) > 14L) substr(s, nchar(s) - 11L, nchar(s)) else s, character(1L))
  df$Session <- factor(labels[match(df$Session_ID, session_ids)], levels = labels)
  eps$Session <- factor(labels[match(eps$Session_ID, session_ids)], levels = labels)

  risky_sub <- df[df$Behavior %in% KEY_RISKY_BEHAVIORS, , drop = FALSE]
  p1 <- if (nrow(risky_sub)) {
    ggplot2::ggplot(risky_sub, ggplot2::aes(Session, fill = Behavior)) +
      ggplot2::geom_bar(position = ggplot2::position_dodge(0.8), width = 0.72) +
      ggplot2::labs(title = "Risky Behavior Frequency Across Sessions", x = NULL, y = "Logged Event Count", fill = NULL) +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))
  } else empty_message_plot("No risky events across sessions")

  ep_sub <- eps[eps$Behavior %in% c("Drowsy", "Distracted"), , drop = FALSE]
  p2 <- if (nrow(ep_sub)) {
    ggplot2::ggplot(ep_sub, ggplot2::aes(Session, fill = Behavior)) +
      ggplot2::geom_bar(position = ggplot2::position_dodge(0.72), width = 0.65) +
      ggplot2::scale_fill_manual(values = c("Drowsy" = "#1F77B4", "Distracted" = "#FF7F0E")) +
      ggplot2::labs(title = "Drowsiness & Distraction Episodes per Session", x = NULL, y = "Episode Count", fill = NULL) +
      dashboard_theme() +
      ggplot2::theme(axis.text.x = ggplot2::element_text(angle = 15, hjust = 1))
  } else empty_message_plot("No Drowsy or Distracted episodes")

  save_grid_png(list(p1, p2), out_path, 12, 5, nrow = 1L, ncol = 2L)
}

plot_confusion_matrix <- function(df, out_path, truth_col = NULL) {
  if (is.null(truth_col) || !nzchar(truth_col) || !(truth_col %in% names(df))) return(NULL)
  sub <- df[!is.na(df[[truth_col]]) & nzchar(trimws(df[[truth_col]])) & nzchar(df$Behavior), , drop = FALSE]
  if (!nrow(sub)) return(NULL)

  m <- compute_classification_metrics(sub[[truth_col]], sub$Behavior)
  lbls <- unlist(m$labels)
  mat <- do.call(rbind, m$matrix)
  gdf <- transform(
    expand.grid(r = seq_along(lbls), c = seq_along(lbls)),
    True = factor(lbls[r], rev(lbls)),
    Predicted = factor(lbls[c], lbls),
    Count = mapply(function(i, j) mat[i, j], r, c)
  )
  gdf$TextColor <- ifelse(gdf$Count > (max(gdf$Count) / 2), "white", "black")
  title_txt <- sprintf("Confusion Matrix (Acc: %.2f%% | Macro P: %.2f%% | R: %.2f%%)",
                       m$accuracy * 100, m$macro_precision * 100, m$macro_recall * 100)
  p <- ggplot2::ggplot(gdf, ggplot2::aes(Predicted, True, fill = Count)) +
    ggplot2::geom_tile(color = "white", linewidth = 0.5) +
    ggplot2::geom_text(ggplot2::aes(label = Count, color = TextColor), size = 3.8, show.legend = FALSE) +
    ggplot2::scale_color_identity() +
    ggplot2::scale_fill_gradient(low = "#F7FBFF", high = "#08519C") +
    ggplot2::labs(title = title_txt, x = "Predicted Behavior", y = "True Behavior", fill = "Count") +
    dashboard_theme() +
    ggplot2::theme(panel.grid.major.y = ggplot2::element_blank(), axis.text.x = ggplot2::element_text(angle = 25, hjust = 1))
  ggplot2::ggsave(out_path, plot = p, width = 7.5, height = 6.5, dpi = 150, bg = "white")
  m
}

run_dashboard <- function(csv_path, out_dir = "reports", truth_col = NULL, bucket_freq = "10s", gap_threshold_sec = 5.0) {
  dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
  df <- load_events(csv_path)
  rep <- build_session_report(df, gap_threshold_sec)
  plot_behavior_distribution(df, file.path(out_dir, "behavior_distribution.png"))
  plot_time_patterns(df, file.path(out_dir, "time_patterns.png"), freq = bucket_freq)
  plot_confidence_distribution(df, file.path(out_dir, "confidence_distribution.png"))
  plot_session_comparison(df, file.path(out_dir, "session_comparison.png"), gap_threshold_sec)
  cm <- plot_confusion_matrix(df, file.path(out_dir, "confusion_matrix.png"), truth_col)
  if (!is.null(cm)) rep$confusion_matrix <- cm
  writeLines(jsonlite::toJSON(rep, auto_unbox = TRUE, pretty = TRUE, null = "null"), file.path(out_dir, "session_report.json"))
  writeLines(build_markdown_report(rep, cm), file.path(out_dir, "session_report.md"))
  rep
}

resolve_csv_path <- function(csv_path = NULL, session_id = NULL, use_latest = FALSE, log_dir = "logs") {
  if (!is.null(csv_path) && nzchar(trimws(csv_path))) return(as.character(csv_path)[1L])
  files <- sort(list.files(log_dir, pattern = "^events_.*\\.csv$", full.names = TRUE))
  if (!is.null(session_id) && nzchar(trimws(session_id))) {
    exact <- file.path(log_dir, sprintf("events_%s.csv", session_id))
    if (file.exists(exact)) return(exact)
    hits <- files[grepl(session_id, basename(files), fixed = TRUE)]
    if (length(hits) == 1L) return(hits[1L])
    stop(if (length(hits) > 1L) sprintf("Multiple logs matched '%s'", session_id) else sprintf("No CSV log found for '%s'", session_id))
  }
  if (isTRUE(use_latest)) {
    if (!length(files)) stop(sprintf("No session CSV files found in %s", log_dir))
    return(files[order(file.info(files)$mtime, decreasing = TRUE)][1L])
  }
  stop("Provide --csv <path>, --session <id>, --latest, or --all.")
}

resolve_csv_paths <- function(csv_paths = NULL, session_id = NULL, use_latest = FALSE, use_all = FALSE, log_dir = "logs") {
  if (!is.null(csv_paths) && length(csv_paths)) return(as.character(csv_paths))
  if (isTRUE(use_all)) {
    files <- sort(list.files(log_dir, pattern = "^events_.*\\.csv$", full.names = TRUE))
    if (!length(files)) stop(sprintf("No session CSV files found in %s", log_dir))
    return(files)
  }
  c(resolve_csv_path(NULL, session_id, use_latest, log_dir))
}

main_dashboard <- function() {
  args <- commandArgs(trailingOnly = TRUE)
  opts <- list(csv = character(), session = NULL, latest = FALSE, all = FALSE,
               log_dir = "logs", out = "reports", truth_col = NULL, bucket = "10s", gap_sec = 5.0)
  i <- 1L
  while (i <= length(args)) {
    f <- args[i]
    if (f %in% c("-h", "--help")) {
      cat("Usage: Rscript src/milestone_2_5_dashboard.R [--csv PATH...] [--session ID] [--latest] [--all] [--log-dir DIR] [--out DIR] [--truth-col COL] [--bucket FREQ] [--gap-sec SEC]\n")
      quit("no", 0L)
    }
    if (f == "--csv") {
      i <- i + 1L
      while (i <= length(args) && !startsWith(args[i], "--")) { opts$csv <- c(opts$csv, args[i]); i <- i + 1L }
    } else if (f %in% c("--latest", "--all")) {
      opts[[sub("^--", "", f)]] <- TRUE
      i <- i + 1L
    } else if (i < length(args) && f %in% c("--session", "--log-dir", "--out", "--truth-col", "--bucket", "--gap-sec")) {
      k <- gsub("-", "_", sub("^--", "", f))
      opts[[k]] <- if (k == "gap_sec") as.numeric(args[i + 1L]) else args[i + 1L]
      i <- i + 2L
    } else stop(sprintf("Unknown or incomplete argument: %s", f))
  }
  targets <- resolve_csv_paths(if (length(opts$csv)) opts$csv else NULL, opts$session, opts$latest, opts$all, opts$log_dir)
  rep <- run_dashboard(targets, opts$out, opts$truth_col, opts$bucket, opts$gap_sec)
  cat(jsonlite::toJSON(rep, auto_unbox = TRUE, pretty = TRUE, null = "null"), "\n")
}

if (sys.nframe() == 0L) main_dashboard()
