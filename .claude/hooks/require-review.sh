#!/usr/bin/env bash
# Claude Code PreToolUse hook: block `git commit` from Claude until the staged changes have
# passed the review-commit skill. Exit 0 = allow, exit 2 = block (stderr is shown to Claude).
#
# Only affects commits Claude makes; commits from your own terminal are untouched.
# Bypass for one session: JOURNALY_SKIP_REVIEW=1 claude
set -euo pipefail

command=$(jq -r '.tool_input.command // empty')

# Only gate git commit commands.
if ! grep -Eq '(^|[;&|[:space:]])git[[:space:]]([^;&|]*[[:space:]])?commit([[:space:]]|$)' <<<"$command"; then
  exit 0
fi

if [[ "${JOURNALY_SKIP_REVIEW:-}" == "1" ]]; then
  exit 0
fi

cd "${CLAUDE_PROJECT_DIR:-.}"

# Staging inside the same command means the staged set isn't final when this hook runs.
if grep -Eq '(git[[:space:]]+add|commit[^;&|]*[[:space:]](-a|--all|-[a-zA-Z]*a[a-zA-Z]*)([[:space:]]|$))' <<<"$command"; then
  echo "Commit blocked: stage files in a separate command first (no 'git add ... && git commit', no 'git commit -a'), run the review-commit skill, then commit." >&2
  exit 2
fi

marker="$(git rev-parse --git-dir)/claude-review-ok"
current=$(git diff --staged | shasum -a 256 | cut -d' ' -f1)

if [[ -f "$marker" && "$(cat "$marker")" == "$current" ]]; then
  exit 0
fi

echo "Commit blocked: the staged changes haven't passed review (or changed since). Run the review-commit skill, fix any MUST-FIX findings, then retry the commit." >&2
exit 2
