# Standalone reproducible mock data generator for DMS Shiny Dashboard
# Run from dms-shiny-dashboard/ root: Rscript scripts/generate_mock_data.R

set.seed(42)

dir.create("data", showWarnings = FALSE, recursive = TRUE)

BEHAVIORS <- c("Normal", "Drowsy", "Distracted", "Using Phone", "Eating", "Drinking")

sample_behavior_attrs <- function(behavior) {
  n <- length(behavior)
  ear <- numeric(n)
  pose <- character(n)
  conf <- numeric(n)
  alert <- character(n)

  for (i in seq_len(n)) {
    b <- behavior[i]
    if (b == "Normal") {
      ear[i]   <- round(min(0.45, max(0.22, rnorm(1, mean = 0.30, sd = 0.025))), 3)
      pose[i]  <- sample(c("Forward", "Left", "Right"), 1, prob = c(0.90, 0.05, 0.05))
      conf[i]  <- round(runif(1, 0.88, 0.99), 3)
      alert[i] <- "OFF"
    } else if (b == "Drowsy") {
      ear[i]   <- round(min(0.22, max(0.08, rnorm(1, mean = 0.16, sd = 0.020))), 3)
      pose[i]  <- sample(c("Forward", "Down"), 1, prob = c(0.68, 0.32))
      conf[i]  <- round(runif(1, 0.78, 0.97), 3)
      alert[i] <- "ON"
    } else if (b == "Distracted") {
      ear[i]   <- round(min(0.42, max(0.21, rnorm(1, mean = 0.29, sd = 0.025))), 3)
      pose[i]  <- sample(c("Down/Side", "Left", "Right"), 1, prob = c(0.42, 0.30, 0.28))
      conf[i]  <- round(runif(1, 0.75, 0.95), 3)
      alert[i] <- "ON"
    } else if (b == "Using Phone") {
      ear[i]   <- round(min(0.40, max(0.20, rnorm(1, mean = 0.28, sd = 0.025))), 3)
      pose[i]  <- sample(c("Down/Side", "Down", "Forward"), 1, prob = c(0.72, 0.18, 0.10))
      conf[i]  <- round(runif(1, 0.72, 0.95), 3)
      alert[i] <- "ON"
    } else if (b == "Eating") {
      ear[i]   <- round(min(0.42, max(0.20, rnorm(1, mean = 0.29, sd = 0.028))), 3)
      pose[i]  <- sample(c("Forward", "Down"), 1, prob = c(0.65, 0.35))
      conf[i]  <- round(runif(1, 0.60, 0.92), 3)
      alert[i] <- "ON"
    } else if (b == "Drinking") {
      ear[i]   <- round(min(0.42, max(0.20, rnorm(1, mean = 0.28, sd = 0.026))), 3)
      pose[i]  <- sample(c("Forward", "Down"), 1, prob = c(0.70, 0.30))
      conf[i]  <- round(runif(1, 0.60, 0.92), 3)
      alert[i] <- "ON"
    }
  }

  list(ear = ear, pose = pose, conf = conf, alert = alert)
}

generate_session <- function(session_id, start_time, n_target_rows, profile_probs) {
  behaviors <- character(0)
  dt_steps <- numeric(0)

  while (length(behaviors) < n_target_rows) {
    beh <- sample(BEHAVIORS, 1, prob = profile_probs)
    ep_len <- if (beh == "Normal") {
      sample(4:12, 1)
    } else if (beh == "Drowsy") {
      sample(3:8, 1)
    } else if (beh == "Distracted") {
      sample(2:6, 1)
    } else if (beh == "Using Phone") {
      sample(3:7, 1)
    } else {
      sample(2:5, 1)
    }

    ep_len <- min(ep_len, n_target_rows - length(behaviors))
    behaviors <- c(behaviors, rep(beh, ep_len))
    # 3-5s sampling intervals give realistic 10-25 min session durations across ~950 rows
    steps <- sample(3:5, ep_len, replace = TRUE, prob = c(0.15, 0.40, 0.45))
    dt_steps <- c(dt_steps, steps)
  }

  offsets <- c(0, cumsum(dt_steps[-length(dt_steps)]))
  timestamps <- format(start_time + offsets, "%Y-%m-%d %H:%M:%S")
  attrs <- sample_behavior_attrs(behaviors)

  data.frame(
    Session_ID = session_id,
    Timestamp  = timestamps,
    Behavior   = behaviors,
    EAR        = attrs$ear,
    Head_Pose  = attrs$pose,
    Confidence = attrs$conf,
    Alert      = attrs$alert,
    stringsAsFactors = FALSE
  )
}

session_configs <- list(
  list(
    id = "S01",
    start = as.POSIXct("2026-12-01 08:10:00", tz = "UTC"),
    rows = 155,
    probs = c(0.62, 0.14, 0.08, 0.08, 0.04, 0.04)
  ),
  list(
    id = "S02",
    start = as.POSIXct("2026-12-01 13:25:00", tz = "UTC"),
    rows = 210,
    probs = c(0.48, 0.08, 0.14, 0.16, 0.08, 0.06)
  ),
  list(
    id = "S03",
    start = as.POSIXct("2026-12-02 07:45:00", tz = "UTC"),
    rows = 175,
    probs = c(0.76, 0.06, 0.06, 0.04, 0.04, 0.04)
  ),
  list(
    id = "S04",
    start = as.POSIXct("2026-12-02 22:15:00", tz = "UTC"),
    rows = 260,
    probs = c(0.38, 0.28, 0.14, 0.10, 0.05, 0.05)
  ),
  list(
    id = "S05",
    start = as.POSIXct("2026-12-03 17:30:00", tz = "UTC"),
    rows = 145,
    probs = c(0.55, 0.09, 0.12, 0.12, 0.06, 0.06)
  )
)

detections_df <- do.call(
  rbind,
  lapply(session_configs, function(cfg) {
    generate_session(cfg$id, cfg$start, cfg$rows, cfg$probs)
  })
)

write.csv(detections_df, "data/detections.csv", row.names = FALSE)

# Generate ~300 labeled evaluation rows with ~88% accuracy and realistic confusions
n_eval <- 300
gt <- sample(
  BEHAVIORS,
  size = n_eval,
  replace = TRUE,
  prob = c(0.34, 0.16, 0.15, 0.14, 0.11, 0.10)
)

pred <- gt
for (i in seq_len(n_eval)) {
  if (runif(1) < 0.12) {
    g <- gt[i]
    pred[i] <- switch(
      g,
      "Normal"      = sample(c("Drowsy", "Distracted"), 1, prob = c(0.55, 0.45)),
      "Drowsy"      = sample(c("Normal", "Distracted"), 1, prob = c(0.75, 0.25)),
      "Distracted"  = sample(c("Using Phone", "Normal"), 1, prob = c(0.70, 0.30)),
      "Using Phone" = sample(c("Distracted", "Drinking"), 1, prob = c(0.80, 0.20)),
      "Eating"      = sample(c("Drinking", "Normal"), 1, prob = c(0.78, 0.22)),
      "Drinking"    = sample(c("Eating", "Using Phone"), 1, prob = c(0.75, 0.25))
    )
  }
}

eval_attrs <- sample_behavior_attrs(pred)
# Give occasional overconfident errors for error analysis table
wrong_idx <- which(pred != gt)
if (length(wrong_idx) > 0) {
  boost_n <- min(length(wrong_idx), 10)
  eval_attrs$conf[sample(wrong_idx, boost_n)] <- round(runif(boost_n, 0.86, 0.96), 3)
}

eval_timestamps <- format(
  as.POSIXct("2026-12-04 10:00:00", tz = "UTC") + seq(0, by = 3, length.out = n_eval),
  "%Y-%m-%d %H:%M:%S"
)

eval_df <- data.frame(
  Session_ID   = rep(c("EVAL_01", "EVAL_02", "EVAL_03"), each = n_eval / 3),
  Timestamp    = eval_timestamps,
  Ground_Truth = gt,
  Behavior     = pred,
  EAR          = eval_attrs$ear,
  Head_Pose    = eval_attrs$pose,
  Confidence   = eval_attrs$conf,
  Alert        = eval_attrs$alert,
  stringsAsFactors = FALSE
)

write.csv(eval_df, "data/labeled_eval.csv", row.names = FALSE)

cat(sprintf("Generated data/detections.csv (%d rows, %d sessions)\n",
            nrow(detections_df), length(unique(detections_df$Session_ID))))
cat(sprintf("Generated data/labeled_eval.csv (%d rows, accuracy = %.2f%%)\n",
            nrow(eval_df), 100 * mean(eval_df$Ground_Truth == eval_df$Behavior)))
