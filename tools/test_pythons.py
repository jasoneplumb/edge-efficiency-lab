#!/usr/bin/env python3
"""Run the UNO Q test suite under each Python of a fixed table (issue #108).

One JSON line per interpreter on stdout, then exit 0 when every interpreter
present passed and 1 otherwise. An interpreter that is not installed is a
`missing` line, not a failure: the table names the bench host's Pythons, and
another machine may lack some of them.

A hung run is bounded without GNU `timeout`, which macOS lacks: the child
arms `faulthandler.dump_traceback_later(..., exit=True)`, so a hang ends with
the stack of every thread on stderr (issue #59 was a hang on 3.9.6). The
parent also passes a timeout to `subprocess.run`, a little longer, in case
the child's interpreter is stuck where faulthandler cannot fire.

The child's own output goes to stderr only when its run did not pass, so
stdout stays one line per interpreter. Runs on Python 3.9: no syntax or
library newer than that.

    python3 tools/test_pythons.py                 # the table below
    python3 tools/test_pythons.py --python /path/to/python3 [--python ...]
    python3 tools/test_pythons.py --selftest      # proves each result can occur
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

# The bench host's interpreters, by absolute path so a PATH entry or a pyenv
# shim cannot change what a line means. 3.9.6 is macOS's own; 3.13 is the
# board's (Debian 13). Override with --python, or PYTHONS= through make.
TABLE = (
    "/usr/bin/python3",
    "/usr/local/bin/python3.11",
    "/usr/local/bin/python3.12",
    "/usr/local/bin/python3.13",
    "/usr/local/bin/python3.14",
    "/usr/local/bin/python3.15",
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITE = os.path.join(ROOT, "targets", "uno-q", "tests")
DEFAULT_TIMEOUT_S = 600
GRACE_S = 30

# Run in the child. Arms the faulthandler, then discovers and runs the suite
# exactly as CI does (`python3 -m unittest discover -s DIR`).
CHILD = (
    "import faulthandler, sys, unittest\n"
    "faulthandler.dump_traceback_later(float(sys.argv[1]), exit=True)\n"
    "unittest.main(module=None, argv=['unittest', 'discover', '-s', sys.argv[2]])\n"
)

RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
# faulthandler's header when the limit fires, e.g. "Timeout (0:10:00)!". Not
# anchored at the start of a line: unittest's progress dots precede it.
TIMED_OUT = re.compile(r"Timeout \(\d+:\d\d:\d\d(\.\d+)?\)!$", re.MULTILINE)


def version_of(python):
    try:
        out = subprocess.run(
            [python, "-c", "import platform; print(platform.python_version())"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace").strip() or None


def run_one(python, suite, timeout_s):
    """One interpreter's line, and the child's output when it did not pass."""
    line = {"python": python, "version": None, "result": None,
            "tests": None, "seconds": None}
    if not (os.path.isfile(python) and os.access(python, os.X_OK)):
        line["result"] = "missing"
        return line, ""
    line["version"] = version_of(python)
    if line["version"] is None:
        line["result"] = "not-runnable"
        return line, ""
    start = time.monotonic()
    try:
        out = subprocess.run(
            [python, "-c", CHILD, str(timeout_s), suite],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=timeout_s + GRACE_S,
        )
        text = out.stdout.decode("utf-8", "replace")
        code = out.returncode
    except subprocess.TimeoutExpired as exc:
        text = (exc.output or b"").decode("utf-8", "replace")
        code = None
    line["seconds"] = round(time.monotonic() - start, 1)
    ran = RAN.findall(text)
    line["tests"] = int(ran[-1]) if ran else None
    if code is None or TIMED_OUT.search(text):
        line["result"] = "timeout"
    elif code == 0 and line["tests"]:
        line["result"] = "pass"
    else:
        # unittest exits 5 when it found no tests; that is not a pass.
        line["result"] = "fail"
    return line, ("" if line["result"] == "pass" else text)


def run(pythons, suite, timeout_s, out=sys.stdout, err=sys.stderr):
    ok = True
    for python in pythons:
        line, text = run_one(python, suite, timeout_s)
        if text:
            err.write("--- %s (%s) ---\n%s\n" % (python, line["result"], text))
            err.flush()
        out.write(json.dumps(line, sort_keys=True) + "\n")
        out.flush()
        if line["result"] not in ("pass", "missing"):
            ok = False
    return ok


# name: (the planted test file, or None for no tests; the result it must give)
SELFTEST_CASES = {
    "pass": ("import unittest\nclass T(unittest.TestCase):\n"
            "    def test_ok(self):\n        pass\n", "pass"),
    "fail": ("import unittest\nclass T(unittest.TestCase):\n"
            "    def test_bad(self):\n        self.fail('planted')\n", "fail"),
    # A test passes first, so the header follows a progress dot, as it did in
    # the real suite's hang.
    "timeout": ("import time, unittest\nclass T(unittest.TestCase):\n"
               "    def test_a_ok(self):\n        pass\n"
               "    def test_b_hangs(self):\n        time.sleep(3600)\n",
                "timeout"),
    "empty": (None, "fail"),  # a directory with no tests: must not pass
}


def selftest():
    """Each result the driver reports, planted, and the exit it must give."""
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, (source, expected) in SELFTEST_CASES.items():
            suite = os.path.join(tmp, name)
            os.mkdir(suite)
            if source is not None:
                with open(os.path.join(suite, "test_planted.py"), "w") as f:
                    f.write(source)
            line, _ = run_one(sys.executable, suite, 2)
            if line["result"] != expected:
                problems.append("%s: got %s" % (name, line["result"]))
        line, _ = run_one(os.path.join(tmp, "no-such-python"), tmp, 2)
        if line["result"] != "missing":
            problems.append("missing: got %s" % line["result"])
        # The exit status: a missing interpreter alone passes, a failure does not.
        sink = open(os.devnull, "w")
        try:
            if not run([os.path.join(tmp, "absent")], tmp, 2, sink, sink):
                problems.append("run: a missing interpreter failed the run")
            if run([sys.executable], os.path.join(tmp, "fail"), 2, sink, sink):
                problems.append("run: a failing interpreter passed the run")
        finally:
            sink.close()
    verdict = {"selftest": "pass" if not problems else "fail",
               "problems": problems}
    print(json.dumps(verdict, sort_keys=True))
    return not problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--python", action="append", metavar="PATH",
                        help="an interpreter to run (repeatable); "
                             "default: the fixed table")
    parser.add_argument("--timeout-s", type=int, default=DEFAULT_TIMEOUT_S,
                        help="per-interpreter limit (default %(default)s)")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.timeout_s < 1:
        parser.error("--timeout-s must be at least 1")
    if args.selftest:
        return 0 if selftest() else 1
    pythons = args.python or list(TABLE)
    return 0 if run(pythons, SUITE, args.timeout_s) else 1


if __name__ == "__main__":
    sys.exit(main())
