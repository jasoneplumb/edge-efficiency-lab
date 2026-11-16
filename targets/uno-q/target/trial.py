#!/usr/bin/env python3
"""One suspend trial on the UNO Q, recorded to disk, ending in one JSON verdict.

Run as root on the target, outside adbd's cgroup, for example:

    sudo systemd-run --collect python3 trial.py s2idle \\
        --out /home/arduino/eel-trials/NAME --reboot-if-usb-lost

Why a wrapper around suspend.py (issue #29): on the image measured so far the
USB device port does not return after a resume, so a trial driven over adb
loses its control path, and suspend.py's record, printed to stdout, is lost
with it. Everything here is written under --out and synced as it happens.

The verdict is about the Linux side only. It says nothing about power, the
wake pin or the microcontroller; those need the fixture.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SUSPEND = Path(__file__).resolve().parent / 'suspend.py'
OBSERVE_STEP_S = 5


class Target:
    """Everything the trial touches, so tests can stand in a fake tree."""

    def __init__(self, sys_root='/sys', proc_root='/proc'):
        self.sys = Path(sys_root)
        self.proc = Path(proc_root)

    def read(self, path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None

    def write(self, path, text):
        Path(path).write_text(text)

    def uptime_s(self):
        raw = self.read(self.proc / 'uptime')
        return float(raw.split()[0]) if raw else None

    def sleep(self, seconds):
        time.sleep(seconds)

    def run_suspend(self, mode, stdout, stderr):
        return subprocess.call([sys.executable, str(SUSPEND), mode], stdout=stdout, stderr=stderr)

    def reboot(self):
        subprocess.call(['systemctl', 'reboot'])

    def sync(self):
        os.sync()


def selected(mem_sleep):
    """'s2idle [deep]' -> 'deep'; None when nothing is bracketed."""
    for word in (mem_sleep or '').split():
        if word.startswith('[') and word.endswith(']'):
            return word[1:-1]
    return None


def usb_state(target):
    """State of the first USB device controller, or None if there is none."""
    udc = next(iter(sorted((target.sys / 'class' / 'udc').glob('*'))), None)
    return target.read(udc / 'state') if udc else None


def suspend_stats(target):
    stats = {}
    for p in sorted((target.sys / 'power' / 'suspend_stats').glob('*')):
        if p.is_file():
            stats[p.name] = target.read(p)
    return stats


def records(path):
    """suspend.py's stdout as a list of dicts; lines that are not JSON objects are dropped."""
    out = []
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def judge(recs, exit_status, error=None, restored=True):
    """The Linux-side checks of AC-003 that need no fixture. Every check is named in the verdict.

    `error` is the wrapper's own failure, if it had one: a trial the wrapper could not
    carry through is a failed trial with a verdict, not a traceback. `restored` is
    whether the sleep selection found at the start is the one selected at the end.
    """
    before = next((r for r in recs if r.get('phase') == 'before'), None)
    after = next((r for r in recs if r.get('phase') == 'after'), None)

    def count(rec, name):
        try:
            return int(rec['suspend_stats'][name])
        except (KeyError, TypeError, ValueError):
            return None

    checks = {
        'wrapper_completed': error is None,
        'sleep_selection_restored': restored,
        'suspend_exit_zero': exit_status == 0,
        'after_record': after is not None,
        'same_boot': bool(after and after.get('same_boot') is True),
        'suspended_positive': bool(after and isinstance(after.get('estimated_suspended_s'), (int, float))
                                   and after['estimated_suspended_s'] > 0),
        'success_rose_by_one': bool(before and after and count(before, 'success') is not None
                                    and count(after, 'success') == count(before, 'success') + 1),
        'fail_unchanged': bool(before and after and count(before, 'fail') is not None
                               and count(after, 'fail') == count(before, 'fail')),
    }
    return {'pass': all(checks.values()), 'checks': checks, 'error': error,
            'estimated_suspended_s': after.get('estimated_suspended_s') if after else None}


def run(args, target):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)  # refuse to overwrite a trial, as capture.py refuses a trace
    log_path = out / 'trial.ndjson'

    def log(event, **fields):
        fields.update(type=event, uptime_s=target.uptime_s())
        with open(log_path, 'a') as f:
            f.write(json.dumps(fields) + '\n')
        target.sync()  # the whole record must survive the reboot that may follow
        return fields

    power = target.sys / 'power'
    alarm = target.sys / 'class' / 'rtc' / 'rtc0' / 'wakealarm'
    original = selected(target.read(power / 'mem_sleep'))
    log('start', mode=args.mode, alarm_s=args.alarm_s, mem_sleep=target.read(power / 'mem_sleep'),
        usb_state=usb_state(target))
    exit_status = error = None
    try:
        target.write(alarm, '0\n')
        target.write(alarm, '+%d\n' % args.alarm_s)
        log('alarm_armed', wakealarm=target.read(alarm))
        with open(out / 'suspend.json', 'w') as so, open(out / 'suspend.err', 'w') as se:
            exit_status = target.run_suspend(args.mode, so, se)
        log('suspend_returned', exit_status=exit_status, suspend_stats=suspend_stats(target),
            usb_state=usb_state(target))
        waited = 0
        while waited < args.observe_s:
            step = min(OBSERVE_STEP_S, args.observe_s - waited)
            target.sleep(step)
            waited += step
            log('observe', after_s=waited, usb_state=usb_state(target))
    except Exception as e:  # anything the wrapper itself trips on still ends in a verdict
        error = '%s: %s' % (type(e).__name__, e)
        log('error', error=error)
    finally:
        # suspend.py selects the requested state and leaves it; put back what was found.
        if original and selected(target.read(power / 'mem_sleep')) != original:
            try:
                target.write(power / 'mem_sleep', original + '\n')
            except OSError as e:
                log('restore_failed', error=str(e))
    usb_end = usb_state(target)
    restored = original is None or selected(target.read(power / 'mem_sleep')) == original
    verdict = judge(records(out / 'suspend.json'), exit_status, error, restored)
    verdict = log('verdict', mode=args.mode, usb_state_end=usb_end,
                  mem_sleep_end=target.read(power / 'mem_sleep'), **verdict)
    print(json.dumps(verdict), flush=True)
    if args.reboot_if_usb_lost and usb_end != 'configured':
        log('reboot', reason='usb_state_end is %r, not configured' % (usb_end,))
        target.reboot()
    return 0 if verdict['pass'] else 1


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('mode', choices=['deep', 's2idle'])
    p.add_argument('--out', required=True, help='new directory for this trial; must not exist')
    p.add_argument('--alarm-s', type=int, default=20, help='RTC alarm, seconds from now (default 20)')
    p.add_argument('--observe-s', type=int, default=30, help='watch the USB controller this long afterwards')
    p.add_argument('--reboot-if-usb-lost', action='store_true',
                   help='reboot when the USB device controller is not configured at the end')
    a = p.parse_args(argv)
    if a.alarm_s < 5:
        p.error('--alarm-s below 5 can fire before the suspend is entered')
    return a


def main(argv=None):
    args = parse(argv)
    if os.geteuid() != 0:
        raise SystemExit('Run via sudo')
    return run(args, Target())


if __name__ == '__main__':
    sys.exit(main())
