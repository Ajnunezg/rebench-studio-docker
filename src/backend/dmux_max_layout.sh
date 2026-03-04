#!/usr/bin/env bash
set -euo pipefail

# Build and open a "max" workspace:
# - Top:    codex (full-width main pane)
# - Bottom: claude | forge | codex | droid

readonly SHELL_BIN="${SHELL:-/bin/zsh}"
readonly DEFAULT_SEARCH_ROOT="$HOME/Documents/Cursor"

usage() {
  cat <<'USAGE'
Usage: dmux --max [options]

Options:
  --pick-dir       Force interactive directory picker.
  --root <path>    Use explicit absolute directory as workspace root.
  --reset          Recreate selected session from scratch.
  --reflow         Rebalance layout to canonical proportions.
  --help           Show this help.

Environment:
  DMUX_MAX_ROOT                Optional workspace root (used when --root not set).
  DMUX_MAX_SEARCH_ROOT         Directory search root (default: ~/Documents/Cursor).
  DMUX_MAX_TOP_HEIGHT_PERCENT  Top pane height percent (default: 50).
  DMUX_WORKSPACE_ROOT          Exported into tmux session for pane/worker inheritance.
USAGE
}

expand_tilde() {
  local path="$1"
  case "$path" in
    "~")
      printf '%s\n' "$HOME"
      ;;
    "~/"*)
      printf '%s/%s\n' "$HOME" "${path#~/}"
      ;;
    *)
      printf '%s\n' "$path"
      ;;
  esac
}

require_absolute_path() {
  local candidate="$1"
  if [[ "$candidate" != /* ]]; then
    printf 'Path must be absolute: %s\n' "$candidate" >&2
    return 1
  fi
}

canonicalize_dir() {
  local input="$1"
  local expanded
  expanded="$(expand_tilde "$input")"

  require_absolute_path "$expanded" || return 1

  if [[ ! -d "$expanded" ]]; then
    printf 'Directory does not exist: %s\n' "$expanded" >&2
    return 1
  fi

  (
    cd "$expanded" >/dev/null 2>&1
    pwd -P
  )
}

sanitize_name() {
  local raw="$1"
  local lowered
  lowered="$(printf '%s' "$raw" | tr '[:upper:]' '[:lower:]')"
  printf '%s' "$lowered" | tr -cs '[:alnum:]' '-'
}

path_hash8() {
  local input="$1"
  if command -v shasum >/dev/null 2>&1; then
    printf '%s' "$input" | shasum -a 256 | awk '{print substr($1, 1, 8)}'
    return
  fi
  if command -v md5 >/dev/null 2>&1; then
    printf '%s' "$input" | md5 | awk '{print substr($NF, 1, 8)}'
    return
  fi
  printf '%s' "$input" | cksum | awk '{print substr($1, 1, 8)}'
}

prompt_manual_dir() {
  local input selected
  if [[ ! -t 0 && ! -t 1 ]]; then
    printf 'Interactive directory prompt requires a TTY.\n' >&2
    return 1
  fi

  while true; do
    printf 'Workspace directory (absolute path): ' >/dev/tty
    IFS= read -r input </dev/tty || return 1
    input="$(printf '%s' "$input" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    if [[ -z "$input" ]]; then
      printf 'No directory entered.\n' >&2
      continue
    fi
    if selected="$(canonicalize_dir "$input")"; then
      printf '%s\n' "$selected"
      return 0
    fi
  done
}

pick_project_dir() {
  local search_root expanded_search_root selection
  search_root="${DMUX_MAX_SEARCH_ROOT:-$DEFAULT_SEARCH_ROOT}"
  expanded_search_root="$(expand_tilde "$search_root")"

  if [[ ! -d "$expanded_search_root" ]]; then
    printf 'Search root not found: %s\n' "$expanded_search_root" >&2
    prompt_manual_dir
    return
  fi

  if command -v fzf >/dev/null 2>&1 && command -v fd >/dev/null 2>&1; then
    selection="$({
      printf '%s\n' "$expanded_search_root"
      fd -H -t d -d 4 . "$expanded_search_root" \
        -E .git -E .dmux -E .dmux-hooks -E node_modules -E target 2>/dev/null
    } | awk '!seen[$0]++' | fzf \
      --height=50% \
      --layout=reverse \
      --border \
      --prompt='Workspace > ' \
      --header="Select root directory (Esc to type manually)" \
      --preview 'ls -la {} | head -120' \
      --preview-window='right,60%,border-left' || true)"

    if [[ -n "$selection" ]]; then
      canonicalize_dir "$selection"
      return
    fi
  fi

  prompt_manual_dir
}

resolve_project_root() {
  local cli_root="$1"
  local pick_dir="$2"
  local interactive
  interactive=0
  if [[ -t 0 && -t 1 ]]; then
    interactive=1
  fi

  if [[ -n "$cli_root" ]]; then
    canonicalize_dir "$cli_root"
    return
  fi

  if [[ -n "${DMUX_MAX_ROOT:-}" ]]; then
    canonicalize_dir "$DMUX_MAX_ROOT"
    return
  fi

  if [[ "$pick_dir" -eq 1 && "$interactive" -eq 0 ]]; then
    printf '%s\n' '--pick-dir requires an interactive terminal (TTY).' >&2
    return 1
  fi

  if [[ "$pick_dir" -eq 1 || "$interactive" -eq 1 ]]; then
    pick_project_dir
    return
  fi

  canonicalize_dir "$PWD"
}

session_name_for_root() {
  local root="$1"
  local basename_raw basename_sanitized root_hash
  basename_raw="$(basename "$root")"
  basename_sanitized="$(sanitize_name "$basename_raw")"
  basename_sanitized="${basename_sanitized#-}"
  basename_sanitized="${basename_sanitized%-}"
  if [[ -z "$basename_sanitized" ]]; then
    basename_sanitized="workspace"
  fi
  root_hash="$(path_hash8 "$root")"

  printf 'dmux-max-%s-%s\n' "$basename_sanitized" "$root_hash"
}

apply_max_styling() {
  local session_name="$1"
  local window_name="$2"
  local top_height="${DMUX_MAX_TOP_HEIGHT_PERCENT:-50}"

  if ! [[ "$top_height" =~ ^[0-9]+$ ]]; then
    top_height=50
  fi
  if (( top_height < 10 || top_height > 90 )); then
    top_height=50
  fi

  # Keep panes directly resizable by dragging borders with the mouse.
  tmux set-option -g mouse on
  tmux set-option -t "$session_name" mouse on

  tmux set-window-option -t "${session_name}:${window_name}" pane-border-status top
  tmux set-window-option -t "${session_name}:${window_name}" pane-border-format "#{?pane_active,#[fg=colour81],#[fg=colour244]} #{pane_index}:#{pane_title} "
  tmux set-window-option -t "${session_name}:${window_name}" pane-border-style "fg=colour238"
  tmux set-window-option -t "${session_name}:${window_name}" pane-active-border-style "fg=colour81"

  # Keep a subtle status bar style for this session.
  tmux set-option -t "$session_name" status-style "bg=colour235,fg=colour252"
  tmux set-option -t "$session_name" status-left "#[fg=colour81,bold] dmux --max #[fg=colour244]| #[fg=colour252]#S "
  tmux set-option -t "$session_name" status-right "#[fg=colour244]%Y-%m-%d #[fg=colour81]%H:%M "

  if [[ "${DMUX_MAX_REFLOW_LAYOUT:-0}" == "1" ]]; then
    local top_pane window_height top_lines
    top_pane="$(tmux list-panes -t "${session_name}:${window_name}" -F '#{pane_id}:#{pane_title}' | awk -F: '$2=="Codex (Top)" {print $1; exit}')"
    if [[ -z "$top_pane" ]]; then
      top_pane="$(tmux list-panes -t "${session_name}:${window_name}" -F '#{pane_id}' | sed -n '1p')"
    fi

    # Rebuild canonical layout so bottom panes are balanced horizontally.
    tmux select-layout -t "${session_name}:${window_name}" main-horizontal

    window_height="$(tmux display-message -p -t "${session_name}:${window_name}" '#{window_height}')"
    top_lines=$(( window_height * top_height / 100 ))
    if (( top_lines < 10 )); then
      top_lines=10
    fi
    tmux resize-pane -t "$top_pane" -y "$top_lines"
  fi
}

set_workspace_environment() {
  local session_name="$1"
  local workspace_root="$2"
  tmux set-environment -t "$session_name" DMUX_WORKSPACE_ROOT "$workspace_root"
}

attach_or_switch() {
  local target_session="$1"
  if [[ "${DMUX_MAX_NO_ATTACH:-0}" == "1" || ! -t 1 ]]; then
    printf 'created_or_reused_session=%s\n' "$target_session"
    return
  fi

  if [[ -n "${TMUX:-}" ]]; then
    tmux switch-client -t "$target_session"
  else
    tmux attach-session -t "$target_session"
  fi
}

main() {
  if ! command -v tmux >/dev/null 2>&1; then
    printf 'tmux is required for dmux --max layout.\n' >&2
    exit 1
  fi

  local reset_existing reflow_layout pick_dir
  local cli_root project_root session_name window_name
  reset_existing=0
  reflow_layout=0
  pick_dir=0
  cli_root=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --pick-dir)
        pick_dir=1
        shift
        ;;
      --root)
        if [[ $# -lt 2 ]]; then
          printf '--root requires an absolute path argument.\n' >&2
          exit 1
        fi
        cli_root="$2"
        shift 2
        ;;
      --reset)
        reset_existing=1
        shift
        ;;
      --reflow)
        reflow_layout=1
        shift
        ;;
      --help|-h)
        usage
        exit 0
        ;;
      --)
        shift
        break
        ;;
      *)
        printf 'Unknown option: %s\n' "$1" >&2
        usage >&2
        exit 1
        ;;
    esac
  done

  project_root="$(resolve_project_root "$cli_root" "$pick_dir")"
  session_name="${DMUX_MAX_SESSION:-$(session_name_for_root "$project_root")}"
  window_name="max"

  if tmux has-session -t "$session_name" 2>/dev/null && [[ "$reset_existing" -eq 1 ]]; then
    tmux kill-session -t "$session_name"
  fi

  # Reuse an existing session so long-running agents are not interrupted.
  if tmux has-session -t "$session_name" 2>/dev/null; then
    set_workspace_environment "$session_name" "$project_root"
    if tmux list-windows -t "$session_name" -F '#{window_name}' | grep -Fxq "$window_name"; then
      if [[ "$reflow_layout" -eq 1 ]]; then
        DMUX_MAX_REFLOW_LAYOUT=1 apply_max_styling "$session_name" "$window_name"
      else
        apply_max_styling "$session_name" "$window_name"
      fi
    fi
    attach_or_switch "$session_name"
    return
  fi

  local cols rows
  if [[ -t 1 ]]; then
    cols="$(tput cols 2>/dev/null || printf '220')"
    rows="$(tput lines 2>/dev/null || printf '60')"
  else
    cols="220"
    rows="60"
  fi

  tmux new-session -d -x "$cols" -y "$rows" -s "$session_name" -n "$window_name" -c "$project_root" "$SHELL_BIN -lc codex"
  set_workspace_environment "$session_name" "$project_root"

  local pane_top pane_claude pane_forge pane_codex pane_droid
  pane_top="$(tmux display-message -p -t "${session_name}:${window_name}.0" '#{pane_id}')"
  pane_claude="$(tmux split-window -v -t "$pane_top" -p 70 -c "$project_root" -P -F '#{pane_id}' "$SHELL_BIN -lc claude")"
  pane_forge="$(tmux split-window -h -t "$pane_claude" -p 75 -c "$project_root" -P -F '#{pane_id}' "$SHELL_BIN -lc forge")"
  pane_codex="$(tmux split-window -h -t "$pane_forge" -p 67 -c "$project_root" -P -F '#{pane_id}' "$SHELL_BIN -lc codex")"
  pane_droid="$(tmux split-window -h -t "$pane_codex" -p 50 -c "$project_root" -P -F '#{pane_id}' "$SHELL_BIN -lc droid")"

  tmux select-pane -t "$pane_top" -T "Codex (Top)"
  tmux select-pane -t "$pane_claude" -T "Claude Code"
  tmux select-pane -t "$pane_forge" -T "Forge"
  tmux select-pane -t "$pane_codex" -T "Codex"
  tmux select-pane -t "$pane_droid" -T "Droid"

  tmux select-pane -t "$pane_top"
  DMUX_MAX_REFLOW_LAYOUT=1 apply_max_styling "$session_name" "$window_name"

  # Avoid unused variable warnings in shellcheck-like flows while preserving readability.
  : "$pane_droid"

  attach_or_switch "$session_name"
}

main "$@"
