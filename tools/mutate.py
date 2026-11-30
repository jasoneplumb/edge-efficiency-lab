#!/usr/bin/env python3
"""Show that tests can fail: single mutations in a copy of the tree (issue #107, D58).

D5 asks that a new test be shown able to fail before its pass is trusted.
Sessions did that with throwaway scripts that edited the working tree and put
it back from a backup, and some left a mutation behind. This tool never
writes to the tree it is given: it copies it to a temporary directory and
mutates the copy, one mutation at a time.

The spec is a JSON list of mutations, each an object with four strings:

    [{"file": "targets/uno-q/host/cycle.py",   path relative to --root
      "old": "if late_s > 0.1:",               must occur exactly once
      "new": "if False:",                      replaces it
      "label": "late pulse never refused"}]    unique within the spec

Emits JSON on stdout, one object per line:

    mutate.py --spec FILE [-k PATTERN]...   one line per mutation, in spec
        [--cmd CMD] [--root DIR]            order, {"label", "file",
        [--timeout-s S]                     "result": "killed"|"survived",
                                            "exit", "seconds"}, then one
                                            {"summary": ...} line with a
                                            `record` sentence for
                                            docs/VALIDATION.md; exit 0 when
                                            every mutation is killed, 1 when
                                            one survives, 2 with one refusal
                                            object (after the lines of the
                                            mutations already run, only if
                                            the copy fails mid-run)
    mutate.py --selftest                    the tool must be able to say
                                            killed, survived and refuse;
                                            exit 0 iff every planted case
                                            gives its result

The command (default `python3 -m unittest discover -s targets/uno-q/tests`,
with each -k passed to unittest) runs in the copy's root, with no shell. A
mutation is killed when it exits non-zero or does not end inside --timeout-s.
Before any mutation the command runs once on the unmutated copy and must
pass, or the run is refused: a mutation cannot be killed by a suite that
already fails. Every `old` is checked before anything is copied or run, so a
stale spec is refused at once.

The copy leaves out `.git`, `clones/`, `node_modules/`, `logs/`, `.claude/`
and every `__pycache__/`, and the command runs with PYTHONDONTWRITEBYTECODE
set: a mutation of the same length made in the same second as the run before
it would otherwise be hidden by that run's cached bytecode. A command that
needs git (`tools/check_ids.py`, for one) does not work in the copy.

Runs on Python 3.9.
"""

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CMD = ["python3", "-m", "unittest", "discover", "-s",
               os.path.join("targets", "uno-q", "tests")]
KEYS = ("file", "old", "new", "label")
TOP_LEVEL_SKIP = {".git", "clones", "node_modules", "logs", ".claude"}
TAIL = 2000  # characters of a failing baseline's output kept in the refusal


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def load_spec(path):
    """The spec's mutations, checked for shape, or a Refusal."""
    try:
        with open(path, encoding="utf-8") as fh:
            spec = json.load(fh)
    except OSError as exc:
        raise Refusal({"error": "spec-unreadable", "spec": path,
                       "detail": str(exc)})
    except ValueError as exc:
        raise Refusal({"error": "spec-invalid", "spec": path,
                       "detail": "not JSON: {}".format(exc)})
    return check_shape(spec, path)


def check_shape(spec, path):
    def invalid(detail, index=None):
        payload = {"error": "spec-invalid", "spec": path, "detail": detail}
        if index is not None:
            payload["index"] = index
        return Refusal(payload)

    if not isinstance(spec, list) or not spec:
        raise invalid("the spec must be a non-empty JSON list")
    labels = set()
    for i, mut in enumerate(spec):
        if not isinstance(mut, dict) or set(mut) != set(KEYS):
            raise invalid("each mutation is an object with exactly the keys "
                          + ", ".join(KEYS), i)
        if not all(isinstance(mut[k], str) for k in KEYS):
            raise invalid("every value is a string", i)
        if not mut["old"]:
            raise invalid("`old` is empty", i)
        if mut["old"] == mut["new"]:
            raise invalid("`new` equals `old`", i)
        if mut["label"] in labels:
            raise invalid("label repeated: " + mut["label"], i)
        labels.add(mut["label"])
    return spec


def resolve(root, rel):
    """The absolute path of `rel` under `root`, refused if it leaves it."""
    real_root = os.path.realpath(root)
    path = os.path.realpath(os.path.join(real_root, rel))
    if os.path.isabs(rel) or os.path.commonpath([real_root, path]) != real_root:
        raise Refusal({"error": "file-outside-root", "file": rel,
                       "root": root})
    return path


def check_matches(root, spec):
    """Each `old` must occur exactly once in its file, read from `root`."""
    real_root = os.path.realpath(root)
    for mut in spec:
        path = resolve(root, mut["file"])
        parts = os.path.relpath(path, real_root).split(os.sep)
        if parts[0] in TOP_LEVEL_SKIP or "__pycache__" in parts:
            # The copy leaves it out, so the mutation would have no file.
            raise Refusal({"error": "file-not-copied", "file": mut["file"],
                           "label": mut["label"]})
        try:
            with open(path, "rb") as fh:
                text = fh.read()
        except OSError as exc:
            raise Refusal({"error": "file-unreadable", "file": mut["file"],
                           "label": mut["label"], "detail": str(exc)})
        found = text.count(mut["old"].encode("utf-8"))
        if found != 1:
            raise Refusal({"error": "old-not-unique" if found
                           else "old-not-found", "file": mut["file"],
                           "label": mut["label"], "found": found})


def skipper(root):
    """copytree's ignore: bytecode caches anywhere, bulky dirs at the top."""
    top = os.path.realpath(root)

    def skip(directory, names):
        skipped = {n for n in names if n == "__pycache__"}
        if os.path.realpath(directory) == top:
            skipped |= TOP_LEVEL_SKIP & set(names)
        return skipped
    return skip


def run(cmd, cwd, timeout_s):
    """(exit status or None on timeout, seconds, output) of `cmd` in `cwd`."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
    try:
        # Its own process group, so a timeout ends the children it started
        # too (`make`, a shell): one left holding the pipe would hang us.
        proc = subprocess.Popen(cmd, cwd=cwd, env=env,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,
                                start_new_session=True)
    except OSError as exc:
        raise Refusal({"error": "command-not-started", "cmd": cmd,
                       "detail": str(exc)})
    try:
        out, _ = proc.communicate(timeout=timeout_s)
        status = proc.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # The group ended between the timeout and the kill (macOS says
            # EPERM when only the unreaped leader is left): nothing to kill.
            pass
        out, _ = proc.communicate()
        status = None
    return (status, time.monotonic() - start,
            (out or b"").decode("utf-8", "replace"))


def mutate(root, spec, cmd, timeout_s, emit):
    """Run every mutation in a copy of `root`; emit each result; the summary.

    The record names `cmd` as run, with the interpreter's path in it."""
    check_matches(root, spec)
    try:
        results, baseline_s = run_in_copy(root, spec, cmd, timeout_s, emit)
    except (OSError, shutil.Error) as exc:
        # Copying, writing a mutation or undoing it, or removing the copy.
        raise Refusal({"error": "copy-failed", "detail": str(exc)})

    survived = [r["label"] for r in results if r["result"] == "survived"]
    killed = len(results) - len(survived)
    record = ("{} of {} single mutations killed, one at a time in a copy of "
              "the tree, by `{}` (`tools/mutate.py`)").format(
                  killed, len(results), shlex.join(cmd))
    if survived:
        record += "; survived: " + "; ".join(survived)
    return {"summary": "pass" if not survived else "fail", "killed": killed,
            "total": len(results), "survived": survived,
            "baseline_s": baseline_s, "record": record}


def run_in_copy(root, spec, cmd, timeout_s, emit):
    """(results, baseline seconds) of the mutations, in a temporary copy."""
    with tempfile.TemporaryDirectory(prefix="mutate-") as tmp:
        copy = os.path.join(tmp, "tree")
        shutil.copytree(root, copy, ignore=skipper(root), symlinks=True)

        status, seconds, out = run(cmd, copy, timeout_s)
        if status != 0:
            raise Refusal({"error": "baseline-failed", "exit": status,
                           "seconds": round(seconds, 1), "output": out[-TAIL:]})
        baseline_s = round(seconds, 1)

        results = []
        for mut in spec:
            path = resolve(copy, mut["file"])
            with open(path, "rb") as fh:
                original = fh.read()
            mutated = original.replace(mut["old"].encode("utf-8"),
                                       mut["new"].encode("utf-8"), 1)
            try:
                with open(path, "wb") as fh:
                    fh.write(mutated)
                status, seconds, _ = run(cmd, copy, timeout_s)
            finally:
                with open(path, "wb") as fh:
                    fh.write(original)
            result = {"label": mut["label"], "file": mut["file"],
                      "result": "survived" if status == 0 else "killed",
                      "exit": status, "seconds": round(seconds, 1)}
            if status is None:
                result["timeout"] = True
            emit(result)
            results.append(result)
    return results, baseline_s


def command(args):
    """The command as given: --cmd split, or the default with each -k."""
    if args.cmd is not None:
        if args.k:
            raise Refusal({"error": "k-with-cmd",
                           "detail": "-k is passed to the default command; "
                                     "put it in --cmd instead"})
        cmd = shlex.split(args.cmd)
        if not cmd:
            raise Refusal({"error": "cmd-empty"})
    else:
        cmd = list(DEFAULT_CMD)
        for pattern in args.k or ():
            cmd += ["-k", pattern]
    return cmd


def executable(cmd):
    """`cmd` with a leading `python3` run by this interpreter."""
    if cmd[0] == "python3":
        return [sys.executable] + cmd[1:]
    return cmd


# --- self-test -------------------------------------------------------------

MODULE = "def add(a, b):\n    return a + b\n\n\ndef unused():\n    return 1\n"
TEST = (
    "import os\n"
    "import unittest\n"
    "import calc\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(calc.add(2, 3), 5)\n"
    # The copy's test reads the tree it was copied from: a mutation written
    # there instead of in the copy fails it, while the command runs.
    # Bytecode written by one run can hide the next run's mutation of the
    # same length in the same second; none may be written at all.
    "    def test_no_bytecode(self):\n"
    "        here = os.path.dirname(os.path.abspath(__file__))\n"
    "        self.assertFalse(os.path.exists(os.path.join(here, '__pycache__')))\n"
    "    def test_source_untouched(self):\n"
    "        with open({source!r}) as fh:\n"
    "            self.assertEqual(fh.read(), {module!r})\n"
)


def snapshot(root):
    """{relative path: bytes} of every file under `root`."""
    files = {}
    for here, _, names in os.walk(root):
        for name in names:
            path = os.path.join(here, name)
            with open(path, "rb") as fh:
                files[os.path.relpath(path, root)] = fh.read()
    return files


def selftest():
    """Each planted case must give its expected result."""
    cases = {}
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", "."]

    def attempt(root, spec, timeout_s=60, run_cmd=cmd):
        lines = []
        try:
            summary = mutate(root, check_shape(spec, "<selftest>"), run_cmd,
                             timeout_s, lines.append)
        except Refusal as exc:
            return lines, exc.payload
        return lines, summary

    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "tree")
        os.mkdir(root)
        with open(os.path.join(root, "calc.py"), "w") as fh:
            fh.write(MODULE)
        with open(os.path.join(root, "test_calc.py"), "w") as fh:
            fh.write(TEST.format(source=os.path.join(root, "calc.py"),
                                 module=MODULE))
        os.mkdir(os.path.join(root, "clones"))
        open(os.path.join(root, "clones", "__init__.py"), "w").close()
        with open(os.path.join(root, "clones", "test_huge.py"), "w") as fh:
            fh.write("raise SystemExit('clones/ was copied')\n")
        before = snapshot(root)

        # One killed, one survived, and one of the same length as `old`
        # (test_calc.py checks no bytecode is written that could hide it).
        lines, summary = attempt(root, [
            {"file": "calc.py", "old": "a + b", "new": "a - b",
             "label": "subtract"},
            {"file": "calc.py", "old": "return 1", "new": "return 2",
             "label": "unused"},
            {"file": "calc.py", "old": "a + b", "new": "a * b",
             "label": "same-length"}])
        results = {l["label"]: l["result"] for l in lines}
        cases["killed"] = results.get("subtract") == "killed"
        cases["survived"] = results.get("unused") == "survived"
        cases["same-length-killed"] = results.get("same-length") == "killed"
        cases["summary"] = (summary.get("killed"), summary.get("total"),
                            summary.get("survived")) == (2, 3, ["unused"])
        cases["record"] = summary.get("record", "").startswith(
            "2 of 3 single mutations killed")
        cases["clones-not-copied"] = "baseline_s" in summary
        cases["tree-untouched"] = snapshot(root) == before

        lines, payload = attempt(root, [
            {"file": "calc.py", "old": "return a + b",
             "new": "import subprocess, sys; subprocess.run([sys.executable, "
                    "'-c', 'import time; time.sleep(60)'])",
             "label": "hang"}],
            timeout_s=1)
        cases["timeout-killed"] = (len(lines) == 1
                                   and lines[0]["result"] == "killed"
                                   and lines[0].get("timeout") is True)

        for name, mut in (
                ("old-not-unique", {"file": "calc.py", "old": "return",
                                    "new": "yield", "label": "x"}),
                ("old-not-found", {"file": "calc.py", "old": "a / b",
                                   "new": "a", "label": "x"}),
                ("file-outside-root", {"file": "../calc.py", "old": "a",
                                       "new": "b", "label": "x"}),
                ("file-not-copied", {"file": "clones/test_huge.py",
                                     "old": "raise", "new": "pass",
                                     "label": "x"})):
            lines, payload = attempt(root, [mut])
            cases[name] = payload.get("error") == name and not lines

        # A stale entry after a good one: refused before anything runs.
        lines, payload = attempt(root, [
            {"file": "calc.py", "old": "a + b", "new": "a - b", "label": "a"},
            {"file": "calc.py", "old": "a / b", "new": "a", "label": "b"}])
        cases["stale-refused-first"] = (payload.get("error") == "old-not-found"
                                        and not lines)

        lines, payload = attempt(root, [
            {"file": "calc.py", "old": "a + b", "new": "a - b", "label": "a"}],
            run_cmd=[sys.executable, "-c", "raise SystemExit(3)"])
        cases["baseline-failed"] = (payload.get("error") == "baseline-failed"
                                    and payload.get("exit") == 3 and not lines)

        for name, spec in (
                ("spec-empty", []),
                ("spec-missing-key", [{"file": "calc.py", "old": "a"}]),
                ("spec-same", [{"file": "calc.py", "old": "a", "new": "a",
                                "label": "x"}]),
                ("spec-label-repeated", [
                    {"file": "calc.py", "old": "a", "new": "b", "label": "x"},
                    {"file": "calc.py", "old": "b", "new": "c",
                     "label": "x"}])):
            lines, payload = attempt(root, spec)
            cases[name] = payload.get("error") == "spec-invalid"

        locked = os.path.join(root, "locked")
        os.mkdir(locked)
        open(os.path.join(locked, "x"), "w").close()
        os.chmod(locked, 0)
        try:
            lines, payload = attempt(root, [
                {"file": "calc.py", "old": "a + b", "new": "a - b",
                 "label": "a"}])
        finally:
            os.chmod(locked, 0o755)
            shutil.rmtree(locked)
        # Root reads any directory, so there the copy succeeds.
        cases["copy-failed"] = (payload.get("error") == "copy-failed"
                                if os.geteuid() != 0 else True)

        cases["tree-untouched-after-all"] = snapshot(root) == before

    failed = sorted(name for name, ok in cases.items() if not ok)
    return {"selftest": "fail" if failed else "pass",
            "cases": sorted(cases), "failed": failed}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spec", metavar="FILE")
    ap.add_argument("-k", action="append", metavar="PATTERN",
                    help="passed to unittest; repeatable")
    ap.add_argument("--cmd", help="the command to run instead, split as a "
                                  "shell would and run with no shell")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--timeout-s", type=float, default=600.0)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    def emit(obj):
        print(json.dumps(obj), flush=True)

    try:
        if args.selftest:
            result = selftest()
            status = 0 if result["selftest"] == "pass" else 1
        elif not args.spec:
            raise Refusal({"error": "spec-missing",
                           "detail": "--spec FILE or --selftest"})
        else:
            if args.timeout_s <= 0:
                raise Refusal({"error": "timeout-invalid",
                               "timeout_s": args.timeout_s})
            spec = load_spec(args.spec)
            cmd = command(args)
            result = mutate(args.root, spec, executable(cmd), args.timeout_s,
                            emit)
            status = 0 if result["summary"] == "pass" else 1
    except Refusal as exc:
        result, status = exc.payload, 2
    emit(result)
    return status


if __name__ == "__main__":
    sys.exit(main())
