#!/usr/bin/env bash
# Clean up git worktrees living under $WORKSPACE/worktrees/<repo>/<worktree>/, and task
# folders $WORKSPACE/worktrees/<repo>/<task>/<worktree>/ that group one change's worktrees
# (fix-code puts its task and unit worktrees in one). WORKSPACE defaults to ~/workspace.
#
# Usage: clean-worktrees.sh [options] [repo ...]
#   -k, --keep-branches   only remove the worktree directories; keep the git branches
#   -r, --remote          also delete each branch's upstream branch on its remote
#   -a, --all             remove every worktree of the chosen repos, without picking
#   -n, --dry-run         print what would happen, change nothing
#   -y, --yes             skip the confirmation prompt
#   -h, --help            show this help
#
# Without repo arguments an fzf picker is shown (TAB to multi-select).
# Worktrees are picked with fzf (all preselected) unless -a is given; a task folder
# is one entry, and removing it removes all its worktrees and then the folder.
# Without -k/-y you are also asked which cleanup mode to use.

set -uo pipefail

ROOT="${WORKSPACE:-$HOME/workspace}/worktrees"
KEEP_BRANCHES=""
ALL_WORKTREES=0
DELETE_REMOTE=0
DRY_RUN=0
ASSUME_YES=0
REPOS=()

usage() { sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    -k|--keep-branches)  KEEP_BRANCHES=1 ;;
    -a|--all)            ALL_WORKTREES=1 ;;
    -r|--remote)         DELETE_REMOTE=1 ;;
    -n|--dry-run)        DRY_RUN=1 ;;
    -y|--yes)            ASSUME_YES=1 ;;
    -h|--help)           usage 0 ;;
    -*)                  echo "Unknown option: $1" >&2; usage 1 ;;
    *)                   REPOS+=("${1%/}") ;;
  esac
  shift
done

if [ "$KEEP_BRANCHES" = "1" ] && [ "$DELETE_REMOTE" -eq 1 ]; then
  echo "-k and -r cannot be combined" >&2; exit 1
fi

if [ -t 1 ]; then
  RED=$'\e[31m' GREEN=$'\e[32m' YELLOW=$'\e[33m' DIM=$'\e[2m' BOLD=$'\e[1m' RESET=$'\e[0m'
else
  RED="" GREEN="" YELLOW="" DIM="" BOLD="" RESET=""
fi

have_fzf() { command -v fzf >/dev/null 2>&1 && [ -t 0 ]; }

run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  ${DIM}[dry-run] $*${RESET}"
  else
    "$@"
  fi
}

# Worktree directories (those with a .git file) directly under a folder.
worktrees_in() {
  local d
  for d in "$1"/*/ "$1"/.[!.]*/; do
    d="${d%/}"
    [ -f "$d/.git" ] && echo "$d"
  done
}

# Cleanup entries of a repo folder: each worktree directly under it, and each task
# folder (a directory that is not a worktree itself but holds worktrees).
entries_of() {
  local repo="$1" d
  for d in "$ROOT/$repo"/*/ "$ROOT/$repo"/.[!.]*/; do
    d="${d%/}"
    if [ -f "$d/.git" ] || { [ -d "$d" ] && [ -n "$(worktrees_in "$d")" ]; }; then echo "$d"; fi
  done
}

# The worktrees an entry stands for: itself, or the worktrees in its task folder.
members_of() {
  if [ -f "$1/.git" ]; then echo "$1"; else worktrees_in "$1"; fi
}

is_task_folder() { [ ! -f "$1/.git" ]; }

# Repo folder name of a path under ROOT.
repo_of() { local rel="${1#"$ROOT/"}"; echo "${rel%%/*}"; }

# Repo folders under ROOT that contain at least one worktree.
list_repos() {
  local d name
  for d in "$ROOT"/*/ "$ROOT"/.[!.]*/; do
    [ -d "$d" ] || continue
    name="$(basename "$d")"
    [ -n "$(entries_of "$name")" ] && echo "$name"
  done
}

# GNU coreutils stat/date vs. BSD (macOS).
if stat -c %Y / >/dev/null 2>&1; then GNU_STAT=1; else GNU_STAT=0; fi

# Modification times (epoch seconds) of the given files, one per line.
mtimes() {
  if [ "$GNU_STAT" -eq 1 ]; then stat -c %Y "$@" 2>/dev/null; else stat -f %m "$@" 2>/dev/null; fi
}

# Epoch seconds -> "YYYY-MM-DD HH:MM", or "?" when unknown.
fmt_date() {
  [ -n "$1" ] && [ "$1" != "0" ] || { echo "?"; return; }
  if [ "$GNU_STAT" -eq 1 ]; then date -d "@$1" '+%Y-%m-%d %H:%M'; else date -r "$1" '+%Y-%m-%d %H:%M'; fi
}

# Disk usage of a path in KiB (du -k is the same on GNU and BSD).
size_kb() { local k; k="$(du -sk "$1" 2>/dev/null | cut -f1)"; echo "${k:-0}"; }

# KiB -> "512K", "3.0M", "1.2G".
fmt_size() {
  awk -v k="${1:-0}" 'BEGIN {
    if (k < 1024) printf "%dK", k
    else if (k < 1048576) printf "%.1fM", k / 1024
    else printf "%.1fG", k / 1048576 }'
}

# When the worktree was added: birth time of its .git file (falls back to mtime).
added_epoch() {
  local t=""
  if [ "$GNU_STAT" -eq 1 ]; then t="$(stat -c %W "$1/.git" 2>/dev/null)"; else t="$(stat -f %B "$1/.git" 2>/dev/null)"; fi
  [ -n "$t" ] && [ "$t" != "0" ] && [ "$t" != "-" ] || t="$(mtimes "$1/.git")"
  echo "$t"
}

# Last change: newest of the HEAD commit time and modified/untracked file mtimes.
changed_epoch() {
  local wt="$1" commit f paths=()
  commit="$(git -C "$wt" log -1 --format=%ct 2>/dev/null)"
  while IFS= read -r -d '' f; do
    [ -e "$wt/$f" ] && paths+=("$wt/$f")
  done < <(git -C "$wt" ls-files -z -m -o --exclude-standard 2>/dev/null)
  { echo "${commit:-0}"; [ ${#paths[@]} -gt 0 ] && mtimes "${paths[@]}"; } | sort -n | tail -1
}

# One-line status for a worktree: branch, dirty, unpushed, added and last changed dates.
describe() {
  local wt="$1" branch flags=""
  branch="$(git -C "$wt" branch --show-current 2>/dev/null)"
  [ -z "$branch" ] && branch="(detached)"
  [ -n "$(git -C "$wt" status --porcelain 2>/dev/null)" ] && flags+=" ${RED}dirty${RESET}"
  if git -C "$wt" rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
    [ "$(git -C "$wt" rev-list --count '@{u}..HEAD' 2>/dev/null)" != "0" ] && flags+=" ${YELLOW}unpushed${RESET}"
  elif [ "$branch" != "(detached)" ]; then
    flags+=" ${YELLOW}no-upstream${RESET}"
  fi
  flags+="  ${DIM}added $(fmt_date "$(added_epoch "$wt")"), changed $(fmt_date "$(changed_epoch "$wt")")${RESET}"
  # Path below the repo folder: <worktree> or <task-folder>/<worktree>.
  echo "${wt#"$ROOT/"*/}  ${DIM}[$branch]${RESET}$flags"
}

# describe, computed once per worktree per run. fzf previews run in a child shell,
# so the cache lives in a temp dir; write-then-rename keeps a cancelled preview
# from leaving a partial entry.
DESC_CACHE="$(mktemp -d "${TMPDIR:-/tmp}/clean-worktrees.XXXXXX")"
trap 'rm -rf "$DESC_CACHE"' EXIT
describe_cached() {
  local f
  f="$DESC_CACHE/$(printf '%s' "$1" | tr '/' '%')"
  [ -f "$f" ] || { describe "$1" > "$f.$$" && mv "$f.$$" "$f"; }
  cat "$f"
}

# size_kb, computed once per entry per run (worktrees with dependencies are slow to measure).
size_cached() {
  local f
  f="$DESC_CACHE/size$(printf '%s' "$1" | tr '/' '%')"
  [ -f "$f" ] || { size_kb "$1" > "$f.$$" && mv "$f.$$" "$f"; }
  cat "$f"
}

# One line for an entry: a worktree's status, or a task folder with its worktree count
# and the branch of its task worktree.
describe_entry() {
  local e="$1" n lead branch
  is_task_folder "$e" || { describe_cached "$e"; return; }
  n="$(members_of "$e" | wc -l | tr -d ' ')"
  lead="$e/task"; [ -f "$lead/.git" ] || lead="$(members_of "$e" | head -1)"
  branch="$(git -C "$lead" branch --show-current 2>/dev/null)"
  echo "$(basename "$e")/  ${BOLD}$n worktrees${RESET}  ${DIM}[${branch:-(detached)}]${RESET}"
}

# describe_entry (with its disk usage when --size is given), followed for a task folder
# by the status of each of its worktrees.
describe_entry_long() {
  local m
  if [ "$1" = "--size" ]; then
    shift; echo "$(describe_entry "$1")  ${BOLD}$(fmt_size "$(size_cached "$1")")${RESET}"
  else
    describe_entry "$1"
  fi
  if is_task_folder "$1"; then
    while IFS= read -r m; do echo "    $(describe_cached "$m")"; done < <(members_of "$1")
  fi
}

# fzf previews run in a child bash; give it the helpers and settings.
export -f worktrees_in entries_of members_of is_task_folder describe describe_cached \
  describe_entry describe_entry_long mtimes fmt_date added_epoch changed_epoch \
  size_kb fmt_size size_cached
export ROOT RED YELLOW DIM BOLD RESET GNU_STAT DESC_CACHE

# --- pick repos -----------------------------------------------------------
if [ ${#REPOS[@]} -eq 0 ]; then
  ALL_REPOS=()
  while IFS= read -r r; do ALL_REPOS+=("$r"); done < <(list_repos)
  [ ${#ALL_REPOS[@]} -eq 0 ] && { echo "No worktrees found under $ROOT"; exit 0; }

  if have_fzf; then
    while IFS= read -r r; do REPOS+=("$r"); done < <(
      printf '%s\n' "${ALL_REPOS[@]}" | fzf --multi --ansi --with-shell 'bash -c' \
        --header 'Pick repos to clean (TAB = select, ctrl-a = all, ENTER = confirm)' \
        --bind 'ctrl-a:select-all' \
        --preview 'entries_of {} | while IFS= read -r e; do describe_entry_long "$e"; done' \
        --preview-window 'right,60%'
    )
  else
    echo "Repos with worktrees:"
    i=1; for r in "${ALL_REPOS[@]}"; do echo "  $i) $r"; i=$((i+1)); done
    read -r -p "Numbers to clean (space separated, 'a' for all): " picks
    if [ "$picks" = "a" ]; then
      REPOS=("${ALL_REPOS[@]}")
    else
      for n in $picks; do
        [ -n "${ALL_REPOS[$((n-1))]:-}" ] && REPOS+=("${ALL_REPOS[$((n-1))]}")
      done
    fi
  fi
fi
[ ${#REPOS[@]} -eq 0 ] && { echo "Nothing selected."; exit 0; }

# --- collect worktrees ----------------------------------------------------
TARGETS=()
for repo in "${REPOS[@]}"; do
  [ -d "$ROOT/$repo" ] || { echo "${YELLOW}Skipping unknown repo: $repo${RESET}" >&2; continue; }
  while IFS= read -r wt; do TARGETS+=("$wt"); done < <(entries_of "$repo")
done

if [ "$ALL_WORKTREES" -eq 0 ] && [ ${#TARGETS[@]} -gt 0 ] && have_fzf; then
  PICKED=()
  # Each line is "<repo>/<entry><TAB><status line>"; only the status line is shown.
  while IFS=$'\t' read -r rel _; do PICKED+=("$ROOT/$rel"); done < <(
    for wt in "${TARGETS[@]}"; do
      printf '%s\t%s\n' "${wt#"$ROOT/"}" "$(repo_of "$wt")/$(describe_entry "$wt")"
    done | fzf --multi --ansi --delimiter '\t' --with-nth 2.. --bind 'start:select-all,ctrl-a:toggle-all' \
      --with-shell 'bash -c' \
      --header 'Pick worktrees and task folders (all preselected, TAB toggles, ctrl-a toggles all)' \
      --preview 'e="$ROOT"/{1}; if is_task_folder "$e"; then describe_entry_long --size "$e"; else
        echo "Size: $(fmt_size "$(size_cached "$e")")"; echo
        git -C "$e" log --oneline -10 --color=always; echo; git -C "$e" status --short; fi'
  )
  TARGETS=(${PICKED[@]+"${PICKED[@]}"})
fi
[ ${#TARGETS[@]} -eq 0 ] && { echo "No worktrees selected."; exit 0; }

# --- pick mode ------------------------------------------------------------
if [ -z "$KEEP_BRANCHES" ]; then
  if [ "$ASSUME_YES" -eq 1 ]; then
    KEEP_BRANCHES=0
  else
    MODE_FULL="Remove worktrees AND delete their branches"
    MODE_DIR="Remove worktree directories only (keep branches)"
    if have_fzf; then
      mode="$(printf '%s\n%s\n' "$MODE_FULL" "$MODE_DIR" | fzf --no-multi --height 5 --header 'Cleanup mode')"
    else
      echo "1) $MODE_FULL"; echo "2) $MODE_DIR"
      read -r -p "Mode [1/2]: " n
      [ "$n" = "2" ] && mode="$MODE_DIR" || { [ "$n" = "1" ] && mode="$MODE_FULL"; }
    fi
    case "${mode:-}" in
      "$MODE_FULL") KEEP_BRANCHES=0 ;;
      "$MODE_DIR")  KEEP_BRANCHES=1 ;;
      *) echo "Aborted."; exit 0 ;;
    esac
  fi
fi
if [ "$KEEP_BRANCHES" -eq 1 ] && [ "$DELETE_REMOTE" -eq 1 ]; then
  echo "${YELLOW}Keeping branches, so remote branches are kept too.${RESET}"
  DELETE_REMOTE=0
fi

# --- confirm --------------------------------------------------------------
echo
if [ "$KEEP_BRANCHES" -eq 1 ]; then
  echo "${BOLD}Will remove these worktree directories (branches are kept):${RESET}"
else
  if [ "$DELETE_REMOTE" -eq 1 ]; then
    echo "${BOLD}Will remove these worktrees ${RED}and delete their local and remote branches${RESET}${BOLD}:${RESET}"
  else
    echo "${BOLD}Will remove these worktrees ${RED}and delete their branches${RESET}${BOLD}:${RESET}"
  fi
fi
TOTAL_KB=0
for wt in "${TARGETS[@]}"; do
  echo "  $(repo_of "$wt")/$(describe_entry_long --size "$wt")"
  TOTAL_KB=$((TOTAL_KB + $(size_cached "$wt")))
done
echo "Total: ${BOLD}$(fmt_size "$TOTAL_KB")${RESET} in ${#TARGETS[@]} entries"
echo

if [ "$ASSUME_YES" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  read -r -p "Proceed? [y/N] " ok
  case "$ok" in y|Y|yes) ;; *) echo "Aborted."; exit 0 ;; esac
fi

# --- clean ----------------------------------------------------------------
FAILED=0
MAIN_REPOS=()
# Remove one worktree and, unless kept, its branch (and its remote branch with -r).
clean_worktree() {
  local wt="$1" branch up_remote up_branch common main
  echo "${BOLD}$(repo_of "$wt")/${wt#"$ROOT/"*/}${RESET}"
  branch="$(git -C "$wt" branch --show-current 2>/dev/null)"
  # Read the upstream now: deleting the local branch drops its config.
  up_remote="" up_branch=""
  if [ -n "$branch" ]; then
    up_remote="$(git -C "$wt" config "branch.$branch.remote" 2>/dev/null)"
    up_branch="$(git -C "$wt" config "branch.$branch.merge" 2>/dev/null)"
    up_branch="${up_branch#refs/heads/}"
  fi
  common="$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
  main=""
  # <repo>/.git -> <repo>; a bare repo is used as-is
  if [ -n "$common" ]; then
    [ "$(basename "$common")" = ".git" ] && main="$(dirname "$common")" || main="$common"
  fi

  if [ -z "$main" ] || [ ! -d "$common" ]; then
    echo "  ${YELLOW}main repo not found; deleting directory only${RESET}"
    run rm -rf "$wt"
    return
  fi

  if ! run git -C "$main" worktree remove --force "$wt"; then
    echo "  ${YELLOW}git worktree remove failed; deleting directory${RESET}"
    run rm -rf "$wt"
  fi
  MAIN_REPOS+=("$main")

  if [ "$KEEP_BRANCHES" -eq 0 ] && [ -n "$branch" ]; then
    if run git -C "$main" branch -D "$branch"; then
      [ "$DRY_RUN" -eq 1 ] || echo "  ${GREEN}deleted branch $branch${RESET}"
    else
      echo "  ${RED}could not delete branch $branch${RESET}"; FAILED=1
    fi
    if [ "$DELETE_REMOTE" -eq 1 ]; then
      if [ -z "$up_remote" ] || [ "$up_remote" = "." ] || [ -z "$up_branch" ]; then
        echo "  ${DIM}no remote upstream${RESET}"
      elif ! git -C "$main" ls-remote --exit-code --heads "$up_remote" "$up_branch" >/dev/null 2>&1; then
        echo "  ${DIM}remote branch $up_remote/$up_branch already gone${RESET}"
      elif run git -C "$main" push "$up_remote" --delete "$up_branch"; then
        [ "$DRY_RUN" -eq 1 ] || echo "  ${GREEN}deleted remote branch $up_remote/$up_branch${RESET}"
      else
        echo "  ${RED}could not delete remote branch $up_remote/$up_branch${RESET}"; FAILED=1
      fi
    fi
  elif [ -n "$branch" ]; then
    echo "  ${DIM}kept branch $branch${RESET}"
  fi
}

for entry in "${TARGETS[@]}"; do
  MEMBERS=()
  while IFS= read -r wt; do MEMBERS+=("$wt"); done < <(members_of "$entry")
  for wt in ${MEMBERS[@]+"${MEMBERS[@]}"}; do clean_worktree "$wt"; done
  # The task folder exists only to group these worktrees; remove it with what is left.
  if is_task_folder "$entry" && [ -d "$entry" ]; then
    if run rm -rf "$entry"; then
      [ "$DRY_RUN" -eq 1 ] || echo "${GREEN}removed task folder $(repo_of "$entry")/$(basename "$entry")/${RESET}"
    else
      echo "${RED}could not remove task folder $entry${RESET}"; FAILED=1
    fi
  fi
done

# Clear stale worktree metadata (never touches branches) and empty repo folders.
if [ ${#MAIN_REPOS[@]} -gt 0 ]; then
  printf '%s\n' "${MAIN_REPOS[@]}" | sort -u | while IFS= read -r main; do
    run git -C "$main" worktree prune
  done
fi
for repo in "${REPOS[@]}"; do
  d="$ROOT/$repo"
  if [ -d "$d" ] && [ -z "$(ls -A "$d" 2>/dev/null)" ]; then run rmdir "$d"; fi
done

echo
[ "$FAILED" -eq 0 ] && echo "${GREEN}Done.${RESET}" || { echo "${RED}Done with errors.${RESET}"; exit 1; }
