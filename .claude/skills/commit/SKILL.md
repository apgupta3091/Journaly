---
name: commit
description: Stage changes, run lint/typecheck/tests, and create a git commit with a well-written message. Optional argument is a hint for the commit message; include the word "review" to also run the AI review.
disable-model-invocation: true
argument-hint: "[message hint]"
---

# Commit

The user typed `/commit`, which means they want a commit now. Message hint (may be empty):
`$ARGUMENTS`

## 1. Look at the state

Run `git status --short`, `git branch --show-current` and `git log --oneline -5`.

- Nothing to commit (clean tree, nothing staged): say so and stop.
- On `main`: this repo works on `pr-NN-<slug>` branches. Ask the user whether to create a
  branch first or commit to `main` anyway, then continue.

## 2. Stage

- If something is **already staged**, commit exactly that. Don't add more; mention any unstaged
  or untracked files you're leaving out.
- If **nothing is staged**, stage all changed and untracked files **by explicit path**
  (`git add path1 path2 ...`, never `git add -A` / `git add .`).
- Never stage `.env` (any `.env.*` except `.env.example`), keys, credentials, `*.tfstate`, or
  large binaries. If one shows up, leave it out and warn the user.
- Stage in its **own** Bash command. The commit gate rejects commits combined with staging
  commands, and commits that use `-a`, `-i`, `-o` or path arguments.

## 3. Checks

Run `make lint typecheck test`. If anything under `.claude/hooks/` is staged, also run
`python3 -m unittest discover -s .claude/hooks -p 'test_*.py'`. If a check fails, show the
output and stop. Don't commit. Offer to fix it. (`make test` needs Postgres: `make up`.)

**AI review is opt-in.** Run it only if the user asked for one (e.g. `/commit review`, or
saying so in the conversation). In that case, follow `.claude/skills/review-commit/SKILL.md`
from step 1. On **VERDICT: BLOCK**, show the findings and stop. On **PASS**, continue and
briefly mention any SHOULD-FIX items. Never launch the `backend-reviewer` agent otherwise.

## 4. Write the message

Base it on `git diff --staged` and the style in `git log`, plus the user's hint if given.

- Subject: imperative mood, at most 72 characters, no trailing period (e.g.
  `Add Dockerfile and compose stack for local dev`).
- Body (only when useful): blank line, then *why* the change was made and anything a reviewer
  should know, wrapped at 72 columns.
- End with the commit attribution trailer Claude Code is configured to add, if there is one.

## 5. Commit

Commit with a heredoc so formatting survives:

```bash
git commit -F - <<'EOF'
<subject>

<body>
EOF
```

- If git's pre-commit hooks (ruff, mypy) fail or modify files: show the output, fix the issue,
  re-stage in a separate command, and go back to step 3.
- Never use `--no-verify` or `--amend` unless the user explicitly asks.
- If the commit gate is on (`JOURNALY_REQUIRE_REVIEW=1`) and blocks the commit, tell the user
  to run `/review-commit`. Don't try to work around it.

## 6. Report

Show `git log --oneline -1` and `git status --short`. Don't push; that's `/push`.
