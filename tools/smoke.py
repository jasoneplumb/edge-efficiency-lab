#!/usr/bin/env python3
"""benchseed smoke gate: flash a board profile and assert its boot report.

Kept in edge-efficiency-lab as bench practice (docs/DECISIONS.md D26), not as
a gate on this lab's devices: the board profiles it reads, `boards/`, and the
firmware it flashes, `app/` and `bridge/`, were removed and remain in
benchseed at c57e56c. The host-side modes below still run in CI against the
recorded captures and read no profile. Bench mode has no profile to load
here and refuses with a structured `profile-not-found`. What follows
describes the harness as it was received.

Emits exactly one JSON object on stdout and nothing else there; diagnostics
would be prose, and prose is not a result. Exit 0 iff the verdict passes.

Host-side modes (no board, no pyserial — CI runs these via `make -C tools test`):
    smoke.py --selftest                      the comparator must be able to fail
    smoke.py --capture FILE --board NAME     assert a verbatim capture

Bench mode (board attached; run with the Zephyr venv on PATH):
    smoke.py [--profile esp32c3_devkitm] [--flash --build-dir DIR]
             [--seconds 6] [--save-capture FILE] [--attempt]

Ports resolve by USB descriptor, never by device name (D12). A profile names
a `flash_port` and either a `console_port` of its own or a
`console_via_bridge` naming another profile whose console port carries this
board's output — the ESP32-S2 has no USB presence at all while firmware
runs, so its console arrives through a C3 running `bridge/`.

The flash-backup gate: --flash refuses to write a unit with no backup on
file (boards/<profile>/RECIPE.md). Backups are keyed on identity *and* date
(D13), so any `<unit>*.bin` satisfies it. The refusal is structured and
names a command that satisfies it.

`--attempt` runs the gate on a profile that is not yet `proven`. That is how
a profile earns the status: a human reads the verdict and edits
profile.json. Nothing here promotes a profile on its own.
"""

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREFIX = "benchseed: "
BRIDGE_PREFIX = "bridge: "
BACKUP_DIR = pathlib.Path.home() / "benchseed-flash-backup"


class ProfileError(Exception):
    """Carries a structured payload, like bench.BenchError; main() emits it."""

    def __init__(self, payload):
        super().__init__(payload.get("error", "profile error"))
        self.payload = payload


def load_profile(name):
    path = ROOT / "boards" / name / "profile.json"
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        raise ProfileError({
            "error": "profile-not-found", "profile": name,
            "searched": str(path),
            "detail": "no such board profile; this repository carries none "
                      "(docs/DECISIONS.md D26), and benchseed's are at c57e56c",
        }) from None


def _parse_prefixed(line, prefix):
    if not line.startswith(prefix):
        return None
    try:
        report = json.loads(line[len(prefix):])
    except json.JSONDecodeError:
        return None
    return report if isinstance(report, dict) else None


def parse_report(line):
    """One console line -> report dict, or None for lines that are not ours."""
    return _parse_prefixed(line, PREFIX)


def parse_bridge_report(line):
    """One console line -> bridge report dict, or None.

    The bridge's own lines are never confused with the target's: it uses a
    distinct prefix and forwards target bytes verbatim, so a capture read
    through a bridge stays a verbatim capture of the target.
    """
    return _parse_prefixed(line, BRIDGE_PREFIX)


def alive_reports(lines):
    """Only the gate's own report kind, from a capture's lines.

    Firmware may emit other kinds — a display bring-up report, say. The gate
    asserts liveness, so it selects rather than choking on a report that has
    no tick, and a non-alive report must never help satisfy the two-report
    minimum. Adding a report kind to the firmware therefore cannot quietly
    change what the gate means.
    """
    return [r for r in map(parse_report, lines)
            if r and r.get("report") == "alive"]


def check_alive(reports, expected_board):
    """The one assertion: the firmware is alive on the right board.

    Requires at least two reports (a single line cannot show liveness), the
    profile's board name in every report, and strictly increasing ticks (a
    repeated tick is a stuck buffer, not a running firmware).
    """
    verdict = {"assertion": "alive", "pass": False,
               "expected_board": expected_board}
    if len(reports) < 2:
        verdict["reason"] = "fewer-than-two-reports"
        verdict["observed_count"] = len(reports)
        return verdict
    boards = {r.get("board") for r in reports}
    if boards != {expected_board}:
        verdict["reason"] = "board-mismatch"
        verdict["observed_boards"] = sorted(str(b) for b in boards)
        return verdict
    ticks = [r.get("tick") for r in reports]
    if not all(isinstance(t, int) for t in ticks) or \
            any(b <= a for a, b in zip(ticks, ticks[1:])):
        verdict["reason"] = "ticks-not-increasing"
        verdict["observed_ticks"] = ticks
        return verdict
    verdict["pass"] = True
    verdict["reports_observed"] = len(reports)
    verdict["ticks"] = ticks
    return verdict


def selftest():
    """The must-diverge (docs/DECISIONS.md D5): prove the comparator can fail.

    Feed it evidence wrong in each way it claims to catch; a comparator that
    passes any of these has never been able to go red, and every green it
    would ever produce is worthless.
    """
    wrong_board = [{"report": "alive", "board": "WRONG", "tick": 0},
                   {"report": "alive", "board": "WRONG", "tick": 1}]
    stuck_tick = [{"report": "alive", "board": "B", "tick": 5},
                  {"report": "alive", "board": "B", "tick": 5}]
    lone_report = [{"report": "alive", "board": "B", "tick": 0}]
    good = [{"report": "alive", "board": "B", "tick": 3},
            {"report": "alive", "board": "B", "tick": 4}]
    diverged = (not check_alive(wrong_board, "B")["pass"]
                and not check_alive(stuck_tick, "B")["pass"]
                and not check_alive(lone_report, "B")["pass"]
                and check_alive(good, "B")["pass"])
    # A bridged capture must parse as the target's, and the bridge's own
    # lines must not be mistaken for target reports.
    bridged = (parse_report('bridge: {"report":"bridge-up","board":"X"}') is None
               and parse_bridge_report('bridge: {"report":"bridge-up"}') is not None
               and parse_report('benchseed: {"report":"alive","board":"X","tick":0}')
               is not None)
    # A report kind that is not "alive" must neither pad the assertion nor be
    # mistaken for it. Both halves are needed: the padding case alone passes
    # even with the filter's predicate inverted, because either way exactly
    # one report survives and check_alive fails identically. The selecting
    # case is what actually diverges — an inverted filter keeps the display
    # line, drops both alive lines, and cannot pass.
    padding = ['benchseed: {"report":"display","board":"B","ready":true}',
               'benchseed: {"report":"alive","board":"B","tick":0}']
    selecting = ['benchseed: {"report":"display","board":"B","ready":true}',
                 'benchseed: {"report":"alive","board":"B","tick":0}',
                 'benchseed: {"report":"alive","board":"B","tick":1}']
    padded = alive_reports(padding)
    picked = alive_reports(selecting)
    kinds = (len(padded) == 1
             and not check_alive(padded, "B")["pass"]
             and len(picked) == 2
             and all(r.get("report") == "alive" for r in picked)
             and check_alive(picked, "B")["pass"])
    ok = diverged and bridged and kinds
    if ok:
        detail = None
    elif not diverged:
        detail = "comparator failed to diverge on wrong evidence"
    elif not bridged:
        detail = "bridge and target prefixes are not distinguished"
    else:
        detail = "non-alive report kinds are not filtered out of the assertion"
    return {"selftest": "pass" if ok else "fail", "detail": detail}


def assert_bridge_up(verdict, lines):
    """A bridged console must show the bridge announcing itself.

    The bridge reboots when its port is opened and says so once. Its silence
    means a dead bridge, where target silence means a dead target or a bad
    wire — the localization the arrangement exists to provide (D12). The
    assertion must therefore be able to *fail*, in host tests as well as on
    the bench; a computed-but-ignored bridge_up is decoration.
    """
    bridge_up = any(r.get("report") == "bridge-up"
                    for r in map(parse_bridge_report, lines) if r)
    verdict["bridge_up"] = bridge_up
    if not bridge_up:
        verdict["pass"] = False
        # setdefault, not assignment: if the target already failed for its own
        # reason (board-mismatch, ticks-not-increasing), that cause is the more
        # specific one and must survive. bridge_up: false still reports the
        # bridge's silence alongside it — a verdict should not lose a cause it
        # already established.
        verdict.setdefault("reason", "bridge-silent")
    return verdict


def check_capture(path, expected_board, via_bridge=False):
    with open(path) as f:
        lines = [l.rstrip("\n") for l in f]
    verdict = check_alive(alive_reports(lines), expected_board)
    verdict["capture"] = str(path)
    if via_bridge:
        assert_bridge_up(verdict, lines)
    return verdict


def resolve_console(profile, profile_name):
    """Where this profile's console is read, and with whose discipline.

    Either the board's own port, or — when the board has no console the host
    can reach — the console port of a bridge profile it names. The bridge's
    serial discipline applies, not the target's: it is the bridge's port
    being opened.
    """
    bridge_name = profile.get("console_via_bridge")
    if not bridge_name:
        spec = profile.get("console_port")
        if not spec:
            return None, {"error": "profile-missing-console",
                          "profile": profile_name,
                          "detail": "profile declares neither console_port nor "
                                    "console_via_bridge"}
        return {"spec": spec,
                "baud": profile.get("baud", 115200),
                "clear_dtr_rts": profile.get("clear_dtr_rts_before_open", True),
                "via_bridge": None}, None

    bridge = load_profile(bridge_name)
    spec = bridge.get("console_port")
    if not spec:
        return None, {"error": "bridge-profile-missing-console",
                      "profile": profile_name, "bridge": bridge_name,
                      "detail": "the named bridge profile declares no console_port"}
    return {"spec": spec,
            "baud": bridge.get("baud", 115200),
            "clear_dtr_rts": bridge.get("clear_dtr_rts_before_open", True),
            "via_bridge": bridge_name}, None


def bench_run(args):
    profile = load_profile(args.profile)
    status = profile.get("status")
    if status != "proven" and not args.attempt:
        return {"error": "profile-not-proven", "profile": args.profile,
                "status": status,
                "detail": "only a proven profile may run the smoke gate; "
                          "re-run with --attempt to gather a verdict on an "
                          "unproven profile (see boards/%s/FACTS.md)" % args.profile}

    console, err = resolve_console(profile, args.profile)
    if err:
        return err

    # Imported only past the refusals, so refusing a profile needs no pyserial.
    import bench

    result_ports = {}

    if args.flash:
        flash_spec = profile.get("flash_port")
        if not flash_spec:
            return {"error": "profile-missing-flash-port", "profile": args.profile}
        flash_port = bench.find_port(flash_spec, role="flash")
        result_ports["flash_port"] = flash_port

        # Unit identity is a per-profile derivation: the USB descriptor is
        # not a unit identity on every family (D14).
        identity_source = profile.get("unit_identity", "usb-serial")
        sn = bench.unit_identity(flash_port, identity_source).replace(":", "-")
        # Backups are a series per unit, keyed on identity AND date (D13):
        # any dated file for this unit satisfies the gate.
        backups = sorted(p.name for p in BACKUP_DIR.glob(sn + "*.bin"))
        if not backups:
            return {"error": "flash-backup-missing", "port": flash_port,
                    "unit": sn, "identity_source": identity_source,
                    "searched": str(BACKUP_DIR / (sn + "*.bin")),
                    "detail": "refusing to write a unit with no backup on file "
                              "(boards/%s/RECIPE.md, D13)" % args.profile,
                    "satisfy_with": "mkdir -p %s && esptool --port %s --baud 460800 "
                                    "--after no-reset read-flash 0 0x400000 "
                                    "%s/%s-<what>-<yyyy-mm-dd>.bin"
                                    % (BACKUP_DIR, flash_port, BACKUP_DIR, sn)}
        result_ports["backups_on_file"] = backups

        # The profile's flash entry is a command *sequence*: on the C3, west's
        # esp32 runner ends with a hard reset that is a no-op on a JTAG-only
        # board, so a benign esptool op with --after watchdog-reset follows to
        # actually reboot the board into the app (benchloop's hil.yml pattern).
        for template in profile["flash"]:
            cmd = [a.format(build_dir=args.build_dir, port=flash_port)
                   for a in template]
            flash = subprocess.run(cmd, capture_output=True, text=True)
            if flash.returncode != 0:
                return {"error": "flash-failed", "cmd": cmd,
                        "returncode": flash.returncode,
                        "stderr_tail": flash.stderr.splitlines()[-5:]}

    # A target's own console re-enumerates after the flash's final reset (the
    # node disappears and reappears), so re-resolve rather than racing it. A
    # bridge's port is unaffected by the target resetting — it is a different
    # device on a different cable.
    if args.flash and not console["via_bridge"]:
        console_port = bench.wait_for_port(console["spec"], role="console")
    else:
        console_port = bench.find_port(console["spec"], role="console")
    result_ports["console_port"] = console_port
    if console["via_bridge"]:
        result_ports["console_via_bridge"] = console["via_bridge"]

    handle = bench.open_port(console_port, baud=console["baud"],
                             clear_dtr_rts=console["clear_dtr_rts"])
    try:
        lines = bench.read_lines(handle, args.seconds)
    finally:
        handle.close()

    if args.save_capture:
        with open(args.save_capture, "w") as f:
            f.write("\n".join(lines) + "\n")

    verdict = check_alive(alive_reports(lines), profile["board"])

    if console["via_bridge"]:
        assert_bridge_up(verdict, lines)

    verdict.update(result_ports)
    verdict.update({"lines_captured": len(lines), "flashed": bool(args.flash),
                    "profile": args.profile, "profile_status": status})
    if args.attempt and status != "proven":
        verdict["attempted_unproven"] = True
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="esp32c3_devkitm")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--capture")
    ap.add_argument("--board", help="expected board name for --capture")
    ap.add_argument("--flash", action="store_true")
    ap.add_argument("--build-dir", default="/tmp/bs-app")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--save-capture")
    ap.add_argument("--via-bridge", action="store_true",
                    help="with --capture: the console was read through a "
                         "bridge, so require its bridge-up line")
    ap.add_argument("--attempt", action="store_true",
                    help="run the gate on a profile that is not yet proven; "
                         "promotion stays a human edit to profile.json")
    args = ap.parse_args()

    if args.selftest:
        result = selftest()
        ok = result["selftest"] == "pass"
    elif args.capture:
        if not args.board:
            ap.error("--capture requires --board")
        result = check_capture(args.capture, args.board, via_bridge=args.via_bridge)
        ok = result["pass"]
    else:
        # The comparator proves it can fail before it is trusted to pass.
        if selftest()["selftest"] != "pass":
            print(json.dumps({"error": "selftest-failed"}))
            sys.exit(2)
        try:
            result = bench_run(args)
        except Exception as e:  # bench.BenchError or environmental
            payload = getattr(e, "payload", None) or {"error": type(e).__name__,
                                                      "detail": str(e)}
            print(json.dumps(payload))
            sys.exit(2)
        ok = result.get("pass", False)

    print(json.dumps(result))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
