"""Tests for the commit-gate hook. Stdlib only so they run on macOS's system Python 3.9.

Run:  python3 -m unittest discover -s .claude/hooks -p 'test_*.py'
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import require_review  # noqa: E402

WRAPPER = os.path.join(HERE, "require-review.sh")
G, C = "git", "commit"  # keep literal commit commands out of this file's own shell invocations

ALLOW_PLAIN = [  # (command,) -> "check": plain commit of the index, gated on approval
    f"{G} {C} -m x",
    f"{G} {C} -m 'msg mentioning {G} add, {G} {C} -a and -a'",
    f"{G} {C} -F - <<'EOF'\nFix it's {G} add bug -a\n\n{G} {C} --amend in body\nEOF",
    f"{G} {C} -F - <<EOF\nbody\nEOF",
    f"/usr/bin/{G} {C} -m x",
    f"{G} {C} -m x 2>&1",
    f"{G} {C} -m x > /dev/null 2>/dev/null",
    f"{G} {C} -m x && {G} log --oneline -1",
    f"{G} {C} -S -m x",
]

NOT_A_COMMIT = [
    f"{G} status",
    f"{G} log --grep {C}",
    f"{G} {C}-tree abc",
    f"{G} add x",
    "ls -la",
    f"{G} log --format='%h # {C}'",
]

BLOCK = [
    f"{G} {C} -m x file.py",
    f"{G} {C} -m x -- file.py",
    f"{G} {C} -am x",
    f"{G} {C} -i -m x f",
    f"{G} {C} --only -m x f",
    f"{G} {C} --all -m x",
    f"{G} {C} --amend --no-edit",
    f"{G} {C} --no-verify -m x",
    f"{G} {C} -n -m x",
    f"{G} add . && {G} {C} -m x",
    f"{G} -C . add x; {G} {C} -m x",
    f"{G} rm x && {G} {C} -m x",
    f"{G} restore --staged x\n{G} {C} -m x",
    f"{G} -C ../other {C} -m x",
    f"{G} --git-dir=/tmp/x {C} -m x",
    f"GIT_INDEX_FILE=/tmp/idx {G} {C} -m x",
    f"bash -c \"{G} add x && {G} {C} -m y\"",
    f"bash -lc '{G} {C} -m y file.py'",
    f"bash -e -c '{G} {C} -am y'",
    f"echo $({G} {C} -am x)",
    f"out=\"$({G} {C} -am wip)\"",
    f"`{G} {C} -a -m x`",
    f"({G} {C} -am x)",
    f"bash <<'EOF'\n{G} {C} -am x\nEOF",
    f"echo '{G} {C} -a' | sh",
    f"python3 -c \"import os; os.system('{G} {C} -a')\"",
    f"curl http://x/#a && {G} {C} -a -m x",
    f"cat <<<\"word\"\n{G} {C} -am x\nword",
    f"{G} {C} -m \"unbalanced",
    f"echo '{G} {C}'",  # false positive by design: blocked rather than risk an allow
]


class DecideTest(unittest.TestCase):
    def test_plain_commits_are_checked(self) -> None:
        for cmd in ALLOW_PLAIN:
            with self.subTest(cmd=cmd):
                self.assertEqual(require_review.decide(cmd, {}), ("check", ""))

    def test_non_commits_pass(self) -> None:
        for cmd in NOT_A_COMMIT:
            with self.subTest(cmd=cmd):
                self.assertEqual(require_review.decide(cmd, {})[0], "none")

    def test_unsafe_commits_block(self) -> None:
        for cmd in BLOCK:
            with self.subTest(cmd=cmd):
                self.assertEqual(require_review.decide(cmd, {})[0], "block")

    def test_commit_alias_blocks(self) -> None:
        self.assertEqual(require_review.decide(f"{G} ci -m x", {"ci": f"{C} -v"})[0], "block")
        self.assertEqual(require_review.decide(f"{G} st", {"st": "status"})[0], "none")


class WrapperTest(unittest.TestCase):
    """End to end through require-review.sh in a throwaway repo."""

    def setUp(self) -> None:
        self.repo = tempfile.mkdtemp()
        subprocess.run([G, "init", "-q", self.repo], check=True)
        with open(os.path.join(self.repo, "f.txt"), "w") as fh:
            fh.write("hi\n")
        subprocess.run([G, "-C", self.repo, "add", "f.txt"], check=True)
        self.env = dict(os.environ, CLAUDE_PROJECT_DIR=self.repo, JOURNALY_REQUIRE_REVIEW="1")
        self.marker = os.path.join(self.repo, ".git", require_review.MARKER_NAME)

    def tearDown(self) -> None:
        shutil.rmtree(self.repo)

    def hook(self, command: str, event: str = "PreToolUse", env: dict = None) -> int:
        payload = json.dumps({"hook_event_name": event, "tool_input": {"command": command}})
        return subprocess.run([WRAPPER], input=payload, capture_output=True, text=True,
                              env=env or self.env).returncode

    def approve(self) -> None:
        tree = subprocess.run([G, "-C", self.repo, "write-tree"], capture_output=True,
                              text=True, check=True).stdout.strip()
        with open(self.marker, "w") as fh:
            fh.write(tree)

    def test_requires_approval_of_current_tree(self) -> None:
        self.assertEqual(self.hook(f"{G} {C} -m x"), 2)
        self.approve()
        self.assertEqual(self.hook(f"{G} {C} -m x"), 0)
        with open(os.path.join(self.repo, "f.txt"), "w") as fh:
            fh.write("changed\n")
        subprocess.run([G, "-C", self.repo, "add", "f.txt"], check=True)
        self.assertEqual(self.hook(f"{G} {C} -m x"), 2)

    def test_gate_is_off_by_default(self) -> None:
        env = dict(self.env)
        del env["JOURNALY_REQUIRE_REVIEW"]
        self.assertEqual(self.hook(f"{G} {C} -m x", env=env), 0)
        self.assertEqual(self.hook(f"{G} {C} -am x", env=env), 0)
        proc = subprocess.run([WRAPPER], input=f"not json {G} {C}", capture_output=True,
                              text=True, env=env)
        self.assertNotEqual(proc.returncode, 2)

    def test_post_tool_use_clears_marker_only_after_commit(self) -> None:
        self.approve()
        self.hook(f"{G} status", event="PostToolUse")
        self.assertTrue(os.path.exists(self.marker))
        self.hook(f"{G} {C} -m x", event="PostToolUse")
        self.assertFalse(os.path.exists(self.marker))

    def test_bad_input_fails_closed(self) -> None:
        proc = subprocess.run([WRAPPER], input=f"not json {G} {C}", capture_output=True,
                              text=True, env=self.env)
        self.assertEqual(proc.returncode, 2)

    def test_missing_python_fails_closed(self) -> None:
        bindir = tempfile.mkdtemp()
        try:
            for tool in ("cat", "grep", "dirname"):
                os.symlink(shutil.which(tool), os.path.join(bindir, tool))
            env = dict(self.env, PATH=bindir)
            payload = json.dumps({"tool_input": {"command": f"{G} {C} -m x"}})
            proc = subprocess.run(["/bin/bash", WRAPPER], input=payload, capture_output=True,
                                  text=True, env=env)
            self.assertEqual(proc.returncode, 2)
        finally:
            shutil.rmtree(bindir)


if __name__ == "__main__":
    unittest.main()
