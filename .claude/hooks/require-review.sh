#!/usr/bin/env bash
# Claude Code hook entry point (PreToolUse + PostToolUse on Bash). The logic lives in
# require_review.py; see its docstring. The gate is off unless JOURNALY_REQUIRE_REVIEW=1.
# When it's on, this wrapper makes it fail closed if python3 is missing or crashes. Claude Code
# treats a hook that exits with anything other than 2 as "allow", which would silently open it.
input=$(cat)

looks_like_commit() {
  [[ "${JOURNALY_REQUIRE_REVIEW:-}" == "1" ]] && ! grep -q '"PostToolUse"' <<<"$input" && grep -q 'git' <<<"$input" && grep -q 'commit' <<<"$input"
}

if ! command -v python3 >/dev/null 2>&1; then
  if looks_like_commit; then
    echo "Commit blocked: python3 is required for the review gate (.claude/hooks/require_review.py)." >&2
    exit 2
  fi
  exit 0
fi

python3 "$(dirname "$0")/require_review.py" <<<"$input"
rc=$?
if [[ $rc -ne 0 && $rc -ne 2 ]] && looks_like_commit; then
  echo "Commit blocked: the review gate failed (exit $rc)." >&2
  exit 2
fi
exit $rc
