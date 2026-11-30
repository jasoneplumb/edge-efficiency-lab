#!/usr/bin/env python3
"""Build and upload the UNO Q sketches from one table of FQBNs and pinned versions (issue #110).

Each sketch's FQBN was typed by hand on the bench, and its Startup mode was
recorded only in D47 and docs/VALIDATION.md. This file is the one place both
are written down, with the arduino-cli, core and library versions every
recorded build used. `targets/uno-q/firmware/Makefile` calls it.

Emits exactly one JSON object on stdout, as tools/smoke.py does (D26).
arduino-cli's own output goes to stderr.

    arduino.py fqbn SKETCH             {"sketch", "fqbn"}
    arduino.py check                   the installed versions against PINS;
                                       exit 0 all match, 1 a mismatch
    arduino.py deps                    update the indexes, install PINS, check
    arduino.py compile [SKETCH]        check, then compile into build/SKETCH,
                                       or every sketch in SKETCHES; the verdict
                                       carries the SHA-256 of each source and
                                       of each image built
    arduino.py port --serial S         the one serial port whose USB serial
                                       number is S, never a device name (D12)
    arduino.py upload SKETCH --serial S
                                       upload build/SKETCH to that port
    arduino.py --selftest              every refusal is planted against a fake
                                       arduino-cli; exit 0 iff each is found

Exit 2 is a structured refusal: an unknown sketch, a port matched zero or
several times, nothing built, or arduino-cli missing or failing. Runs on
Python 3.9. Nothing in CI runs arduino-cli; the self-test uses a fake.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")  # gitignored (build/)

BOARD = "arduino:zephyr:unoq"

# Startup mode per sketch, the board menu "wait_linux_boot": yes = Wait for
# Linux, no = Immediate, app = Wait for App. The independent sketch is
# Immediate (PROCEDURE.md, SPEC REQ-011); the Bridge sketch waits for Linux,
# or it never registers after a restart (D47, issue #78).
SKETCHES = {
    "uno_q_wake": {"wait_linux_boot": "no"},
    "uno_q_wake_bridge": {"wait_linux_boot": "yes"},
}

# The versions of every build recorded in docs/VALIDATION.md (2026-11-16 to
# 2026-11-29). The Bridge libraries are needed by uno_q_wake_bridge only.
CLI_VERSION = "1.5.1"
CORE = ("arduino:zephyr", "1.1.0")
LIBRARIES = (
    ("Arduino_RouterBridge", "0.4.4"),
    ("Arduino_RPClite", "0.3.1"),
    ("MsgPack", "0.4.2"),
)


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


class Cli:
    """Runs arduino-cli. Its stdout is returned for --json calls, else sent to stderr."""

    def __init__(self, exe=None):
        self.exe = exe or os.environ.get("ARDUINO_CLI", "arduino-cli")

    def run(self, args, capture=False):
        try:
            proc = subprocess.run([self.exe] + list(args),
                                  stdout=subprocess.PIPE if capture else sys.stderr,
                                  universal_newlines=True)
        except OSError as exc:
            raise Refusal({"error": "cli-not-found", "cli": self.exe, "detail": str(exc)})
        if proc.returncode != 0:
            raise Refusal({"error": "cli-failed", "args": list(args), "rc": proc.returncode})
        return proc.stdout if capture else ""

    def json(self, args):
        out = self.run(list(args) + ["--json"], capture=True)
        try:
            return json.loads(out)
        except ValueError:
            raise Refusal({"error": "cli-malformed", "args": list(args)})


def fqbn(sketch):
    if sketch not in SKETCHES:
        raise Refusal({"error": "unknown-sketch", "sketch": sketch,
                       "known": sorted(SKETCHES)})
    options = ",".join("%s=%s" % kv for kv in sorted(SKETCHES[sketch].items()))
    return "%s:%s" % (BOARD, options)


def check(cli):
    """Each pinned version against the installed one; a missing one is None."""
    have = {"arduino-cli": cli.json(["version"]).get("VersionString")}
    for platform in cli.json(["core", "list"]).get("platforms") or []:
        have[platform.get("id")] = platform.get("installed_version")
    for entry in cli.json(["lib", "list"]).get("installed_libraries") or []:
        lib = entry.get("library") or {}
        have[lib.get("name")] = lib.get("version")
    pins = [("arduino-cli", CLI_VERSION), CORE] + list(LIBRARIES)
    checked = [{"name": name, "want": want, "have": have.get(name)} for name, want in pins]
    mismatched = [c["name"] for c in checked if c["have"] != c["want"]]
    return {"ok": not mismatched, "mismatched": mismatched, "checked": checked}


def deps(cli):
    # The order matters: the first `core install` on the bench failed on
    # "Library 'Arduino_RouterBridge@0.4.4' not found" until both indexes
    # were updated (docs/VALIDATION.md, issue #9). arduino-cli itself is not
    # installed here; check() reports its version.
    cli.run(["lib", "update-index"])
    cli.run(["core", "update-index"])
    cli.run(["core", "install", "%s@%s" % CORE])
    cli.run(["lib", "install"] + ["%s@%s" % lib for lib in LIBRARIES])
    return check(cli)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def compile_sketch(cli, sketch, build=BUILD):
    board = fqbn(sketch)
    versions = check(cli)
    if not versions["ok"]:
        return dict(versions, sketch=sketch, fqbn=board, compiled=False)
    out_dir = os.path.join(build, sketch)
    source = os.path.join(HERE, sketch, sketch + ".ino")
    cli.run(["compile", "--fqbn", board, "--output-dir", out_dir, os.path.join(HERE, sketch)])
    images = {name: sha256(os.path.join(out_dir, name))
              for name in sorted(os.listdir(out_dir)) if name.endswith(".bin")}
    return {"ok": True, "sketch": sketch, "fqbn": board, "compiled": True,
            "source_sha256": sha256(source), "output_dir": out_dir, "images": images}


def compile_all(cli, sketches, build=BUILD):
    """Each sketch in turn, stopping at the first that is not built."""
    builds = []
    for sketch in sketches:
        builds.append(compile_sketch(cli, sketch, build))
        if not builds[-1]["ok"]:
            break
    return {"ok": all(b["ok"] for b in builds) and len(builds) == len(sketches), "builds": builds}


def port(cli, serial):
    """The address of the one serial port whose USB serial number is `serial`."""
    if not serial:
        raise Refusal({"error": "serial-required"})
    found = []
    for detected in cli.json(["board", "list"]).get("detected_ports") or []:
        p = detected.get("port") or {}
        props = p.get("properties") or {}
        if p.get("protocol") == "serial" and serial in (props.get("serialNumber"), p.get("hardware_id")):
            found.append(p.get("address"))
    if len(found) != 1:
        raise Refusal({"error": "port-not-found" if not found else "port-ambiguous",
                       "serial": serial, "ports": found})
    return found[0]


def upload(cli, sketch, serial, build=BUILD):
    board = fqbn(sketch)
    in_dir = os.path.join(build, sketch)
    if not os.path.isdir(in_dir) or not any(n.endswith(".bin") for n in os.listdir(in_dir)):
        raise Refusal({"error": "not-built", "sketch": sketch, "input_dir": in_dir})
    address = port(cli, serial)
    cli.run(["upload", "-p", address, "--fqbn", board, "--input-dir", in_dir, os.path.join(HERE, sketch)])
    return {"ok": True, "sketch": sketch, "fqbn": board, "port": address, "serial": serial}


class FakeCli(Cli):
    """Answers from a table; records every call. For the self-test only."""

    def __init__(self, answers, fail=(), on_compile=None):
        super().__init__("fake-arduino-cli")
        self.answers, self.fail, self.on_compile, self.calls = answers, set(fail), on_compile, []

    def run(self, args, capture=False):
        self.calls.append(list(args))
        key = " ".join(a for a in args if not a.startswith("/") and a != "--json")
        if any(key.startswith(f) for f in self.fail):
            raise Refusal({"error": "cli-failed", "args": list(args), "rc": 1})
        if args[0] == "compile" and self.on_compile:
            self.on_compile(args[args.index("--output-dir") + 1])
        return self.answers.get(key, "") if capture else ""


def _answers(cli=CLI_VERSION, core=CORE[1], router=LIBRARIES[0][1], ports=None):
    libs = [{"library": {"name": n, "version": router if n == LIBRARIES[0][0] else v}}
            for n, v in LIBRARIES]
    return {
        "version": json.dumps({"VersionString": cli}),
        "core list": json.dumps({"platforms": [{"id": "arduino:avr", "installed_version": "1.8.6"},
                                               {"id": CORE[0], "installed_version": core}]}),
        "lib list": json.dumps({"installed_libraries": libs}),
        "board list": json.dumps({"detected_ports": ports or []}),
    }


def _port(address, serial, protocol="serial", where="properties"):
    p = {"address": address, "protocol": protocol, "properties": {}}
    if where == "properties":
        p["properties"]["serialNumber"] = serial
    else:
        p["hardware_id"] = serial
    return {"port": p}


def selftest():
    problems = []

    def expect(name, fn, error=None, test=None):
        try:
            got = fn()
        except Refusal as r:
            if r.payload["error"] != error:
                problems.append("%s: refused %s, wanted %s" % (name, r.payload["error"], error))
            return
        if error:
            problems.append("%s: no refusal, wanted %s" % (name, error))
        elif test and not test(got):
            problems.append("%s: got %r" % (name, got))

    expect("fqbn independent", lambda: fqbn("uno_q_wake"),
           test=lambda f: f == "arduino:zephyr:unoq:wait_linux_boot=no")
    expect("fqbn bridge", lambda: fqbn("uno_q_wake_bridge"),
           test=lambda f: f == "arduino:zephyr:unoq:wait_linux_boot=yes")
    expect("fqbn unknown", lambda: fqbn("uno_q_wake.ino"), "unknown-sketch")
    for sketch in SKETCHES:
        if not os.path.isfile(os.path.join(HERE, sketch, sketch + ".ino")):
            problems.append("table names %s, which has no %s.ino" % (sketch, sketch))

    expect("check ok", lambda: check(FakeCli(_answers())), test=lambda r: r["ok"])
    expect("check core", lambda: check(FakeCli(_answers(core="1.2.0"))),
           test=lambda r: not r["ok"] and r["mismatched"] == [CORE[0]])
    expect("check cli", lambda: check(FakeCli(_answers(cli="1.3.1"))),
           test=lambda r: r["mismatched"] == ["arduino-cli"])
    missing = _answers()
    missing["lib list"] = json.dumps({"installed_libraries": []})
    expect("check missing libraries", lambda: check(FakeCli(missing)),
           test=lambda r: r["mismatched"] == [n for n, _ in LIBRARIES]
           and all(c["have"] is None for c in r["checked"][2:]))
    bad = _answers()
    bad["version"] = "arduino-cli Version: 1.5.1"
    expect("check malformed", lambda: check(FakeCli(bad)), "cli-malformed")

    fake = FakeCli(_answers())
    expect("deps order", lambda: deps(fake), test=lambda r: r["ok"] and [c[:2] for c in fake.calls[:4]] == [
        ["lib", "update-index"], ["core", "update-index"],
        ["core", "install"], ["lib", "install"]])
    expect("deps install fails", lambda: deps(FakeCli(_answers(), fail=["core install"])), "cli-failed")

    with tempfile.TemporaryDirectory() as build:
        def build_image(out_dir):
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "s.ino.elf-zsk.bin"), "wb") as fh:
                fh.write(b"image")
        fake = FakeCli(_answers(), on_compile=build_image)
        expect("compile", lambda: compile_sketch(fake, "uno_q_wake_bridge", build),
               test=lambda r: r["compiled"] and BOARD + ":wait_linux_boot=yes" in fake.calls[-1]
               and r["images"] == {"s.ino.elf-zsk.bin": hashlib.sha256(b"image").hexdigest()})
        with tempfile.TemporaryDirectory() as other:
            fake = FakeCli(_answers(), on_compile=build_image)
            expect("compile all", lambda: compile_all(fake, sorted(SKETCHES), other),
                   test=lambda r: r["ok"] and [b["sketch"] for b in r["builds"]] == sorted(SKETCHES))
            fake = FakeCli(_answers(router="0.5.0"), on_compile=build_image)
            expect("compile all stops", lambda: compile_all(fake, sorted(SKETCHES), other),
                   test=lambda r: not r["ok"] and len(r["builds"]) == 1)
        expect("compile refuses a mismatch", lambda: compile_sketch(fake, "uno_q_wake", build),
               test=lambda r: not r["ok"] and not r["compiled"]
               and not any(c[0] == "compile" for c in fake.calls))

        ports = [_port("/dev/cu.usbmodem1", "AAA"), _port("/dev/cu.usbmodem2", "BBB", where="hardware_id"),
                 _port("1-1", "CCC", protocol="network")]
        expect("port by property", lambda: port(FakeCli(_answers(ports=ports)), "AAA"),
               test=lambda a: a == "/dev/cu.usbmodem1")
        expect("port by hardware id", lambda: port(FakeCli(_answers(ports=ports)), "BBB"),
               test=lambda a: a == "/dev/cu.usbmodem2")
        expect("port not serial", lambda: port(FakeCli(_answers(ports=ports)), "CCC"), "port-not-found")
        expect("port absent", lambda: port(FakeCli(_answers(ports=ports)), "ZZZ"), "port-not-found")
        expect("port twice", lambda: port(FakeCli(_answers(ports=ports + [_port("/dev/cu.x", "AAA")])), "AAA"),
               "port-ambiguous")
        expect("port no serial", lambda: port(FakeCli(_answers(ports=ports)), ""), "serial-required")

        expect("upload unbuilt", lambda: upload(FakeCli(_answers(ports=ports)), "uno_q_wake", "AAA", build),
               "not-built")
        fake = FakeCli(_answers(ports=ports))
        expect("upload", lambda: upload(fake, "uno_q_wake_bridge", "AAA", build),
               test=lambda r: r["port"] == "/dev/cu.usbmodem1" and fake.calls[-1][:3] == [
                   "upload", "-p", "/dev/cu.usbmodem1"] and BOARD + ":wait_linux_boot=yes" in fake.calls[-1])
        fake = FakeCli(_answers(ports=[]))
        expect("upload no port", lambda: upload(fake, "uno_q_wake_bridge", "AAA", build), "port-not-found")
        if any(c[0] == "upload" for c in fake.calls):
            problems.append("upload ran with no port")

    expect("cli missing", lambda: Cli("/nonexistent/arduino-cli").run(["version"]), "cli-not-found")
    return {"ok": not problems, "selftest": True, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?",
                    choices=["fqbn", "check", "deps", "compile", "port", "upload"])
    ap.add_argument("sketch", nargs="?")
    ap.add_argument("--serial", help="the board's USB serial number")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.selftest:
            result = selftest()
        elif args.command is None:
            raise Refusal({"error": "command-required"})
        elif args.command in ("fqbn", "upload") and not args.sketch:
            raise Refusal({"error": "sketch-required", "known": sorted(SKETCHES)})
        elif args.command == "fqbn":
            result = {"ok": True, "sketch": args.sketch, "fqbn": fqbn(args.sketch)}
        elif args.command == "check":
            result = check(Cli())
        elif args.command == "deps":
            result = deps(Cli())
        elif args.command == "compile":
            result = compile_all(Cli(), [args.sketch] if args.sketch else sorted(SKETCHES))
        elif args.command == "port":
            result = {"ok": True, "serial": args.serial, "port": port(Cli(), args.serial)}
        else:
            result = upload(Cli(), args.sketch, args.serial)
    except Refusal as r:
        print(json.dumps(dict(r.payload, ok=False)))
        return 2
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
