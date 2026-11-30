#!/usr/bin/env python3
"""Count the UNO Q tests, and keep test counts out of the record (issue #109, D57).

A count of tests written into docs/VALIDATION.md is true of one tree and goes
stale on the next rebase that brings a sibling's tests in; sessions kept
editing it after each rebase, and each edit cost a review and a CI cycle.
From the section headed MARKER on, an entry records what passed and on which
commit, not how many tests there were. When a count is wanted, this prints it
for the tree it runs in.

Emits exactly one JSON object on stdout, as tools/smoke.py does (D26):

    testcount.py [--suite DIR]     {"total": N, "per_file": {"test_x.py": n}}
                                   exit 0, or 2 with a refusal when a test
                                   file cannot be loaded
    testcount.py --check FILE      a test count in FILE after MARKER is a
                                   problem; exit 0 ok, 1 problems, 2 refusal
    testcount.py --selftest        the count and the check must be able to
                                   fail; exit 0 iff every planted fault is found

The count discovers the suite as `python3 -m unittest discover -s DIR` does,
so it imports each test file and runs none of them. Runs on Python 3.9.
"""

import argparse
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITE = os.path.join(ROOT, "targets", "uno-q", "tests")
MARKER = "## Test counts in this record (issue #109)"

# A number of tests: "749 tests", "1,024 tests", "1 test". A count of new or
# changed tests ("21 of them new") is not matched, nor is a number spelled out.
COUNT = re.compile(r"(?<![\w.])\d[\d,]* tests?\b")


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def count(suite_dir):
    """{"total", "per_file"} for the suite under `suite_dir`, or a Refusal."""
    if not os.path.isdir(suite_dir):
        raise Refusal({"error": "suite-not-found", "suite": suite_dir})
    loader = unittest.TestLoader()
    # discover() puts the suite's directory on sys.path; keep the caller's.
    saved = list(sys.path)
    try:
        tests = list(flatten(loader.discover(suite_dir)))
    finally:
        sys.path[:] = saved
    if loader.errors:
        # A file that fails to import is a _FailedTest, and would count as one.
        failed = sorted(t.id().rsplit(".", 1)[-1] for t in tests
                        if t.id().startswith("unittest.loader._FailedTest"))
        raise Refusal({"error": "load-failed", "suite": suite_dir,
                       "modules": failed})
    per_file = {}
    for test in tests:
        name = test.id().split(".", 1)[0] + ".py"
        per_file[name] = per_file.get(name, 0) + 1
    return {"total": len(tests), "per_file": dict(sorted(per_file.items()))}


def check(path):
    """Problems: each line after MARKER that states a number of tests."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError as exc:
        raise Refusal({"error": "file-unreadable", "file": path,
                       "detail": str(exc)})
    starts = [i for i, line in enumerate(lines) if line == MARKER]
    if len(starts) != 1:
        raise Refusal({"error": "marker-not-found" if not starts
                       else "marker-repeated", "file": path, "marker": MARKER,
                       "found": len(starts)})
    problems = []
    for i in range(starts[0] + 1, len(lines)):
        for match in COUNT.finditer(lines[i]):
            problems.append({"line": i + 1, "text": match.group(0)})
    return problems


def run_check(path):
    problems = check(path)
    result = {"check": "testcount-prose", "file": path, "ok": not problems,
              "problems": problems}
    if problems:
        result["hint"] = ("record 'PASS on <commit>' instead; "
                          "`make testcount` prints the count")
    return result, 0 if not problems else 1


GOOD = (
    "import unittest\n"
    "class A(unittest.TestCase):\n"
    "    def test_a(self): pass\n"
    "    def test_b(self): pass\n"
    "class B(unittest.TestCase):\n"
    "    def test_c(self): pass\n"
)
ONE = (
    "import unittest\n"
    "class C(unittest.TestCase):\n"
    "    def test_d(self): pass\n"
)
BROKEN = "import no_such_module_for_testcount\n"


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def refusal(fn, *args):
    """The payload of the Refusal `fn(*args)` raises, or None if it returns."""
    try:
        fn(*args)
    except Refusal as exc:
        return exc.payload
    return None


def selftest():
    """Each planted case must give its expected result."""
    cases = {}
    with tempfile.TemporaryDirectory() as tmp:
        suite = os.path.join(tmp, "suite")
        os.mkdir(suite)
        write(os.path.join(suite, "test_good.py"), GOOD)
        write(os.path.join(suite, "test_one.py"), ONE)
        write(os.path.join(suite, "helper.py"), BROKEN)  # not a test file
        cases["count"] = count(suite) == {
            "total": 4, "per_file": {"test_good.py": 3, "test_one.py": 1}}

        write(os.path.join(suite, "test_broken.py"), BROKEN)
        cases["load-failed"] = refusal(count, suite) == {
            "error": "load-failed", "suite": suite, "modules": ["test_broken"]}

        payload = refusal(count, os.path.join(tmp, "absent"))
        cases["suite-not-found"] = (payload or {}).get("error") == "suite-not-found"

        doc = os.path.join(tmp, "VALIDATION.md")
        before = "# Record\n\n- 749 tests, before the marker.\n\n"

        def problems_of(after):
            write(doc, before + MARKER + "\n\n" + after)
            return check(doc)

        cases["clean-after-marker"] = problems_of(
            "- **PASS** on `abc1234`, 21 of them new; two tests changed.\n"
            "- Section 3.10 tests nothing; 12 testers.\n") == []
        cases["count-after-marker"] = problems_of(
            "- **PASS**, 749 tests.\n- 1,024 tests and 1 test.\n") == [
            {"line": 7, "text": "749 tests"},
            {"line": 8, "text": "1,024 tests"},
            {"line": 8, "text": "1 test"}]

        for name, text in (("marker-not-found", before),
                           ("marker-repeated",
                            before + MARKER + "\n" + MARKER + "\n")):
            write(doc, text)
            cases[name] = (refusal(check, doc) or {}).get("error") == name

    failed = sorted(name for name, ok in cases.items() if not ok)
    return {"selftest": "fail" if failed else "pass",
            "cases": sorted(cases), "failed": failed}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--suite", default=SUITE)
    ap.add_argument("--check", metavar="FILE")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.selftest:
            result = selftest()
            status = 0 if result["selftest"] == "pass" else 1
        elif args.check:
            result, status = run_check(args.check)
        else:
            result, status = count(args.suite), 0
    except Refusal as exc:
        result, status = exc.payload, 2
    print(json.dumps(result))
    return status


if __name__ == "__main__":
    sys.exit(main())
