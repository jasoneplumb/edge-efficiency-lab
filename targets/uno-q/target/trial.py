#!/usr/bin/env python3
"""One suspend trial on the UNO Q, recorded to disk, ending in one JSON verdict.

Run as root on the target, outside adbd's cgroup, for example:

    sudo systemd-run --collect python3 trial.py s2idle \\
        --out /home/arduino/eel-trials/NAME --reboot-if-usb-lost

Why a wrapper around suspend.py (issue #29): on the image measured so far the
USB device port does not return after a resume, so a trial driven over adb
loses its control path, and suspend.py's record, printed to stdout, is lost
with it. Everything here is written under --out and synced as it happens.

The verdict is about the Linux side only, unless one of the options below is
given. It says nothing about power or the wake pin; those need the fixture.
When suspend.py refused, or the kernel refused it, the verdict carries the
object suspend.py printed as `suspend_refusal` (null otherwise). A state the
kernel offers can still be refused: `deep` on the UNO Q (issue #28).

Every suspend is read around (issue #153): the RPM's sleep counters, each
CPU's idle state counters and the power domains' summary, as sleepstats.py
reads them, just before and just after, logged as `sleep_stats`. The verdict
carries what rose (`sleep_states`). It is a reading, not a check: no value of
it passes or fails a trial, and one that cannot be read is recorded as absent
with the reason. Nothing is loaded for it unless asked:

    --load-qcom-stats  run `modprobe qcom_stats` before the suspend; the module
                       is left loaded. If it fails, the trial stops before the
                       suspend (check `qcom_stats_loaded`).

Options for the microcontroller (issues #55, #57), each off by default:

    --probe debug     read the sketch's probe block through the debug port
    --probe rpc       read it over the Bridge (the Bridge variant of the sketch)
    --arm-ms N        arm the Bridge sketch's countdown over RPC before the suspend;
                      the RTC alarm is the backstop (needs --probe rpc)
    --arm-burst N     with --arm-ms: the countdown sends N notifications when it
                      fires, 1 to 20, in place of the sketch's 20 (issue #98)
    --expect-no-wake  the control: Linux must sleep until the backstop
    --uart-wakeup V   set the router UART's power/wakeup for the trial, and put
                      back the value found
    --rpc-wait-s S    with --probe rpc: how long the first reading over the Bridge
                      waits for the sketch to register with the router (default 30)

A probe that was asked for and cannot be read before the suspend stops the
trial before the kernel is asked for anything: the verdict fails and names
it. There is no fallback to a trial without it (the rule of REQ-012).

A board that has just started answers the first RPC with `method eel_state
not available`, or has no router socket yet, until the sketch registers with
the router; built with Startup mode "Wait for Linux", the sketch starts only
after the router has (issue #78). So the first reading over RPC is made again
once a second while it gets one of those two answers, for at most
--rpc-wait-s, and the trial goes on at the first good one. Any other failure
stops the trial at once, and so does that answer once the time is up. The
wait is in the record (`rpc_wait`) and the verdict; the RTC alarm is armed
after it.

The sketch keeps no reset counter, so a reset of the microcontroller is
inferred only from its clock going backwards or advancing less than Linux's
(D39).

The two clocks may differ by --clock-tolerance-ms plus --clock-tolerance-ppm of
Linux's elapsed time (issue #66, D43). The default rate is twice the largest
measured on one unit over three intervals of 126 s to 3606 s, rounded up; which
of the two clocks is off is not established. The verdict carries the rate each
trial measured, `rate_ppm`, so a change in it is seen. Each probe's report
also says whether a reset is inferred from it (`reset_inferred`: true when
both readings were good and either clock check failed, null when there were
not two good readings).

The mode `awake` (issue #99) is the same probes over an interval with Linux
awake and no suspend: read them, run --awake-command if one is given, wait
--awake-s, read them again, judged by the same clock checks. Its purpose is a
clock check shown failing for a cause that is known, for example

    sudo systemd-run --collect python3 trial.py awake --probe rpc \\
        --awake-command /opt/openocd/bin/arduino-reset.sh --out ...

which resets the STM32 between the two readings. In place of REQ-017's checks
the verdict names `wrapper_completed`, `sleep_selection_restored`,
`interval_completed`, `same_boot` (the boot ID read before the first reading
and after the last) and `stayed_awake` (the suspend counters did not move),
and with a command `awake_command_exit_zero`. No RTC alarm is armed and
nothing is suspended, so the suspend's options are refused with it. A reading
over RPC after the interval waits, as the first one does, for a sketch that
has not registered yet, since a reset sketch registers again. A reading
through the debug port after a reset reads the address located before it;
whether the block is at the same address after a reset is not known.
"""
import argparse
import json
import math
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import bridge_rpc  # noqa: E402  (beside this file on the board, not an installed module)
import mcuprobe  # noqa: E402
import sleepstats  # noqa: E402

SUSPEND = HERE / 'suspend.py'
OBSERVE_STEP_S = 5
ROUTER = 'arduino-router'
RESET_DETECTION = ('no reset counter: the sketch is loaded into memory the core allocates at each start, so a '
                   'reset of the microcontroller is inferred only from its clock going backwards '
                   '(*_clock_not_backwards) or differing from Linux\'s elapsed time by more than '
                   '--clock-tolerance-ms plus --clock-tolerance-ppm of it (*_clock_advanced)')
CLOCK_TOLERANCE_MS = 500    # the fixed part, for the reads; D39's candidate, not derived from a record
CLOCK_TOLERANCE_PPM = 2000  # twice the largest rate in trials/long-2026-11-17T060200Z, rounded up; one unit (D43)
RPC_WAIT_S = 30       # a candidate: the sketch first answered 23.08 to 23.97 s into 8 boots (trials/bridge-reboot-*)
RPC_WAIT_STEP_S = 1
AWAKE = 'awake'
AWAKE_S = 30          # a candidate, not derived from a record
AWAKE_MAX_S = 86400
AWAKE_COMMAND_LIMIT_S = 60  # a candidate: how long arduino-reset.sh takes on the board is not recorded
ALARM_S, OBSERVE_S, WAKE_MARGIN_S = 20, 30, 5.0  # the suspend modes' defaults
MODPROBE = ('modprobe', 'qcom_stats')
MODPROBE_LIMIT_S = 60  # a candidate, not derived from a record


class StopBeforeSuspend(Exception):
    """Something the trial was asked for could not be had; nothing has been asked of the kernel."""


class Target:
    """Everything the trial touches, so tests can stand in a fake tree."""

    def __init__(self, sys_root='/sys', proc_root='/proc', router_sock=bridge_rpc.SOCK,
                 openocd=mcuprobe.OPENOCD):
        self.sys = Path(sys_root)
        self.proc = Path(proc_root)
        self.router_sock = router_sock
        self.openocd = openocd

    def read(self, path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None

    def write(self, path, text):
        """One write(2), unbuffered: a buffered write the kernel refuses is made again on close (#52, #54)."""
        fd = os.open(path, os.O_WRONLY)
        try:
            os.write(fd, text.encode())
        finally:
            os.close(fd)

    def uptime_s(self):
        raw = self.read(self.proc / 'uptime')
        return float(raw.split()[0]) if raw else None

    def sleep(self, seconds):
        time.sleep(seconds)

    def run_suspend(self, mode, stdout, stderr):
        return subprocess.call([sys.executable, str(SUSPEND), mode], stdout=stdout, stderr=stderr)

    def run_command(self, argv, stdout, stderr, timeout):
        """--awake-command, with no shell. Raises subprocess.TimeoutExpired, the command killed, past `timeout`."""
        return subprocess.call(argv, stdout=stdout, stderr=stderr, timeout=timeout)

    def reboot(self):
        subprocess.call(['systemctl', 'reboot'])

    def sync(self):
        os.sync()

    def boottime_ns(self):
        return bridge_rpc.boottime_ns()

    def rpc_state(self):
        return bridge_rpc.state(self.router_sock, clock=self.boottime_ns)

    def rpc_arm(self, delay_ms, burst=None):
        return bridge_rpc.arm(delay_ms, self.router_sock, burst=burst)

    def debug_probe(self):
        return mcuprobe.DebugProbe(self.openocd, clock=self.boottime_ns)

    def router_ttys(self):
        """The tty devices the router process holds open, by name: {'ttyHS1'} on the image of 2026-11-16."""
        ttys = set()
        for comm in self.proc.glob('[0-9]*/comm'):
            if self.read(comm) != ROUTER:
                continue
            for fd in (comm.parent / 'fd').glob('*'):
                try:
                    dev = os.readlink(fd)
                except OSError:
                    continue
                if dev.startswith('/dev/tty'):
                    ttys.add(dev[len('/dev/'):])
        return ttys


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


def linux_state(target):
    """The boot ID and the suspend counters, read around an awake interval."""
    return {'boot_id': target.read(target.proc / 'sys' / 'kernel' / 'random' / 'boot_id'),
            'suspend_stats': suspend_stats(target)}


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
            'suspend_refusal': next((r for r in recs if 'error' in r), None),  # suspend.py's own words (issue #28)
            'estimated_suspended_s': after.get('estimated_suspended_s') if after else None}


def judge_awake(awake, error, restored):
    """The Linux-side checks of an awake interval (issue #99), in place of REQ-017's: nothing was suspended."""
    before, after = awake['linux_before'], awake['linux_after']

    def counts(state):
        try:
            return int(state['suspend_stats']['success']), int(state['suspend_stats']['fail'])
        except (KeyError, TypeError, ValueError):
            return None

    checks = {
        'wrapper_completed': error is None,
        'sleep_selection_restored': restored,
        'interval_completed': awake['waited_s'] == awake['awake_s'],
        'same_boot': bool(before and after and before['boot_id'] and before['boot_id'] == after['boot_id']),
        'stayed_awake': bool(before and after and counts(before) is not None and counts(before) == counts(after)),
    }
    if awake['command_asked']:
        c = awake['command']
        checks['awake_command_exit_zero'] = bool(c and c['exit_status'] == 0)
    return {'pass': all(checks.values()), 'checks': checks, 'error': error, 'estimated_suspended_s': None}


def mcu_requested(args):
    return bool(args.probe or args.arm_ms is not None or args.expect_no_wake or args.uart_wakeup)


def clock_tolerance(linux_ms, fixed_ms, rate_ppm):
    """How far the two clocks may part over this much of Linux's time: a fixed part and a rate of the interval."""
    return fixed_ms + rate_ppm * max(linux_ms, 0) / 1e6


def clock_checks(before, after, fixed_ms, rate_ppm):
    """(not backwards, advanced within tolerance, the figures) for one source's two readings.

    Each reading carries Linux's CLOCK_BOOTTIME just before and just after it, and the
    tick word as read first and last; the midpoints of each pair are compared. The
    figures carry the rate measured, the microcontroller's elapsed time less Linux's
    in ppm of Linux's (negative: the microcontroller's advanced less), or null when
    Linux's did not advance. It says how far the clocks part, not which is off.
    """
    if not (before and after and before.get('ok') and after.get('ok')):
        return False, False, None

    def mid(pair):
        return (pair[0] + pair[1]) / 2

    linux_ms = (mid(after['boottime_ns']) - mid(before['boottime_ns'])) / 1e6
    mcu_ms = mid(after['millis']) - mid(before['millis'])
    diff = mcu_ms - linux_ms
    bound = clock_tolerance(linux_ms, fixed_ms, rate_ppm)
    figures = {'linux_elapsed_ms': round(linux_ms, 1), 'mcu_elapsed_ms': round(mcu_ms, 1),
               'difference_ms': round(diff, 1), 'rate_ppm': round(diff / linux_ms * 1e6, 1) if linux_ms > 0 else None,
               'tolerance_ms': round(bound, 1), 'tolerance_fixed_ms': fixed_ms, 'tolerance_rate_ppm': rate_ppm}
    return after['millis'][0] >= before['millis'][1], abs(diff) <= bound, figures


def judge_mcu(args, mcu, suspended_s):
    """The checks the microcontroller and UART options add, each named, and what they were judged on.

    Every check is false unless what it needs was read: an option that was asked for and
    could not be carried out fails its check, and nothing falls back to a trial without it.
    """
    checks, report = {}, {}
    if args.probe:
        report['reset_detection'] = RESET_DETECTION
        report['probes'] = {}
    for src in args.probe:
        before, after = mcu['probes'][src].get('before'), mcu['probes'][src].get('after')
        not_backwards, advanced, figures = clock_checks(before, after, args.clock_tolerance_ms,
                                                        args.clock_tolerance_ppm)
        checks[src + '_probe_before'] = bool(before and before.get('ok'))
        checks[src + '_probe_after'] = bool(after and after.get('ok'))
        checks[src + '_clock_not_backwards'] = not_backwards
        checks[src + '_clock_advanced'] = advanced
        report['probes'][src] = {'before': before, 'after': after, 'clock': figures,
                                 'reset_inferred': None if figures is None else not (not_backwards and advanced)}
        if src == 'rpc':
            report['probes'][src]['wait'] = mcu['rpc_wait']  # None: the trial stopped before it was read
            if args.mode == AWAKE:
                report['probes'][src]['wait_after'] = mcu['rpc_wait_after']
    timed = isinstance(suspended_s, (int, float)) and not isinstance(suspended_s, bool)
    backstop = None if args.mode == AWAKE else args.alarm_s - args.wake_margin_s  # no alarm when awake
    if args.arm_ms is not None:
        arm = mcu['arm']
        before, after = mcu['probes']['rpc'].get('before'), mcu['probes']['rpc'].get('after')
        checks['mcu_armed'] = bool(arm and arm['armed'])
        checks['mcu_fired_once'] = bool(before and after and before.get('ok') and after.get('ok')
                                        and after['fired'] == before['fired'] + 1)
        report['arm'] = arm
    if args.expect_no_wake:
        checks['slept_to_backstop'] = timed and suspended_s >= backstop
    elif args.arm_ms is not None:
        checks['woke_before_backstop'] = timed and suspended_s <= backstop
    if args.arm_ms is not None or args.expect_no_wake:
        report['backstop'] = {'alarm_s': args.alarm_s, 'margin_s': args.wake_margin_s, 'limit_s': backstop}
    if args.uart_wakeup:
        u = mcu['uart']
        checks['uart_wakeup_set'] = bool(u and u['read_back'] == args.uart_wakeup)
        checks['uart_wakeup_restored'] = u is None or u['end'] == u['found']  # None: never reached, never changed
        report['uart_wakeup'] = u
    return checks, report


def read_probe(src, target, mcu):
    if src == 'rpc':
        return target.rpc_state()
    return target.debug_probe().read(mcu['debug_addr'])


def waited_rpc_reading(args, target, mcu, log, phase='before'):
    """A reading over RPC, made again while the sketch has not registered yet (issue #78).

    The one before the suspend or the interval, and in the mode awake the one after it too (issue #99): a sketch
    reset in the interval registers again. Bounded by the sleeps between tries, which add up to --rpc-wait-s at
    most, so it ends whatever the clocks do. What the wait took is kept in mcu['rpc_wait'] (mcu['rpc_wait_after']
    after) and, when there was a second try, logged as `rpc_wait` with its phase.
    """
    reading, tries, slept, first = target.rpc_state(), 1, 0.0, None
    while bridge_rpc.unregistered(reading) and slept < args.rpc_wait_s:
        first = first or {'failure': reading['failure'], 'detail': reading['detail']}
        step = min(RPC_WAIT_STEP_S, args.rpc_wait_s - slept)
        target.sleep(step)
        slept += step
        reading, tries = target.rpc_state(), tries + 1
    mcu['rpc_wait' if phase == 'before' else 'rpc_wait_after'] = wait = {
        'tries': tries, 'slept_s': round(slept, 3), 'limit_s': args.rpc_wait_s, 'first_failure': first}
    if tries > 1:
        log('rpc_wait', phase=phase, ok=reading['ok'], failure=reading['failure'], **wait)
    return reading


def before_suspend(args, target, mcu, log):
    """Probes, the UART's wakeup attribute and the arm, in that order. Raises StopBeforeSuspend."""
    for src in args.probe:
        if src == 'debug' and mcu['debug_addr'] is None:
            try:
                mcu['debug_addr'] = target.debug_probe().locate()
            except mcuprobe.ProbeFailure as e:
                reading = {'source': 'debug', 'ok': False, 'failure': e.failure, 'detail': e.detail}
                mcu['probes'][src]['before'] = reading
                log('probe', phase='before', **reading)
                raise StopBeforeSuspend('debug probe not located: %s: %s' % (e.failure, e.detail))
            log('probe_located', addr='0x%08x' % mcu['debug_addr'])
        reading = waited_rpc_reading(args, target, mcu, log) if src == 'rpc' else read_probe(src, target, mcu)
        mcu['probes'][src]['before'] = reading
        log('probe', phase='before', **reading)
        if not reading['ok']:
            waited = mcu['rpc_wait'] if src == 'rpc' else None
            after = (' (after %d tries over %g s)' % (waited['tries'], waited['slept_s'])
                     if waited and waited['tries'] > 1 else '')
            raise StopBeforeSuspend('%s probe before the suspend: %s: %s%s'
                                    % (src, reading['failure'], reading['detail'], after))
    if args.uart_wakeup:
        set_uart_wakeup(args, target, mcu, log)
    if args.arm_ms is not None:
        arm = target.rpc_arm(args.arm_ms, args.arm_burst)
        mcu['arm'] = arm
        log('arm', **arm)
        if not arm['armed']:
            raise StopBeforeSuspend('the microcontroller was not armed: %s: %s'
                                    % (arm['meaning'] or arm['failure'], arm['detail']))


def set_uart_wakeup(args, target, mcu, log):
    u = {'tty': None, 'path': args.uart_wakeup_path, 'found': None, 'requested': args.uart_wakeup,
         'read_back': None, 'end': None}
    mcu['uart'] = u
    if u['path'] is None:
        ttys = target.router_ttys()
        if len(ttys) != 1:
            log('uart_wakeup', **u)
            raise StopBeforeSuspend('the router\'s tty: %s' % (', '.join(sorted(ttys)) + ': more than one' if ttys
                                                               else 'no %s process holding a tty' % ROUTER))
        u['tty'] = ttys.pop()
        u['path'] = str(target.sys / 'class' / 'tty' / u['tty'] / 'power' / 'wakeup')
    u['found'] = target.read(u['path'])
    if u['found'] is None:
        log('uart_wakeup', **u)
        raise StopBeforeSuspend('%s cannot be read' % u['path'])
    target.write(u['path'], args.uart_wakeup + '\n')
    u['read_back'] = target.read(u['path'])
    log('uart_wakeup', **u)
    if u['read_back'] != args.uart_wakeup:
        raise StopBeforeSuspend('%s reads %r after writing %r' % (u['path'], u['read_back'], args.uart_wakeup))


def restore_uart_wakeup(target, mcu, log):
    u = mcu['uart']
    if not u or u['found'] is None:
        return
    if target.read(u['path']) != u['found']:
        try:
            target.write(u['path'], u['found'] + '\n')
        except OSError as e:
            log('uart_wakeup_restore_failed', detail='%s: %s' % (type(e).__name__, e))
    u['end'] = target.read(u['path'])


def run_recorded(argv, target, out, name, limit_s, log):
    """One command, its output in --out as `name`.out and .err; one that cannot start or does not end is recorded."""
    c = {'argv': argv, 'exit_status': None, 'failure': None, 'detail': None, 'limit_s': limit_s,
         'boottime_ns': [target.boottime_ns(), None]}
    log(name + '_started', argv=argv)
    with open(out / (name + '.out'), 'w') as so, open(out / (name + '.err'), 'w') as se:
        try:
            c['exit_status'] = target.run_command(argv, so, se, limit_s)
        except subprocess.TimeoutExpired:
            c.update(failure='timeout', detail='killed after %d s' % limit_s)
        except OSError as e:
            c.update(failure='not-started', detail='%s: %s' % (type(e).__name__, e))
    c['boottime_ns'][1] = target.boottime_ns()
    log(name, **c)
    return c


def load_qcom_stats(target, out, load, log):
    """--load-qcom-stats. Raises StopBeforeSuspend: a trial asked to load it is not run without."""
    c = load['command'] = run_recorded(list(MODPROBE), target, out, 'modprobe', MODPROBE_LIMIT_S, log)
    if c['exit_status'] != 0:
        raise StopBeforeSuspend('qcom_stats was not loaded: %s'
                                % (c['detail'] or 'modprobe exit status %s' % c['exit_status']))


def awake_interval(args, target, out, awake, log):
    """The interval with Linux awake: the command, if there is one, then --awake-s in steps, each logged."""
    if args.awake_command:
        awake['command'] = run_recorded(shlex.split(args.awake_command), target, out, 'awake_command',
                                        AWAKE_COMMAND_LIMIT_S, log)
    awake['waited_s'] = wait_in_steps(target, args.awake_s, 'awake', log)


def wait_in_steps(target, seconds, event, log):
    """Wait `seconds` in steps of OBSERVE_STEP_S, logging each with the USB controller's state; returns the time."""
    waited = 0
    while waited < seconds:
        step = min(OBSERVE_STEP_S, seconds - waited)
        target.sleep(step)
        waited += step
        log(event, after_s=waited, usb_state=usb_state(target))
    return waited


def suspend_interval(args, target, out, sleep_stats, log):
    """The RTC alarm, the suspend and the observation afterwards. Returns suspend.py's exit status.

    The sleep counters are read into `sleep_stats` next to the suspend on both sides, so that as little awake
    time as can be is counted between the two (issue #153).
    """
    alarm = target.sys / 'class' / 'rtc' / 'rtc0' / 'wakealarm'
    target.write(alarm, '0\n')
    target.write(alarm, '+%d\n' % args.alarm_s)
    log('alarm_armed', wakealarm=target.read(alarm))
    sleep_stats['before'] = sleepstats.read(target.sys)
    log('sleep_stats', phase='before', **sleep_stats['before'])
    with open(out / 'suspend.json', 'w') as so, open(out / 'suspend.err', 'w') as se:
        exit_status = target.run_suspend(args.mode, so, se)
    sleep_stats['after'] = sleepstats.read(target.sys)
    log('suspend_returned', exit_status=exit_status, suspend_stats=suspend_stats(target),
        usb_state=usb_state(target))
    log('sleep_stats', phase='after', **sleep_stats['after'])
    wait_in_steps(target, args.observe_s, 'observe', log)
    return exit_status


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
    original = selected(target.read(power / 'mem_sleep'))
    extras = mcu_requested(args)
    mcu = {'probes': {src: {} for src in args.probe}, 'debug_addr': args.probe_addr, 'arm': None, 'uart': None,
           'rpc_wait': None, 'rpc_wait_after': None}
    awake = None if args.mode != AWAKE else {
        'awake_s': args.awake_s, 'waited_s': 0, 'command_asked': args.awake_command is not None, 'command': None,
        'linux_before': None, 'linux_after': None}
    sleep_stats = {'before': None, 'after': None}
    load = {'command': None}
    start = dict(mode=args.mode, alarm_s=args.alarm_s, mem_sleep=target.read(power / 'mem_sleep'),
                 usb_state=usb_state(target))
    if extras:
        start['options'] = {k: getattr(args, k) for k in ('probe', 'probe_addr', 'clock_tolerance_ms',
                                                         'clock_tolerance_ppm', 'arm_ms', 'arm_burst', 'expect_no_wake',
                                                         'wake_margin_s', 'uart_wakeup', 'uart_wakeup_path',
                                                         'rpc_wait_s', 'awake_s', 'awake_command')}
    if args.load_qcom_stats:
        start['load_qcom_stats'] = True
    log('start', **start)
    exit_status = error = stopped = None
    try:
        if awake:
            awake['linux_before'] = linux_state(target)
            log('linux_before', **awake['linux_before'])
        if args.load_qcom_stats:  # first: an arm's countdown must not be spent on it
            load_qcom_stats(target, out, load, log)
        if extras:
            before_suspend(args, target, mcu, log)
        if awake:
            awake_interval(args, target, out, awake, log)
        else:
            exit_status = suspend_interval(args, target, out, sleep_stats, log)
        for src in args.probe:  # after the observation, as on 2026-11-16, so the links have had time to return
            if awake and src == 'rpc':  # a sketch reset in the interval registers again (issue #99)
                reading = waited_rpc_reading(args, target, mcu, log, phase='after')
            else:
                reading = read_probe(src, target, mcu)
            mcu['probes'][src]['after'] = reading
            log('probe', phase='after', **reading)
    except StopBeforeSuspend as e:  # not the wrapper's failure: the trial could not be what was asked
        stopped = str(e)
        log('stopped_before_suspend', detail=stopped)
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
        restore_uart_wakeup(target, mcu, log)
    if awake:
        awake['linux_after'] = linux_state(target)
        log('linux_after', **awake['linux_after'])
    usb_end = usb_state(target)
    restored = original is None or selected(target.read(power / 'mem_sleep')) == original
    if awake:
        verdict = judge_awake(awake, error, restored)
    else:
        verdict = judge(records(out / 'suspend.json'), exit_status, error, restored)
    if extras:
        checks, report = judge_mcu(args, mcu, verdict['estimated_suspended_s'])
        verdict['checks'].update(checks)
        verdict.update(stopped_before_suspend=stopped, mcu=report)
    if args.load_qcom_stats:
        c = load['command']
        verdict['checks']['qcom_stats_loaded'] = bool(c and c['exit_status'] == 0)
        verdict['stopped_before_suspend'] = stopped
    verdict['pass'] = all(verdict['checks'].values())
    if awake:
        verdict['awake'] = {k: awake[k] for k in ('awake_s', 'waited_s', 'command', 'linux_before', 'linux_after')}
    else:
        verdict['sleep_states'] = sleepstats.rose(sleep_stats['before'], sleep_stats['after'])
    verdict = log('verdict', mode=args.mode, usb_state_end=usb_end,
                  mem_sleep_end=target.read(power / 'mem_sleep'), **verdict)
    print(json.dumps(verdict), flush=True)
    if args.reboot_if_usb_lost and usb_end != 'configured':
        log('reboot', reason='usb_state_end is %r, not configured' % (usb_end,))
        target.reboot()
    return 0 if verdict['pass'] else 1


def _address(text):
    return int(text, 0)


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('mode', choices=['deep', 's2idle', AWAKE],
                   help='a suspend to deep or s2idle, or %s: an interval with Linux awake, no suspend' % AWAKE)
    p.add_argument('--out', required=True, help='new directory for this trial; must not exist')
    p.add_argument('--alarm-s', type=int, help='RTC alarm, seconds from now (default %d)' % ALARM_S)
    p.add_argument('--observe-s', type=int,
                   help='watch the USB controller this long afterwards (default %d)' % OBSERVE_S)
    p.add_argument('--reboot-if-usb-lost', action='store_true',
                   help='reboot when the USB device controller is not configured at the end')
    p.add_argument('--load-qcom-stats', action='store_true',
                   help='run `%s` before the suspend, for the RPM\'s sleep counters; the module is left loaded'
                        % ' '.join(MODPROBE))
    m =p.add_argument_group('the microcontroller (each off by default)')
    m.add_argument('--probe', action='append', choices=['debug', 'rpc'],
                   help='read the sketch\'s clock before and after the suspend this way; may be given twice')
    m.add_argument('--probe-addr', type=_address,
                   help='the debug probe block\'s address from a locate in this boot of the microcontroller; '
                        'without it the trial scans SRAM first, about a minute')
    m.add_argument('--clock-tolerance-ms', type=float, default=CLOCK_TOLERANCE_MS,
                   help='the fixed part of how far the microcontroller\'s elapsed time may differ from Linux\'s '
                        '(default %d)' % CLOCK_TOLERANCE_MS)
    m.add_argument('--clock-tolerance-ppm', type=float, default=CLOCK_TOLERANCE_PPM,
                   help='the part that grows with the interval, in ppm of Linux\'s elapsed time (default %d, twice '
                        'the rate measured on one unit; 0 for the fixed part alone)' % CLOCK_TOLERANCE_PPM)
    m.add_argument('--arm-ms', type=int,
                   help='arm the Bridge sketch\'s countdown over RPC this long before its wake; needs --probe rpc')
    m.add_argument('--arm-burst', type=int,
                   help='with --arm-ms: the notifications the countdown sends when it fires, %d to %d, through '
                        'eel_arm_burst (default: eel_arm, which sends %d)'
                        % (bridge_rpc.BURST_MIN, bridge_rpc.BURST_MAX, bridge_rpc.BURST))
    m.add_argument('--expect-no-wake', action='store_true',
                   help='the control: Linux must sleep until the RTC alarm, less the margin')
    m.add_argument('--wake-margin-s', type=float,
                   help='a wake counts as before the RTC alarm when it is this much earlier (default %g)'
                        % WAKE_MARGIN_S)
    m.add_argument('--uart-wakeup', choices=['enabled', 'disabled'],
                   help='set the router UART\'s power/wakeup for the trial and put back the value found')
    m.add_argument('--uart-wakeup-path',
                   help='that attribute\'s path; by default found from the tty the %s process holds' % ROUTER)
    m.add_argument('--rpc-wait-s', type=float,
                   help='with --probe rpc: how long the first reading waits, trying once a second, while the sketch '
                        'has not registered with the router yet; 0 for one try (default %d)' % RPC_WAIT_S)
    m.add_argument('--router-sock', default=bridge_rpc.SOCK, help='default %s' % bridge_rpc.SOCK)
    m.add_argument('--openocd', default=mcuprobe.OPENOCD, help='OpenOCD command line (default: the board\'s)')
    w = p.add_argument_group('the mode %s (issue #99)' % AWAKE)
    w.add_argument('--awake-s', type=int,
                   help='how long to wait with Linux awake between the two readings, after the command '
                        '(default %d)' % AWAKE_S)
    w.add_argument('--awake-command',
                   help='run this once, with no shell, just after the first readings; it must end within %d s'
                        % AWAKE_COMMAND_LIMIT_S)
    a = p.parse_args(argv)
    a.probe = list(dict.fromkeys(a.probe or []))
    if a.mode == AWAKE:
        given = [flag for flag, value in (('--alarm-s', a.alarm_s), ('--observe-s', a.observe_s),
                                          ('--wake-margin-s', a.wake_margin_s), ('--arm-ms', a.arm_ms),
                                          ('--uart-wakeup', a.uart_wakeup)) if value is not None]
        if a.expect_no_wake:
            given.append('--expect-no-wake')
        if a.load_qcom_stats:
            given.append('--load-qcom-stats')
        if given:
            p.error('%s: nothing is suspended in the mode %s' % (', '.join(given), AWAKE))
        if not a.probe:
            p.error('the mode %s needs --probe: the interval is judged on the microcontroller\'s clock' % AWAKE)
        a.awake_s = AWAKE_S if a.awake_s is None else a.awake_s
        if not 1 <= a.awake_s <= AWAKE_MAX_S:
            p.error('--awake-s must be from 1 to %d' % AWAKE_MAX_S)
        if a.awake_command is not None:
            try:
                words = shlex.split(a.awake_command)
            except ValueError as e:
                p.error('--awake-command: %s' % e)
            if not words:
                p.error('--awake-command is empty')
    else:
        if a.awake_s is not None or a.awake_command is not None:
            p.error('--awake-s and --awake-command need the mode %s' % AWAKE)
        a.alarm_s = ALARM_S if a.alarm_s is None else a.alarm_s
        a.observe_s = OBSERVE_S if a.observe_s is None else a.observe_s
        a.wake_margin_s = WAKE_MARGIN_S if a.wake_margin_s is None else a.wake_margin_s
        if a.alarm_s < 5:
            p.error('--alarm-s below 5 can fire before the suspend is entered')
    if a.probe_addr is not None and 'debug' not in a.probe:
        p.error('--probe-addr needs --probe debug')
    if not (math.isfinite(a.clock_tolerance_ms) and a.clock_tolerance_ms > 0):
        p.error('--clock-tolerance-ms must be a number above 0')
    if not (math.isfinite(a.clock_tolerance_ppm) and 0 <= a.clock_tolerance_ppm < 1e6):
        p.error('--clock-tolerance-ppm must be a number from 0 to below 1000000')
    if a.wake_margin_s is not None and not (math.isfinite(a.wake_margin_s) and 0 < a.wake_margin_s < a.alarm_s):
        p.error('--wake-margin-s must be above 0 and below --alarm-s')
    if a.arm_ms is not None:
        if 'rpc' not in a.probe:
            p.error('--arm-ms needs --probe rpc: whether the countdown fired is read over RPC')
        if not bridge_rpc.ARM_MIN_MS <= a.arm_ms <= bridge_rpc.ARM_MAX_MS:
            p.error('--arm-ms must be from %d to %d, as the sketch accepts' % (bridge_rpc.ARM_MIN_MS,
                                                                                bridge_rpc.ARM_MAX_MS))
        if a.arm_ms / 1000 >= a.alarm_s - a.wake_margin_s:
            p.error('--arm-ms must fall before --alarm-s less --wake-margin-s, or a wake cannot be told '
                    'from the backstop')
    if a.arm_burst is not None:
        if a.arm_ms is None:
            p.error('--arm-burst needs --arm-ms')
        if not bridge_rpc.BURST_MIN <= a.arm_burst <= bridge_rpc.BURST_MAX:
            p.error('--arm-burst must be from %d to %d, as the sketch accepts' % (bridge_rpc.BURST_MIN,
                                                                                   bridge_rpc.BURST_MAX))
    if a.uart_wakeup_path and not a.uart_wakeup:
        p.error('--uart-wakeup-path needs --uart-wakeup')
    if a.rpc_wait_s is not None and 'rpc' not in a.probe:
        p.error('--rpc-wait-s needs --probe rpc')
    if a.rpc_wait_s is None:
        a.rpc_wait_s = RPC_WAIT_S if 'rpc' in a.probe else 0
    if not (math.isfinite(a.rpc_wait_s) and 0 <= a.rpc_wait_s <= 300):
        p.error('--rpc-wait-s must be a number from 0 to 300')
    try:
        shlex.split(a.openocd)
    except ValueError as e:
        p.error('--openocd: %s' % e)
    return a


def main(argv=None):
    args = parse(argv)
    if os.geteuid() != 0:
        raise SystemExit('Run via sudo')
    return run(args, Target(router_sock=args.router_sock, openocd=args.openocd))


if __name__ == '__main__':
    sys.exit(main())
