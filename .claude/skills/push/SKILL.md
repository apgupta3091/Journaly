---
name: push
description: Commit any outstanding changes (after checks), then push the current branch to origin and point to its pull request.
disable-model-invocation: true
argument-hint: "[message hint]"
---

# Push

The user typed `/push`, which means they want the current branch pushed now. Message hint for
any commit (may be empty): `$ARGUMENTS`

## 1. Check the branch

Run `git branch --show-current` and `git status --short`.

- On `main`: don't push. This repo uses `pr-NN-<slug>` branches with PRs into `main`. Tell the
  user and ask how they want to proceed.
- Detached HEAD: stop and tell the user.

## 2. Commit outstanding work

If there are staged, unstaged or untracked changes, follow the `commit` skill's steps
(`.claude/skills/commit/SKILL.md`: stage, checks, write message, commit) using the hint above.
The AI review runs only if the user asked for it. If checks fail or a review returns
**VERDICT: BLOCK**, stop. Nothing gets pushed.

If after that there is still nothing new to push (`git status -sb` shows the branch isn't
ahead of its upstream and an upstream exists), say so and stop.

## 3. Push

- No upstream yet: `git push -u origin <branch>`.
- Upstream exists: `git push`.
- Never force-push (`--force`, `--force-with-lease`) unless the user explicitly asks. If the
  push is rejected because the remote has new commits, show the error and ask whether to
  `git pull --rebase` first.
- If authentication fails, tell the user to fix credentials and retry. Don't try to change
  credential settings yourself.

## 4. Point to the pull request

- If the `gh` CLI is installed and logged in: `gh pr view` for an existing PR. If
  there isn't one, ask the user whether to open one (`gh pr create --base main`). Title from the
  branch's commits. The body summarizes the change and has a test plan, and ends with the PR
  attribution line Claude Code is configured to add, if there is one.
- Otherwise: build the compare link from `git remote get-url origin`:
  `https://github.com/<owner>/<repo>/compare/main...<branch>?expand=1` and give it to the user.

## 5. Report

Show the branch, the commits pushed (`git log --oneline origin/main..HEAD`), and the PR or
compare link.
