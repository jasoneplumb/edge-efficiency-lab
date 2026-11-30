#!/usr/bin/env python3
"""Fail on identifying or secret text in the committed trial records (issue #110).

Trial records under targets/*/trials/ are committed as the bench wrote them.
Each session checked them for secrets by hand, with a regular expression of
its own. This is the one check, run by `make -C tools test` and so by
`make gate` and the `ci` job. It looks for:

    mac             a MAC address, six pairs of hex digits with one separator
    ssh-fingerprint an SSH key fingerprint, SHA256:... or MD5 hex pairs
    ssh-key         an SSH public key (ssh-ed25519 AAAA...) or a private key
    home-path       a macOS home directory, /Users/<name>
    sudo-password   the value of $UNOQ_SUDO, when it is set and not empty

Emits exactly one JSON object on stdout, as tools/smoke.py does (D26). A
finding names its file, line and kind, and never the text it matched.

    scan_trials.py [--root DIR]    exit 0 clean, 1 findings, 2 refusal
    scan_trials.py --selftest      each kind is planted and must be found;
                                   exit 0 iff every planted fault is found

ACCEPTED lists the findings already in the tree when this check was added,
by file, kind and count: eight home paths that cycle.py and a flasher wrote
into their records. They are kept as received rather than edited (a record
is a diff against what the bench wrote), and listed so that a new one fails.
A count that no longer matches, higher or lower, fails too, so the list
stays exact.

A regular expression over text: it shows that these forms are absent, not
that a record holds nothing private. In CI $UNOQ_SUDO is unset, so the
password is checked only where it is set; the verdict says which. Runs on
Python 3.9.
"""

import argparse
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD_ENV = "UNOQ_SUDO"

HEX2 = r"[0-9A-Fa-f]{2}"
PATTERNS = (
    ("mac", re.compile(r"(?<![0-9A-Fa-f:-])" + HEX2 + r"([:-])(?:" + HEX2 + r"\1){4}" + HEX2
                       + r"(?![0-9A-Fa-f:-])")),
    ("ssh-fingerprint", re.compile(r"SHA256:[A-Za-z0-9+/]{43}(?![A-Za-z0-9+/])"
                                   r"|(?<![0-9a-f:])(?:[0-9a-f]{2}:){15}[0-9a-f]{2}(?![0-9a-f:])")),
    ("ssh-key", re.compile(r"\b(?:ssh-(?:ed25519|rsa|dss)|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com)"
                           r" AAAA[A-Za-z0-9+/]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("home-path", re.compile(r"/Users/(?!Shared\b)[^/\s\"'`]+")),
)

# (path from the repository root, kind): count, found when this check was added.
ACCEPTED = {
    ("targets/uno-q/trials/cycle-2026-11-16T170318Z-s2idle-x10/summary.json", "home-path"): 1,
    ("targets/uno-q/trials/cycle-2026-11-16T171521Z-s2idle-x100/summary.json", "home-path"): 1,
    ("targets/uno-q/trials/cycle-2026-11-17T055519Z-ssh-mcuwake-x10/stdout.txt", "home-path"): 1,
    ("targets/uno-q/trials/cycle-2026-11-17T055519Z-ssh-mcuwake-x10/summary.json", "home-path"): 1,
    ("targets/uno-q/trials/cycle-2026-11-17T182712Z-ssh-serial-x2/stdout.txt", "home-path"): 1,
    ("targets/uno-q/trials/cycle-2026-11-17T182712Z-ssh-serial-x2/summary.json", "home-path"): 1,
    ("targets/uno-q/trials/image-survey-2026-11-18/survey.log", "home-path"): 2,
}


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def record_files(root):
    """Every file under targets/*/trials/, as a path from `root`, sorted."""
    targets = os.path.join(root, "targets")
    dirs = sorted(os.path.join(targets, t, "trials") for t in os.listdir(targets)
                  if os.path.isdir(os.path.join(targets, t, "trials"))) if os.path.isdir(targets) else []
    if not dirs:
        raise Refusal({"error": "no-trials", "root": root})
    files = []
    for top in dirs:
        for here, subdirs, names in os.walk(top):
            subdirs.sort()
            files.extend(os.path.relpath(os.path.join(here, n), root) for n in names)
    return sorted(files)


def scan(root, password=None, accepted=None):
    accepted = ACCEPTED if accepted is None else accepted
    findings, counts = [], {}
    files = record_files(root)
    secret = password.encode("utf-8") if password else None
    for rel in files:
        with open(os.path.join(root, rel), "rb") as fh:
            data = fh.read()
        for number, raw in enumerate(data.split(b"\n"), 1):
            line = raw.decode("utf-8", "replace")
            kinds = [kind for kind, pattern in PATTERNS for _ in pattern.finditer(line)]
            if secret and secret in raw:
                kinds.append("sudo-password")
            for kind in kinds:
                counts[(rel, kind)] = counts.get((rel, kind), 0) + 1
                findings.append({"file": rel, "line": number, "kind": kind})
    problems = [f for f in findings if (f["file"], f["kind"]) not in accepted
                or counts[(f["file"], f["kind"])] != accepted[(f["file"], f["kind"])]]
    stale = [{"file": rel, "kind": kind, "accepted": n, "found": counts.get((rel, kind), 0)}
             for (rel, kind), n in sorted(accepted.items()) if counts.get((rel, kind), 0) != n]
    return {"ok": not problems and not stale, "files": len(files),
            "password_checked": bool(secret), "accepted": len(findings) - len(problems),
            "findings": problems, "stale_accepted": stale}


def selftest():
    problems = []
    with tempfile.TemporaryDirectory() as root:
        def plant(rel, text):
            path = os.path.join(root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(text)

        def run(name, want_ok, want_kinds=(), password=None, accepted=None, want_stale=0):
            try:
                got = scan(root, password, accepted or {})
            except Refusal as r:
                problems.append("%s: refused %s" % (name, r.payload["error"]))
                return
            kinds = sorted(f["kind"] for f in got["findings"])
            if got["ok"] != want_ok or kinds != sorted(want_kinds) or len(got["stale_accepted"]) != want_stale:
                problems.append("%s: got ok=%s kinds=%s stale=%d" % (
                    name, got["ok"], kinds, len(got["stale_accepted"])))
            if password and password in json.dumps(got):
                problems.append("%s: the password is in the verdict" % name)

        try:
            scan(root)
            problems.append("empty root: no refusal")
        except Refusal as r:
            if r.payload["error"] != "no-trials":
                problems.append("empty root: refused %s" % r.payload["error"])

        # Look-alikes that records do hold, and must pass.
        plant("targets/a/trials/clean/trace.ndjson", "\n".join([
            '{"t": "2026-11-16T17:15:21Z", "uptime": "12:34:56.789"}',
            "sha256 d7e482ac4c8d4a5e0fd858f0f25d223372a9f4ac2165bdf4df6ac21d798e2037",
            "port /dev/cu.usbmodem27072416772, ipv6 fe80::1c2b:3cff:fe4d:5e6f, /home/arduino/eel",
            "ssh-ed25519 key accepted; /Users/Shared/x; mac-like 00:11:22:33:44 (five pairs)",
            "aa:bb:cc:dd:ee:ff:00 (seven pairs), 00:11:22-33:44:55 (mixed separators)",
        ]) + "\n")
        run("clean", True)
        plant("targets/b/trials/run/log.txt", "\n".join([
            "wlan0 link/ether 2c:cf:67:0a:1B:fe brd ff:ff:ff:ff:ff:ff",
            "dhcp 2C-CF-67-0A-1B-FE",
            "ED25519 key fingerprint is SHA256:Hk3pB7mQ2c9xV1rT8yL0wZ4aN6sD5fG2hJ3kP1qR7uE.",
            "MD5 4e:2d:9a:1b:7c:3f:00:11:22:33:44:55:66:77:88:99",
            "192.168.1.7 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGxs0pQ7",
            "-----BEGIN OPENSSH PRIVATE KEY-----",
            'cwd "/Users/someone/edge-efficiency-lab-trials/x"',
            "echo hunter2-xyz | sudo -S true",
        ]) + "\n")
        found = ["mac", "mac", "mac", "ssh-fingerprint", "ssh-fingerprint", "ssh-key", "ssh-key", "home-path"]
        run("planted, no password", False, found)
        run("planted, password", False, found + ["sudo-password"], password="hunter2-xyz")
        run("planted, other password", False, found, password="not-in-there")
        exact = {("targets/b/trials/run/log.txt", "mac"): 3, ("targets/b/trials/run/log.txt", "ssh-fingerprint"): 2,
                 ("targets/b/trials/run/log.txt", "ssh-key"): 2, ("targets/b/trials/run/log.txt", "home-path"): 1}
        run("planted, accepted", True, accepted=exact)
        fewer = dict(exact)
        fewer[("targets/b/trials/run/log.txt", "mac")] = 2
        run("one more than accepted", False, ["mac"] * 3, accepted=fewer, want_stale=1)
        more = dict(exact)
        more[("targets/b/trials/run/log.txt", "home-path")] = 2
        run("one fewer than accepted", False, ["home-path"], accepted=more, want_stale=1)
        gone = dict(exact)
        gone[("targets/b/trials/run/gone.txt", "home-path")] = 1
        run("accepted file gone", False, accepted=gone, want_stale=1)
        plant("targets/b/trials/run/image.bin", "\x00\xff /Users/bin/x \x00")
        run("binary file", False, found + ["home-path"])
    return {"ok": not problems, "selftest": True, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = selftest() if args.selftest else scan(args.root, os.environ.get(PASSWORD_ENV) or None)
    except Refusal as r:
        print(json.dumps(dict(r.payload, ok=False)))
        return 2
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
