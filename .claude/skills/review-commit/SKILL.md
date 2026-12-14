---
name: review-commit
description: AI review of staged changes before a git commit. Runs lint, typecheck and tests, then has the backend-reviewer subagent check Python/FastAPI best practice, tooling and system design. On a pass it records the approval for the (opt-in) commit gate.
disable-model-invocation: true
---

# Review staged changes before committing

Run these steps in order from the repository root.

## 1. Check something is staged

Run `git diff --staged --stat`. If it prints nothing, tell the user nothing is staged and stop.

Then run `git write-tree` and note the ID it prints: the **reviewed tree**. It identifies exactly
what is staged right now, binary files included. The approval in step 5 is only valid for this tree.

## 2. Deterministic checks

Run `make lint typecheck test`. If anything under `.claude/hooks/` is staged, also run the gate's
tests: `python3 -m unittest discover -s .claude/hooks -p 'test_*.py'`.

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

- **VERDICT: PASS** — record the approval for the reviewed tree from step 1, but only if the
  staged content hasn't changed since then (replace `<TREE>` with that ID):

  ```bash
  [ "$(git write-tree)" = "<TREE>" ] && echo "<TREE>" > "$(git rev-parse --git-dir)/claude-review-ok"
  ```

  If the IDs differ, something was re-staged during the review. Don't write the marker; run this
  skill again from step 1. Otherwise, tell the user the commit gate is open for this staged set.
  Any change to what's staged invalidates it, and the gate clears the approval after each commit.
- **VERDICT: BLOCK** — don't write the marker. Offer to fix the MUST-FIX items. After fixing and
  re-staging, run this skill again from step 1.

## 6. Don't commit

This skill never commits. Committing is up to the user, or to whatever task asked for the review.
Stage files and commit in **separate** commands. The gate rejects commits that are combined with
staging commands (`add`, `rm`, `mv`, `restore`, ...) or that commit anything besides the index
(`-a`, `-i`, `-o`, path arguments), because those wouldn't match what was reviewed.
