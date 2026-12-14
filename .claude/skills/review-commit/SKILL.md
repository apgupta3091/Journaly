---
name: review-commit
description: Review staged changes before a git commit. Runs lint, typecheck and tests, then has the backend-reviewer subagent check Python/FastAPI best practice, tooling and system design. On a pass it records the approval so the commit gate lets `git commit` through. Use when the user asks to review before committing, or when the commit gate hook blocks a commit.
---

# Review staged changes before committing

Run these steps in order from the repository root.

## 1. Check something is staged

Run `git diff --staged --stat`. If it prints nothing, tell the user nothing is staged and stop.

## 2. Deterministic checks

Run `make lint typecheck test`.

If it fails: show the relevant failing output, say **VERDICT: BLOCK (checks failed)**, offer to
fix the failures, and stop. Don't launch the reviewer; there's no point reviewing code that
doesn't pass the basic checks.

Note: `make lint` checks the working tree, not just the staged files. If unstaged edits are what
fail, say so.

## 3. AI review

Launch the `backend-reviewer` subagent with the Agent tool. In the prompt, pass the output of
`git diff --staged --stat` and ask it to review the staged changes. It reads the diff itself.

## 4. Report

Relay its findings to the user grouped as MUST-FIX, SHOULD-FIX and NIT, keeping each `file:line`
reference, then state the verdict.

## 5. Record the result

- **VERDICT: PASS** — record the approval for exactly this staged content:

  ```bash
  git diff --staged | shasum -a 256 | cut -d' ' -f1 > "$(git rev-parse --git-dir)/claude-review-ok"
  ```

  Tell the user the commit gate is now open for this staged set. Any change to what's staged
  invalidates it.
- **VERDICT: BLOCK** — don't write the marker. Offer to fix the MUST-FIX items. After fixing and
  re-staging, run this skill again from step 1.

## 6. Don't commit

This skill never commits. Committing is up to the user, or to whatever task asked for the review.
Stage files and commit in **separate** commands (no `git add ... && git commit`, no `git commit -a`)
so the gate sees the same staged content that was reviewed.
