# Global configuration, packages, Swiss Technical palette, and theme_dms()

user_lib <- Sys.getenv("R_LIBS_USER")
if (nzchar(user_lib) && dir.exists(user_lib)) {
  .libPaths(unique(c(user_lib, .libPaths())))
}

suppressPackageStartupMessages({
  library(shiny)
  library(bslib)
  library(dplyr)
  library(tidyr)
  library(readr)
  library(lubridate)
  library(ggplot2)
  library(plotly)
  library(DT)
  library(scales)
  library(jsonlite)
  library(httr2)
})

HAS_YARDSTICK <- requireNamespace("yardstick", quietly = TRUE)

`%||%` <- function(x, y) {
  if (is.null(x) || length(x) == 0) y else x
}

API_BASE_URL <- sub("/+$", "", Sys.getenv("DMS_API_URL", "http://127.0.0.1:8000"))
SFACE_COSINE_THRESHOLD <- 0.363

BEHAVIOR_LEVELS <- c(
  "Normal",
  "Drowsy",
  "Distracted",
  "Using Phone",
  "Eating",
  "Drinking",
  "Incapacitation"
)

RISKY_BEHAVIORS <- c(
  "Drowsy",
  "Distracted",
  "Using Phone",
  "Eating",
  "Drinking",
  "Incapacitation"
)

UNSAFE_ACTION_BEHAVIORS <- c(
  "Using Phone",
  "Eating",
  "Drinking"
)

BEHAVIOR_COLORS <- c(
  "Normal"         = "#15803D",
  "Drowsy"         = "#DC2626",
  "Distracted"     = "#D97706",
  "Using Phone"    = "#EA580C",
  "Eating"         = "#2563EB",
  "Drinking"       = "#0F766E",
  "Incapacitation" = "#B91C1C"
)

IDENTITY_COLORS <- c(
  "MATCH"    = "#15803D",
  "MISMATCH" = "#DC2626",
  "NO_FACE"  = "#D97706"
)

ALERT_COLORS <- c(
  "ON"  = "#DC2626",
  "OFF" = "#15803D"
)

VIOLATION_SPECS <- list(
  "Drowsy" = list(
    title       = "Prolonged Eye Closure / Fatigue",
    severity    = "Critical",
    ep_penalty  = 2.5,
    sec_penalty = 0.25
  ),
  "Using Phone" = list(
    title       = "Handheld Mobile Phone Use",
    severity    = "High",
    ep_penalty  = 2.0,
    sec_penalty = 0.18
  ),
  "Distracted" = list(
    title       = "Eyes / Head Turned Off Road",
    severity    = "Moderate-High",
    ep_penalty  = 1.4,
    sec_penalty = 0.12
  ),
  "Eating" = list(
    title       = "Eating While Driving",
    severity    = "Moderate",
    ep_penalty  = 0.8,
    sec_penalty = 0.06
  ),
  "Drinking" = list(
    title       = "Drinking While Driving",
    severity    = "Low-Moderate",
    ep_penalty  = 0.6,
    sec_penalty = 0.05
  ),
  "No Driver" = list(
    title       = "Driver Absent From Seat",
    severity    = "Critical",
    ep_penalty  = 3.5,
    sec_penalty = 0.30
  ),
  "Incapacitation" = list(
    title       = "Acute Medical / Unresponsive Slump",
    severity    = "Critical",
    ep_penalty  = 5.0,
    sec_penalty = 0.45
  ),
  "Possible Child" = list(
    title       = "Secondary Small Occupant Advisory",
    severity    = "Advisory",
    ep_penalty  = 0.0,
    sec_penalty = 0.0
  ),
  "Normal" = list(
    title       = "Compliant - Eyes on Road",
    severity    = "None",
    ep_penalty  = 0.0,
    sec_penalty = 0.0
  )
)

safe_behavior_color <- function(beh) {
  b <- as.character(beh %||% "")[1]
  if (is.na(b) || !nzchar(b)) return("#111111")
  if (b %in% names(BEHAVIOR_COLORS)) return(unname(BEHAVIOR_COLORS[b]))
  if (b == "No Driver") return("#DC2626")
  if (b == "Possible Child") return("#D97706")
  "#111111"
}

get_violation_spec <- function(beh) {
  b <- as.character(beh %||% "Normal")[1]
  if (!is.na(b) && (b %in% names(VIOLATION_SPECS))) {
    return(VIOLATION_SPECS[[b]])
  }
  list(title = "Unclassified Event", severity = "Info", ep_penalty = 0.0, sec_penalty = 0.0)
}

DEFAULT_EVAL_PATH <- "data/labeled_eval.csv"
DEFAULT_EAR_THRESHOLD <- 0.20

dms_theme <- bslib::bs_theme(
  version = 5,
  bg = "#F3F5F8",
  fg = "#0F172A",
  primary = "#0F172A",
  secondary = "#475569",
  base_font = bslib::font_google("IBM Plex Sans", local = FALSE),
  code_font = bslib::font_google("IBM Plex Mono", local = FALSE),
  "border-radius" = "8px",
  "border-radius-sm" = "6px",
  "border-radius-lg" = "10px",
  "border-color" = "#D5DCE6",
  "card-bg" = "#FFFFFF",
  "card-border-color" = "#D5DCE6",
  "navbar-bg" = "#FFFFFF",
  "input-bg" = "#FFFFFF",
  "input-border-color" = "#D5DCE6",
  "input-color" = "#0F172A"
)

DMS_THEME <- dms_theme

theme_dms <- function(base_size = 11) {
  ggplot2::theme_minimal(base_size = base_size, base_family = "IBM Plex Sans") +
    ggplot2::theme(
      plot.background   = ggplot2::element_rect(fill = "#FFFFFF", color = NA),
      panel.background  = ggplot2::element_rect(fill = "#FFFFFF", color = NA),
      panel.grid.major  = ggplot2::element_line(color = "#E5E5DF", linewidth = 0.4, linetype = "dashed"),
      panel.grid.minor  = ggplot2::element_blank(),
      axis.line         = ggplot2::element_line(color = "#111111", linewidth = 0.4),
      text              = ggplot2::element_text(family = "IBM Plex Sans", color = "#111111"),
      plot.title        = ggplot2::element_text(family = "IBM Plex Sans", color = "#111111", face = "bold", size = base_size + 1),
      plot.subtitle     = ggplot2::element_text(family = "IBM Plex Sans", color = "#52524E", size = base_size - 1),
      axis.title        = ggplot2::element_text(family = "IBM Plex Sans", color = "#111111", size = 9, face = "bold"),
      axis.text         = ggplot2::element_text(family = "IBM Plex Mono", color = "#52524E", size = 9),
      legend.background = ggplot2::element_rect(fill = "#FFFFFF", color = NA),
      legend.key        = ggplot2::element_rect(fill = "#FFFFFF", color = NA),
      legend.title      = ggplot2::element_text(family = "IBM Plex Sans", color = "#111111", size = 9, face = "bold"),
      legend.text       = ggplot2::element_text(family = "IBM Plex Sans", color = "#52524E", size = 9),
      strip.background  = ggplot2::element_rect(fill = "#ECECE8", color = "#D4D4CE"),
      strip.text        = ggplot2::element_text(family = "IBM Plex Sans", color = "#111111", face = "bold", size = 9)
    )
}

dms_plotly_layout <- function(fig) {
  fig |>
    plotly::layout(
      paper_bgcolor = "#FFFFFF",
      plot_bgcolor  = "#FFFFFF",
      font          = list(family = "IBM Plex Sans", color = "#111111"),
      hoverlabel    = list(
        bgcolor     = "#FFFFFF",
        bordercolor = "#111111",
        font        = list(family = "IBM Plex Mono", color = "#111111", size = 11)
      )
    ) |>
    plotly::config(displayModeBar = "hover", displaylogo = FALSE, modeBarButtonsToRemove = c("lasso2d", "select2d"))
}

dms_ggplotly <- function(p, tooltip = "text") {
  plotly::ggplotly(p, tooltip = tooltip) |>
    dms_plotly_layout()
}

dms_datatable <- function(df, page_length = 10, ...) {
  DT::datatable(
    df,
    rownames = FALSE,
    class = "cell-border stripe hover compact",
    options = list(
      pageLength = page_length,
      scrollX = TRUE,
      autoWidth = FALSE,
      dom = "ftip"
    ),
    ...
  )
}
