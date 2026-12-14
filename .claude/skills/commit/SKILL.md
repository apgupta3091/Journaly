---
name: commit
description: Stage changes, run the review-commit review, and create a git commit with a well-written message. Optional argument is a hint for the commit message.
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
- Stage in its **own** Bash command. The commit gate rejects `git add ... && git commit` and
  `git commit -a`.

## 3. Review

Run the `review-commit` skill on the staged changes.

- **VERDICT: BLOCK** — show the findings and stop. Don't commit. Offer to fix the MUST-FIX
  items; after fixing, the user can run `/commit` again.
- **VERDICT: PASS** — continue. Briefly mention any SHOULD-FIX items.

## 4. Write the message

Base it on `git diff --staged` and the style in `git log`, plus the user's hint if given.

- Subject: imperative mood, at most 72 characters, no trailing period (e.g.
  `Add Dockerfile and compose stack for local dev`).
- Body (only when useful): blank line, then *why* the change was made and anything a reviewer
  should know, wrapped at 72 columns.
- End with the commit attribution trailer Claude Code is configured to add, if there is one.
- The commit gate scans the command text, so don't put `git add`, `git commit` or a standalone
  `-a` inside the message.

## 5. Commit

Commit with a heredoc so formatting survives:

```bash
git commit -F - <<'EOF'
<subject>

<body>
EOF
```

- If git's pre-commit hooks (ruff, mypy) fail or modify files: show the output, fix the issue,
  re-stage in a separate command, and go back to step 3, since the staged content changed.
- Never use `--no-verify` or `--amend` unless the user explicitly asks.

## 6. Report

Show `git log --oneline -1` and `git status --short`. Don't push; that's `/push`.
