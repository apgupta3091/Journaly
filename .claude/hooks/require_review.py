"""Claude Code hook: gate Claude's `git commit` on the review-commit skill.

OFF BY DEFAULT. The gate only enforces anything when Claude is started with
JOURNALY_REQUIRE_REVIEW=1. Otherwise it just clears stale approvals after commits.

PreToolUse (Bash): allow a commit only if the exact staged tree (`git write-tree`) matches the
approval marker written by the review-commit skill. Exit 2 blocks; stderr is shown to Claude.
PostToolUse (Bash): after any commit attempt, delete the marker so every commit needs its own
review.

Design rule: when in doubt, block. A false block costs a retry; a false allow defeats the gate.
Anything that looks like `git ... commit` but can't be verified as a plain commit of the reviewed
index is blocked.

Must stay compatible with macOS's system Python 3.9. Tests: test_require_review.py.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

MARKER_NAME = "claude-review-ok"

# git global options that take a separate value argument (`git -C dir commit`).
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
                       "--config-env"}
# Global options that point git at a different repo/index than the one that was reviewed.
GIT_REPO_OPTS = {"-C", "--git-dir", "--work-tree", "--namespace"}

# Subcommands that change the index. Running one in the same command as a commit means the
# staged set isn't final when this hook checks it.
INDEX_SUBCOMMANDS = {
    "add", "stage", "rm", "mv", "restore", "reset", "apply", "update-index", "checkout",
    "switch", "stash", "merge", "pull", "rebase", "cherry-pick", "revert", "am", "read-tree",
}

# `git commit` options that commit something other than the reviewed index, rewrite history,
# or skip the git pre-commit hooks.
BAD_COMMIT_LONG = {"--all", "--include", "--only", "--interactive", "--patch",
                   "--pathspec-from-file", "--amend", "--no-verify"}
BAD_COMMIT_SHORT = set("aiopn")
# Options whose value is a separate argument when no `=` is used.
COMMIT_LONG_WITH_VALUE = {
    "--message", "--file", "--author", "--date", "--template", "--reuse-message",
    "--reedit-message", "--fixup", "--squash", "--cleanup", "--trailer",
}
# Short options that take a value (attached, as in `-mmsg`, or as the next argument).
COMMIT_SHORT_WITH_VALUE = set("mFCct")

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SEPARATOR_CHARS = set(";&|()\n$")
REDIRECT_RE = re.compile(r"^[<>&|]*[<>][<>&|]*$")  # >, >>, >&, &>, >|, <, <<, <<<
SUBST_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")  # $(...) and `...` inside a token
# `git [global options] commit` anywhere in raw text: the fallback detector.
RAW_COMMIT_RE = re.compile(r"(^|[^\w-])git(\s+-\S+(\s+[^-\s]\S*)?)*\s+commit([^\w-]|$)")
HEREDOC_RE = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
QUOTED_RE = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")


class Findings:
    def __init__(self) -> None:
        self.commits = 0
        self.index_changes: List[str] = []
        self.bad_commit_args: List[str] = []
        self.other_repo: List[str] = []
        self.heredocs: List[Tuple[str, str]] = []  # (opening line, body)


def strip_heredocs(command: str, findings: Findings) -> str:
    """Remove heredoc bodies from the command and keep them for separate inspection."""
    out: List[str] = []
    pending: List[str] = []
    opening = ""
    body: List[str] = []
    for line in command.split("\n"):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
                if not pending:
                    findings.heredocs.append((opening, "\n".join(body)))
                    body = []
            else:
                body.append(line)
            continue
        out.append(line)
        quoted = [m.span() for m in QUOTED_RE.finditer(line)]
        delims = [
            m.group(2) for m in HEREDOC_RE.finditer(line)
            if not any(start <= m.start() < end for start, end in quoted)
        ]
        if delims:
            pending.extend(delims)
            opening = line
    if pending:  # unterminated heredoc: keep it so it still gets inspected
        findings.heredocs.append((opening, "\n".join(body)))
    return "\n".join(out)


def tokenize(command: str, findings: Findings) -> List[str]:
    lexer = shlex.shlex(strip_heredocs(command, findings), posix=True,
                        punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""  # bash only treats # as a comment at a word start; never drop text
    return list(lexer)


def split_segments(tokens: List[str]) -> List[List[str]]:
    segments: List[List[str]] = [[]]
    for tok in tokens:
        if set(tok) <= SEPARATOR_CHARS:
            segments.append([])
        else:
            segments[-1].append(tok)
    return [s for s in segments if s]


def check_commit_args(args: List[str], findings: Findings) -> None:
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.isdigit() and i + 1 < len(args) and REDIRECT_RE.match(args[i + 1]):
            i += 1  # file descriptor of a redirection, e.g. the 2 in `2>&1`
            continue
        if REDIRECT_RE.match(arg):
            i += 2  # redirection operator and its target
            continue
        if arg == "--":
            findings.bad_commit_args.append("pathspec after --")
            return
        if arg.startswith("--"):
            name = arg.split("=", 1)[0]
            if name in BAD_COMMIT_LONG:
                findings.bad_commit_args.append(name)
            elif name in COMMIT_LONG_WITH_VALUE and "=" not in arg:
                i += 1
        elif arg.startswith("-") and len(arg) > 1:
            for pos, ch in enumerate(arg[1:], start=1):
                if ch in BAD_COMMIT_SHORT:
                    findings.bad_commit_args.append("-" + ch)
                if ch in COMMIT_SHORT_WITH_VALUE:
                    if pos == len(arg) - 1:
                        i += 1  # value is the next argument
                    break  # rest of the cluster is the value
        else:
            findings.bad_commit_args.append("path argument '" + arg + "'")
        i += 1


def analyze_segment(seg: List[str], findings: Findings, aliases: Dict[str, str]) -> None:
    # Command substitutions inside any token: "$(git commit ...)", `git commit ...`
    for tok in seg:
        for m in SUBST_RE.finditer(tok):
            analyze(m.group(1) if m.group(1) is not None else m.group(2), findings, aliases)

    for idx, tok in enumerate(seg):
        base = os.path.basename(tok)
        if base in SHELLS:  # bash [opts] -c "script"
            k = idx + 1
            has_c = False
            while k < len(seg) and seg[k].startswith("-"):
                if not seg[k].startswith("--") and "c" in seg[k][1:]:
                    has_c = True
                k += 1
            if has_c and k < len(seg):
                analyze(seg[k], findings, aliases)
            return
        if base == "eval":
            analyze(" ".join(seg[idx + 1:]), findings, aliases)
            return
        if base != "git":
            continue

        git_env = [t for t in seg[:idx] if re.match(r"^GIT_\w*=", t)]
        repo_opts: List[str] = []
        j = idx + 1
        while j < len(seg) and seg[j].startswith("-"):
            name = seg[j].split("=", 1)[0]
            if name in GIT_REPO_OPTS:
                repo_opts.append(name)
            j += 2 if seg[j] in GIT_OPTS_WITH_VALUE else 1
        if j >= len(seg):
            return
        sub = seg[j]
        if sub == "commit":
            findings.commits += 1
            findings.other_repo.extend(git_env + repo_opts)
            check_commit_args(seg[j + 1:], findings)
        elif sub in aliases and re.search(r"\bcommit\b", aliases[sub]):
            findings.commits += 1
            findings.bad_commit_args.append("alias 'git " + sub + "'")
        elif sub in INDEX_SUBCOMMANDS:
            findings.index_changes.append("git " + sub)
        return


def analyze(command: str, findings: Findings, aliases: Dict[str, str]) -> None:
    for seg in split_segments(tokenize(command, findings)):
        analyze_segment(seg, findings, aliases)


def decide(command: str, aliases: Dict[str, str]) -> Tuple[str, str]:
    """Classify a Bash command: ("none", "") | ("check", "") | ("block", reason).

    "check" means a plain commit of the index: allowed only if the staged tree was approved.
    """
    findings = Findings()
    try:
        analyze(command, findings, aliases)
    except ValueError:  # unbalanced quotes etc.
        if RAW_COMMIT_RE.search(command):
            return "block", "couldn't parse this command. Run the commit as a plain standalone command."
        return "none", ""

    for opening, body in findings.heredocs:
        if RAW_COMMIT_RE.search(body) and not RAW_COMMIT_RE.search(opening):
            return "block", ("a heredoc in this command contains a git commit. Run the commit as "
                             "a plain standalone command.")
    if not findings.commits:
        if RAW_COMMIT_RE.search(command):
            return "block", ("this command looks like it runs git commit in a form the gate "
                             "can't verify (subshell, backticks, nested shell, pipe). Run the "
                             "commit as a plain standalone command.")
        return "none", ""
    if findings.index_changes:
        return "block", ("this command also changes the index ("
                         + ", ".join(findings.index_changes) + "). Stage in a separate command, "
                         "run the review-commit skill, then commit.")
    if findings.other_repo:
        return "block", ("the commit targets a different repo or index ("
                         + ", ".join(findings.other_repo) + "). Commit from the project "
                         "directory with a plain git commit.")
    if findings.bad_commit_args:
        return "block", ("not allowed through the gate: " + ", ".join(findings.bad_commit_args)
                         + ". Stage what you want, review it, then run a plain commit (-m/-F "
                         "only). Amending, skipping hooks and aliases need the user to run them "
                         "themselves.")
    return "check", ""


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def load_aliases() -> Dict[str, str]:
    try:
        out = git("config", "--get-regexp", r"^alias\.")
    except (subprocess.CalledProcessError, OSError):
        return {}  # no aliases configured (exit 1) or not a repo
    aliases: Dict[str, str] = {}
    for line in out.splitlines():
        name, _, value = line.partition(" ")
        aliases[name[len("alias."):]] = value
    return aliases


def gate_enabled() -> bool:
    return os.environ.get("JOURNALY_REQUIRE_REVIEW") == "1"


def block(message: str) -> None:
    print("Commit blocked: " + message, file=sys.stderr)
    sys.exit(2)


def run(raw: str) -> None:
    data = json.loads(raw)
    command = (data.get("tool_input") or {}).get("command") or ""
    event = data.get("hook_event_name", "PreToolUse")
    if "git" not in command:
        return

    os.chdir(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    kind, reason = decide(command, load_aliases())
    if kind == "none":
        return

    marker = os.path.join(git("rev-parse", "--git-dir"), MARKER_NAME)
    if event == "PostToolUse":
        if os.path.exists(marker):
            os.remove(marker)
        return

    if not gate_enabled():
        return
    if kind == "block":
        block(reason)

    try:
        tree = git("write-tree")
    except subprocess.CalledProcessError:
        block("couldn't read the index (unresolved conflicts?).")
    approved = ""
    if os.path.exists(marker):
        with open(marker) as fh:
            approved = fh.read().strip()
    if approved != tree:
        block("the staged changes haven't passed review (or changed since). Ask the user to "
              "run /review-commit, fix any MUST-FIX findings, then retry the commit.")


def main() -> None:
    raw = sys.stdin.read()
    try:
        run(raw)
    except SystemExit:
        raise
    except Exception as exc:  # fail closed for anything that might be a commit
        if gate_enabled() and "PostToolUse" not in raw and "git" in raw and "commit" in raw:
            block("the review gate hit an error (" + type(exc).__name__ + ": " + str(exc) + ").")
        print("review gate error: " + repr(exc), file=sys.stderr)


if __name__ == "__main__":
    main()
