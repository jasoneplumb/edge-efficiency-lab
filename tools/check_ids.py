#!/usr/bin/env python3
"""Check the lab's numbered IDs, and name the next free one (issue #106, D56).

Three kinds of ID are defined in one place each and cited everywhere:

    D<n>       a `## D<n> — ` heading in docs/DECISIONS.md
    REQ-<nnn>  a line that starts `REQ-<nnn> ` in SPEC.md
    AC-<nnn>   a line that starts `AC-<nnn> ` in SPEC.md

The check fails on an ID defined twice, a number missing from 1..N, a
decision heading out of order (decisions are append-only, so their headings
run 1, 2, 3 in the file; requirements and acceptance criteria are grouped by
topic and may appear in any order), and a citation, in any tracked `.md` or
`.py` file, of an ID that is not defined. docs/DECISIONS.md is merged with
`merge=union` (.gitattributes), which turns two branches' appended `## D56`
into two headings rather than a conflict; this check is what catches that.

Emits exactly one JSON object on stdout, as tools/smoke.py does (D26):

    check_ids.py [--root DIR]      the check; exit 0 ok, 1 problems, 2 refusal
    check_ids.py --next D|REQ|AC   the next free number across the working
                                   tree, origin/<base> and every open PR's
                                   head; exit 0, or 2 with a refusal
    check_ids.py --selftest        the check must be able to fail; exit 0 iff
                                   every planted fault is found

`--next` fetches origin/<base> (default `mainline`) and the open PRs' heads,
found with `gh`; if either cannot be read it refuses rather than give a
number that may already be taken. A free number is not a reserved one: two
sessions that ask before either opens a PR get the same answer, and the
check then fails on whichever merges second.
"""

import argparse
import collections
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SELF = "tools/check_ids.py"

# Where each kind is defined, the pattern of a definition (one per line), and
# the pattern of a citation anywhere. A D citation is D plus one to three
# digits standing alone, so `D26001` (a part number) and `0xD5` are not read
# as decisions. Pin names such as D4 are read as citations; they are below
# the highest decision and so never dangle.
KINDS = {
    "D": {
        "file": "docs/DECISIONS.md",
        "define": re.compile(r"^## D(\d+) — "),
        "cite": re.compile(r"(?<![\w-])D(\d{1,3})(?!\w)"),
        "ordered": True,
        "fmt": "D{}",
    },
    "REQ": {
        "file": "SPEC.md",
        "define": re.compile(r"^REQ-(\d{3}) "),
        "cite": re.compile(r"(?<![\w-])REQ-(\d{3})(?!\w)"),
        "ordered": False,
        "fmt": "REQ-{:03d}",
    },
    "AC": {
        "file": "SPEC.md",
        "define": re.compile(r"^AC-(\d{3}) "),
        "cite": re.compile(r"(?<![\w-])AC-(\d{3})(?!\w)"),
        "ordered": False,
        "fmt": "AC-{:03d}",
    },
}
SCANNED_SUFFIXES = (".md", ".py")


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def definitions(kind, text):
    """[(number, line_no)] for every definition of `kind` in `text`, in order."""
    pattern = KINDS[kind]["define"]
    found = []
    for line_no, line in enumerate(text.splitlines(), 1):
        m = pattern.match(line)
        if m:
            found.append((int(m.group(1)), line_no))
    return found


def check(files):
    """Check every kind across `files`, a {relative path: text} mapping.

    Returns (counts, problems). The defining files must be present; a tree
    without them is refused, not passed.
    """
    problems = []
    counts = {}
    defined = {}
    for kind, spec in KINDS.items():
        if spec["file"] not in files:
            raise Refusal({"error": "file-missing", "file": spec["file"]})
        fmt = spec["fmt"].format
        found = definitions(kind, files[spec["file"]])
        numbers = [n for n, _ in found]
        counts[kind] = len(set(numbers))
        defined[kind] = set(numbers)

        lines = collections.defaultdict(list)
        for n, line_no in found:
            lines[n].append("{}:{}".format(spec["file"], line_no))
        for n in sorted(lines):
            if len(lines[n]) > 1:
                problems.append({"kind": kind, "problem": "duplicate",
                                 "id": fmt(n), "where": lines[n]})
        missing = sorted(set(range(1, max(numbers, default=0) + 1)) - set(numbers))
        if missing:
            problems.append({"kind": kind, "problem": "missing",
                             "ids": [fmt(n) for n in missing]})
        if spec["ordered"]:
            previous = 0
            for n, line_no in found:
                if n < previous:
                    problems.append({
                        "kind": kind, "problem": "out-of-order", "id": fmt(n),
                        "after": fmt(previous),
                        "where": "{}:{}".format(spec["file"], line_no)})
                previous = max(previous, n)

    dangling = collections.OrderedDict()
    for path in sorted(files):
        if path == SELF or not path.endswith(SCANNED_SUFFIXES):
            continue
        for line_no, line in enumerate(files[path].splitlines(), 1):
            for kind, spec in KINDS.items():
                for m in spec["cite"].finditer(line):
                    n = int(m.group(1))
                    if n not in defined[kind]:
                        key = (kind, n)
                        dangling.setdefault(key, []).append(
                            "{}:{}".format(path, line_no))
    for (kind, n), where in dangling.items():
        problems.append({"kind": kind, "problem": "dangling",
                         "id": KINDS[kind]["fmt"].format(n), "where": where})
    return counts, problems


def run(cmd, cwd):
    """(returncode, stdout) of `cmd`; stderr is discarded, never printed."""
    try:
        p = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True)
    except OSError as exc:
        return 127, str(exc)
    return p.returncode, p.stdout


def tracked_files(root, runner=run):
    rc, out = runner(["git", "ls-files", "-z"], root)
    if rc != 0:
        raise Refusal({"error": "git-unavailable", "detail": "git ls-files failed",
                       "root": str(root)})
    definers = {spec["file"] for spec in KINDS.values()}
    files = {}
    for rel in out.split("\0"):
        if not rel:
            continue
        if not (rel in definers or rel.endswith(SCANNED_SUFFIXES)):
            continue
        path = pathlib.Path(root) / rel
        if not path.is_file():  # deleted in the working tree, not yet staged
            continue
        files[rel] = path.read_text(encoding="utf-8", errors="replace")
    return files


def next_free(kind, root, base="mainline", runner=run):
    """The next free number of `kind` across the working tree, origin/<base>
    and the head of every open PR, with the highest number each one holds."""
    spec = KINDS[kind]
    rc, out = runner(["gh", "pr", "list", "--state", "open", "--limit", "500",
                      "--json", "number,headRefOid"], root)
    try:
        prs = json.loads(out) if rc == 0 else None
    except ValueError:
        prs = None
    if prs is None:
        raise Refusal({"error": "open-prs-unavailable",
                       "detail": "gh pr list failed; a number taken by an open PR "
                                 "could not be seen"})
    refspecs = ["+refs/heads/{0}:refs/remotes/origin/{0}".format(base)]
    refspecs += ["refs/pull/{}/head".format(pr["number"]) for pr in prs]
    rc, _ = runner(["git", "fetch", "--quiet", "origin"] + refspecs, root)
    if rc != 0:
        raise Refusal({"error": "fetch-failed",
                       "detail": "git fetch of origin/{} and the open PR heads "
                                 "failed".format(base)})

    sources = []
    worktree = pathlib.Path(root) / spec["file"]
    if not worktree.is_file():
        raise Refusal({"error": "file-missing", "file": spec["file"]})
    sources.append(("worktree", worktree.read_text(encoding="utf-8")))
    revisions = [("origin/" + base, "origin/" + base)]
    revisions += [("pr#{}".format(pr["number"]), pr["headRefOid"]) for pr in prs]
    for name, rev in revisions:
        rc, text = runner(["git", "show", "{}:{}".format(rev, spec["file"])], root)
        if rc != 0:
            if name.startswith("pr#"):
                continue  # a PR whose head has no such file holds no number
            raise Refusal({"error": "revision-unreadable", "revision": rev,
                           "file": spec["file"]})
        sources.append((name, text))

    held = []
    for name, text in sources:
        numbers = [n for n, _ in definitions(kind, text)]
        held.append({"source": name, "max": max(numbers, default=0)})
    number = max(h["max"] for h in held) + 1
    return {"kind": kind, "next": spec["fmt"].format(number), "number": number,
            "sources": held}


# --- self-test ---------------------------------------------------------------

GOOD = {
    "docs/DECISIONS.md": "# Decisions\n\n## D1 — one (2026-01-01)\n\n"
                         "## D2 — two (2026-01-02)\n\nAfter D1.\n",
    "SPEC.md": "REQ-001 First.\nREQ-003 Third, grouped early.\nREQ-002 Second.\n"
               "AC-001 Accepts REQ-001.\nAC-002 Accepts REQ-003.\n",
    "CLAUDE.md": "See D2, REQ-002 and AC-002. A part D26001 and 0xD5 are not IDs.\n",
    "tools/x.py": "# the D2 pin\n",
    "fixture.csv": "D99,REQ-099\n",  # not scanned: neither .md nor .py
}


def _with(path, text):
    files = dict(GOOD)
    files[path] = text
    return files


def _union_merge(base, ours, theirs):
    """What `merge=union` makes of two branches, through git itself."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            paths.append(path)
        rc, _ = run(["git", "merge-file", "--union"] + paths, tmp)
        if rc != 0:  # with --union, anything but 0 is git failing
            return None
        with open(paths[0], encoding="utf-8") as f:
            return f.read()


class FakeRunner:
    """Answers gh and git as a repository with one open PR would."""

    def __init__(self, gh_rc=0, fetch_rc=0, mainline="", pr_head=None):
        self.gh_rc, self.fetch_rc = gh_rc, fetch_rc
        self.mainline, self.pr_head = mainline, pr_head

    def __call__(self, cmd, cwd):
        if cmd[:3] == ["gh", "pr", "list"]:
            return self.gh_rc, json.dumps([{"number": 7, "headRefOid": "abc123"}])
        if cmd[:2] == ["git", "fetch"]:
            return self.fetch_rc, ""
        if cmd[:2] == ["git", "show"]:
            rev = cmd[2].split(":", 1)[0]
            if rev == "origin/mainline":
                return 0, self.mainline
            if rev == "abc123" and self.pr_head is not None:
                return 0, self.pr_head
            return 128, ""
        return 127, ""


def selftest():
    detail = []

    def expect(name, files, want):
        """`want` is a list of (kind, problem, id-or-None); [] means clean."""
        try:
            _, problems = check(files)
        except Refusal as exc:
            got = [("refusal", exc.payload["error"], None)]
        else:
            got = [(p["kind"], p["problem"], p.get("id")) for p in problems]
        ok = sorted(got, key=str) == sorted(want, key=str)
        detail.append({"case": name, "ok": ok, "got": got})

    decisions = GOOD["docs/DECISIONS.md"]
    expect("clean", dict(GOOD), [])
    expect("duplicate-decision",
           _with("docs/DECISIONS.md", decisions + "\n## D2 — again (2026-01-03)\n"),
           [("D", "duplicate", "D2")])
    expect("gap-in-decisions",
           _with("docs/DECISIONS.md", decisions + "\n## D4 — four (2026-01-04)\n"),
           [("D", "missing", None)])
    expect("decisions-out-of-order",
           _with("docs/DECISIONS.md", "## D2 — two (x)\n\n## D1 — one (x)\n"),
           [("D", "out-of-order", "D1")])
    expect("dangling-decision", _with("README.md", "Per D3.\n"),
           [("D", "dangling", "D3")])
    expect("duplicate-requirement",
           _with("SPEC.md", GOOD["SPEC.md"] + "REQ-002 Second, again.\n"),
           [("REQ", "duplicate", "REQ-002")])
    expect("gap-in-requirements",
           _with("SPEC.md", GOOD["SPEC.md"] + "REQ-005 Fifth.\n"),
           [("REQ", "missing", None)])
    expect("dangling-requirement", _with("tools/y.py", "# REQ-004\n"),
           [("REQ", "dangling", "REQ-004")])
    expect("dangling-criterion", _with("CHANGELOG.md", "AC-009 met.\n"),
           [("AC", "dangling", "AC-009")])
    expect("missing-decisions-file",
           {k: v for k, v in GOOD.items() if k != "docs/DECISIONS.md"},
           [("refusal", "file-missing", None)])

    # The reason for this tool: two branches that each append the next
    # decision, merged as .gitattributes merges DECISIONS.md, leave two
    # headings of one number and no conflict.
    merged = _union_merge(decisions,
                          decisions + "\n## D3 — ours (2026-01-03)\n",
                          decisions + "\n## D3 — theirs (2026-01-03)\n")
    if merged is None:
        detail.append({"case": "union-merge", "ok": False, "got": "git merge-file failed"})
    else:
        expect("union-merge", _with("docs/DECISIONS.md", merged),
               [("D", "duplicate", "D3")])

    # --next: the highest number wherever it is held, and a refusal when the
    # open PRs or the base cannot be read.
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / "docs").mkdir()
        (pathlib.Path(tmp) / "docs" / "DECISIONS.md").write_text(decisions, encoding="utf-8")
        cases = [
            ("next-from-pr-head",
             FakeRunner(mainline=decisions + "## D3 — m (x)\n",
                        pr_head=decisions + "## D3 — m (x)\n## D4 — p (x)\n"), "D5"),
            ("next-from-mainline",
             FakeRunner(mainline=decisions + "## D3 — m (x)\n"), "D4"),
            ("next-gh-fails", FakeRunner(gh_rc=1), "open-prs-unavailable"),
            ("next-fetch-fails", FakeRunner(fetch_rc=1), "fetch-failed"),
        ]
        for name, runner, want in cases:
            try:
                got = next_free("D", tmp, runner=runner)["next"]
            except Refusal as exc:
                got = exc.payload["error"]
            detail.append({"case": name, "ok": got == want, "got": got})

    ok = all(d["ok"] for d in detail)
    return {"selftest": "pass" if ok else "fail", "detail": detail}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--next", choices=sorted(KINDS), dest="next_kind")
    ap.add_argument("--base", default="mainline")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.selftest:
            result = selftest()
            status = 0 if result["selftest"] == "pass" else 1
        elif args.next_kind:
            result = next_free(args.next_kind, args.root, args.base)
            status = 0
        else:
            counts, problems = check(tracked_files(args.root))
            result = {"check": "ids", "ok": not problems, "counts": counts,
                      "problems": problems}
            status = 0 if not problems else 1
    except Refusal as exc:
        result, status = exc.payload, 2
    print(json.dumps(result))
    return status


if __name__ == "__main__":
    sys.exit(main())
