"""target/trial.py's microcontroller and UART options, against fakes (issues #55, #57).

McuTarget extends test_trial's FakeTarget with what the new options touch: the
debug-port probe (located and read), the probe over RPC, the arm over RPC, the
router's process and tty in a fake /proc, and the tty's `power/wakeup`
attribute in the fake /sys. Readings are made up, in the shape
`mcuprobe.read` and `bridge_rpc.state` return; the figures are chosen to sit
near what the board gave on 2026-11-16, not taken from it. Nothing here is the
STM32, the Bridge, the router or the kernel.
"""
import contextlib
import io
import json
import math
import os
import pathlib
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_trial import FakeTarget, trial  # noqa: E402
from test_bridge_rpc import FakeRouter, short_tmpdir, state_reply  # noqa: E402

LINUX = ['wrapper_completed', 'sleep_selection_restored', 'suspend_exit_zero', 'after_record', 'same_boot',
         'suspended_positive', 'success_rose_by_one', 'fail_unchanged']
ADDR = 0x2003A1C0


def reading(src, t_s, millis, fired=0, ok=True, span_ms=6, failure=None):
    if not ok:
        return {'source': src, 'ok': False, 'failure': failure or 'openocd-failed', 'detail': 'made up',
                'boottime_ns': [int(t_s * 1e9), int(t_s * 1e9) + 10 ** 6]}
    t = int(t_s * 1e9)
    return {'source': src, 'ok': True, 'failure': None, 'detail': None, 'boottime_ns': [t, t + span_ms * 10 ** 6],
            'millis': [millis, millis + span_ms], 'loops': 1000, 'fired': fired, 'variant': 2 if src == 'rpc' else 1}


def good(src, **after):
    """A before and an after 27 s apart on both clocks; `after` overrides the after-reading's arguments."""
    base = {'rpc': (100.0, 50000, 3), 'debug': (101.0, 51000, 3)}[src]
    a = dict(t_s=base[0] + 27, millis=base[1] + 27000, fired=base[2] + 1)
    a.update(after)
    return [reading(src, *base), reading(src, **a)]


def arm_answer(code=1):
    meaning = {1: 'armed', 0: 'busy', -1: 'out-of-range', -2: 'burst-out-of-range'}[code]
    return {'delay_ms': 20000, 'armed': code == 1, 'code': code, 'meaning': meaning, 'failure': None, 'detail': None}


class McuTarget(FakeTarget):
    def __init__(self, root, *, rpc=None, debug=None, locate=ADDR, arm=None, ttys=('ttyHS1',), uart='disabled',
                 uart_sticks=True, uart_restore_error=None, **outcome):
        super().__init__(root, **outcome)
        self.rpc_readings = list(rpc if rpc is not None else good('rpc'))
        self.debug_readings = list(debug if debug is not None else good('debug'))
        self.locate_result, self.arm_result = locate, arm or arm_answer(1)
        self.uart_sticks, self.uart_restore_error = uart_sticks, uart_restore_error
        self.events, self.uart_at_suspend, self.uart_writes = [], None, []
        self.uart = root / 'sys/class/tty/ttyHS1/power/wakeup'
        self.uart.parent.mkdir(parents=True, exist_ok=True)
        self.uart.write_text(uart + '\n')
        for pid, tty in zip((812, 813), ttys):
            fd = root / 'proc' / str(pid) / 'fd'
            fd.mkdir(parents=True)
            (fd.parent / 'comm').write_text(trial.ROUTER + '\n')
            os.symlink('/dev/null', str(fd / '0'))
            os.symlink('/dev/' + tty, str(fd / '5'))
        other = root / 'proc/900'
        (other / 'fd').mkdir(parents=True)
        (other / 'comm').write_text('getty\n')
        os.symlink('/dev/ttyMSM0', str(other / 'fd' / '0'))

    def received(self, path, text):
        p = pathlib.Path(path)
        if p.name == 'wakealarm':
            self.events.append('alarm')
        if p.name == 'wakeup':
            self.events.append('uart ' + text.strip())
            self.uart_writes.append(text.strip())
            if len(self.uart_writes) > 1 and self.uart_restore_error:
                raise self.sysfs.refusal(self.uart_restore_error)
            if not self.uart_sticks:
                return
        super().received(path, text)

    def run_suspend(self, mode, stdout, stderr):
        self.events.append('suspend')
        self.uart_at_suspend = self.read(self.uart)
        return super().run_suspend(mode, stdout, stderr)

    def rpc_state(self):
        self.events.append('rpc_state')
        return self.rpc_readings.pop(0)

    def rpc_arm(self, delay_ms, burst=None):
        self.events.append('arm %d' % delay_ms + ('' if burst is None else ' burst %d' % burst))
        method = 'eel_arm' if burst is None else 'eel_arm_burst'
        return dict(self.arm_result, method=method, delay_ms=delay_ms, burst=20 if burst is None else burst)

    def debug_probe(self):
        return FakeDebug(self)


class FakeDebug:
    def __init__(self, target):
        self.t = target

    def locate(self):
        self.t.events.append('locate')
        if isinstance(self.t.locate_result, Exception):
            raise self.t.locate_result
        return self.t.locate_result

    def read(self, addr):
        self.t.events.append('debug_read 0x%08x' % addr)
        return dict(self.t.debug_readings.pop(0), addr='0x%08x' % addr)


ALL = ['--probe', 'debug', '--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60', '--uart-wakeup', 'enabled']


class McuTrialCase(unittest.TestCase):
    """One trial against McuTarget, and what it wrote; no tests of its own, so other files can build on it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(lambda: self.tmp.cleanup())
        self.root = pathlib.Path(self.tmp.name)

    def trial(self, argv=(), **kw):
        target = McuTarget(self.root, **kw)
        out = self.root / 'out'
        args = trial.parse(['s2idle', '--out', str(out), *argv])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = trial.run(args, target)
        log = [json.loads(line) for line in (out / 'trial.ndjson').read_text().splitlines()]
        verdict = json.loads(buf.getvalue())
        self.assertEqual(verdict, log[-1])
        return status, verdict, log, target

    def fresh(self):
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def failed(self, verdict):
        return {k for k, ok in verdict['checks'].items() if not ok}


class McuTrialTest(McuTrialCase):
    def test_no_option_leaves_the_trial_as_it_was(self):
        _, verdict, log, target = self.trial()
        self.assertEqual(list(verdict['checks']), LINUX)
        self.assertNotIn('mcu', verdict)
        self.assertNotIn('stopped_before_suspend', verdict)
        self.assertNotIn('options', log[0])
        self.assertEqual(target.events, ['alarm', 'alarm', 'suspend'])
        self.assertEqual(target.uart_writes, [])

    def test_everything_asked_for_and_had_passes(self):
        status, verdict, log, target = self.trial(ALL)
        self.assertEqual(status, 0)
        self.assertTrue(verdict['pass'])
        self.assertEqual(list(verdict['checks']), LINUX + [
            'debug_probe_before', 'debug_probe_after', 'debug_clock_not_backwards', 'debug_clock_advanced',
            'rpc_probe_before', 'rpc_probe_after', 'rpc_clock_not_backwards', 'rpc_clock_advanced',
            'mcu_armed', 'mcu_fired_once', 'woke_before_backstop', 'uart_wakeup_set', 'uart_wakeup_restored'])
        self.assertIsNone(verdict['stopped_before_suspend'])
        self.assertEqual(verdict['mcu']['reset_detection'], trial.RESET_DETECTION)
        self.assertIn('clock going backwards', verdict['mcu']['reset_detection'])
        clock = verdict['mcu']['probes']['debug']['clock']
        self.assertEqual((clock['linux_elapsed_ms'], clock['mcu_elapsed_ms'], clock['difference_ms']),
                         (27000.0, 27000.0, 0.0))
        self.assertEqual((clock['rate_ppm'], clock['tolerance_ms'], clock['tolerance_fixed_ms'],
                          clock['tolerance_rate_ppm']), (0.0, 554.0, 500, 2000))
        self.assertEqual(verdict['mcu']['backstop'], {'alarm_s': 60, 'margin_s': 5, 'limit_s': 55})
        self.assertEqual(log[0]['options']['probe'], ['debug', 'rpc'])

    def test_the_order_of_things(self):
        # Probes, then the UART attribute, then the arm, then the backstop, then the suspend;
        # afterwards the probes again and the attribute put back.
        _, _, log, target = self.trial(ALL)
        self.assertEqual(target.events, [
            'locate', 'debug_read 0x2003a1c0', 'rpc_state', 'uart enabled', 'arm 20000', 'alarm', 'alarm',
            'suspend', 'debug_read 0x2003a1c0', 'rpc_state', 'uart disabled'])
        types = [r['type'] for r in log]
        self.assertLess(max(i for i, t in enumerate(types) if t == 'observe'),
                        min(i for i, r in enumerate(log) if r.get('phase') == 'after'))

    def test_the_uart_attribute_is_set_for_the_suspend_and_put_back(self):
        _, verdict, _, target = self.trial(ALL)
        self.assertEqual(target.uart_at_suspend, 'enabled')
        self.assertEqual(target.read(target.uart), 'disabled')
        u = verdict['mcu']['uart_wakeup']
        self.assertEqual((u['tty'], u['found'], u['read_back'], u['end']), ('ttyHS1', 'disabled', 'enabled', 'disabled'))
        self.assertTrue(u['path'].endswith('sys/class/tty/ttyHS1/power/wakeup'))

    def test_a_value_already_set_is_not_written_back(self):
        _, verdict, _, target = self.trial(['--uart-wakeup', 'enabled'], uart='enabled')
        self.assertTrue(verdict['pass'])
        self.assertEqual(target.uart_writes, ['enabled'])

    def test_a_refused_write_of_the_attribute_is_asked_for_once(self):
        # Issue #54: the fake counts each write(2) it receives; the refused restore is the second and the last.
        _, verdict, log, target = self.trial(['--uart-wakeup', 'enabled'],
                                             uart_restore_error=OSError(5, 'Input/output error'))
        self.assertIn('uart_wakeup_restore_failed', [r['type'] for r in log])
        uart = target.sysfs.rel(target.uart)
        self.assertEqual([w for w in target.sysfs.log if w[0] == uart], [(uart, 'enabled\n'), (uart, 'disabled\n')])
        self.assertEqual(target.sysfs.fds, {})

    def test_the_path_can_be_given(self):
        other = self.root / 'elsewhere' / 'wakeup'
        other.parent.mkdir()
        other.write_text('disabled\n')
        _, verdict, _, target = self.trial(['--uart-wakeup', 'enabled', '--uart-wakeup-path', str(other)], ttys=())
        self.assertTrue(verdict['pass'], verdict['checks'])
        self.assertIsNone(verdict['mcu']['uart_wakeup']['tty'])
        self.assertEqual(target.read(other), 'disabled')
        self.assertEqual(target.read(target.uart), 'disabled')
        self.assertEqual(target.uart_writes, ['enabled', 'disabled'])

    def test_an_address_given_is_not_searched_for(self):
        _, verdict, _, target = self.trial(['--probe', 'debug', '--probe-addr', '0x20001000'])
        self.assertTrue(verdict['pass'])
        self.assertNotIn('locate', target.events)
        self.assertEqual(target.events.count('debug_read 0x20001000'), 2)

    def test_each_new_check_can_fail(self):
        backwards = ['--probe', 'debug', '--clock-tolerance-ms', '1e9']
        cases = [
            ('debug clock 600 ms ahead', ALL, dict(debug=good('debug', millis=78600)),
             {'debug_clock_advanced'}),
            ('rpc clock 700 ms behind', ALL, dict(rpc=good('rpc', millis=76300)), {'rpc_clock_advanced'}),
            ('debug clock backwards', backwards, dict(debug=good('debug', millis=40000)),
             {'debug_clock_not_backwards'}),
            ('rpc clock backwards', ['--probe', 'rpc', '--clock-tolerance-ms', '1e9'],
             dict(rpc=good('rpc', millis=49000)), {'rpc_clock_not_backwards'}),
            ('a reset: the clock restarted', ['--probe', 'debug'], dict(debug=good('debug', millis=3000)),
             {'debug_clock_not_backwards', 'debug_clock_advanced'}),
            ('debug after unreadable', ALL, dict(debug=good('debug')[:1] + [reading('debug', 0, 0, ok=False)]),
             {'debug_probe_after', 'debug_clock_not_backwards', 'debug_clock_advanced'}),
            ('rpc after unreadable', ALL, dict(rpc=good('rpc')[:1] + [reading('rpc', 0, 0, ok=False)]),
             {'rpc_probe_after', 'rpc_clock_not_backwards', 'rpc_clock_advanced', 'mcu_fired_once'}),
            ('never fired', ALL, dict(rpc=good('rpc', fired=3)), {'mcu_fired_once'}),
            ('fired twice', ALL, dict(rpc=good('rpc', fired=5)), {'mcu_fired_once'}),
            ('slept to the backstop', ALL, dict(suspended_s=60.3), {'woke_before_backstop'}),
            ('woke with no wake expected', ['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60',
                                            '--expect-no-wake'], dict(suspended_s=19.2), {'slept_to_backstop'}),
            ('attribute not put back', ALL, dict(uart_restore_error=OSError(5, 'Input/output error')),
             {'uart_wakeup_restored'}),
        ]
        for name, argv, kw, want in cases:
            with self.subTest(name):
                self.fresh()
                status, verdict, _, _ = self.trial(argv, **kw)
                self.assertEqual(status, 1)
                self.assertFalse(verdict['pass'])
                self.assertEqual(self.failed(verdict), want)

    def test_the_control_passes_when_linux_sleeps_to_the_backstop(self):
        _, verdict, _, _ = self.trial(['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60',
                                       '--uart-wakeup', 'disabled', '--expect-no-wake'], suspended_s=60.29)
        self.assertTrue(verdict['pass'], self.failed(verdict))
        self.assertIn('slept_to_backstop', verdict['checks'])
        self.assertNotIn('woke_before_backstop', verdict['checks'])

    def test_no_wake_expected_needs_no_arm(self):
        _, verdict, _, target = self.trial(['--alarm-s', '20', '--expect-no-wake'], suspended_s=19.7)
        self.assertTrue(verdict['pass'])
        self.assertEqual(list(verdict['checks']), LINUX + ['slept_to_backstop'])
        self.assertEqual(target.events, ['alarm', 'alarm', 'suspend'])

    def test_a_burst_asked_for_is_the_arm_s_and_is_in_the_record(self):
        # Issue #98: --arm-burst reaches the arm, and the record says which call was made and with what count.
        status, verdict, log, target = self.trial(ALL + ['--arm-burst', '1'])
        self.assertEqual(status, 0)
        self.assertIn('arm 20000 burst 1', target.events)
        self.assertEqual((verdict['mcu']['arm']['method'], verdict['mcu']['arm']['burst']), ('eel_arm_burst', 1))
        self.assertEqual(log[0]['options']['arm_burst'], 1)
        self.assertEqual([r['burst'] for r in log if r['type'] == 'arm'], [1])
        self.fresh()
        _, verdict, log, target = self.trial(ALL)  # without it, eel_arm and the sketch's 20, as before
        self.assertIn('arm 20000', target.events)
        self.assertEqual((verdict['mcu']['arm']['method'], verdict['mcu']['arm']['burst']), ('eel_arm', 20))
        self.assertIsNone(log[0]['options']['arm_burst'])

    def test_what_cannot_be_had_before_the_suspend_stops_the_trial(self):
        # REQ-012's rule: a probe asked for and not had fails the trial; there is no trial without it.
        cases = [
            ('debug probe unreadable', dict(debug=[reading('debug', 0, 0, ok=False)]), 'debug_probe_before'),
            ('debug probe not found', dict(locate=trial.mcuprobe.ProbeFailure('probe-not-found', 'none live')),
             'debug_probe_before'),
            ('rpc probe unanswered', dict(rpc=[reading('rpc', 0, 0, ok=False, failure='timeout')]), 'rpc_probe_before'),
            ('a second arm refused', dict(arm=arm_answer(0)), 'mcu_armed'),
            ('a burst the sketch refuses', dict(arm=arm_answer(-2)), 'mcu_armed'),
            ('a sketch with no eel_arm_burst', dict(arm=dict(arm_answer(1), armed=False, code=None, meaning=None,
                                                             failure='remote-error',
                                                             detail="[2, 'method eel_arm_burst not available']")),
             'mcu_armed'),
            ('the attribute does not take', dict(uart_sticks=False), 'uart_wakeup_set'),
            ('no router running', dict(ttys=()), 'uart_wakeup_set'),
            ('two router ttys', dict(ttys=('ttyHS1', 'ttyHS2')), 'uart_wakeup_set'),
        ]
        for name, kw, check in cases:
            with self.subTest(name):
                self.fresh()
                status, verdict, log, target = self.trial(ALL, **kw)
                self.assertEqual(status, 1)
                self.assertFalse(verdict['pass'])
                self.assertFalse(verdict['checks'][check])
                self.assertTrue(verdict['stopped_before_suspend'])
                self.assertIn('stopped_before_suspend', [r['type'] for r in log])
                self.assertNotIn('suspend', target.events)
                self.assertNotIn('alarm', target.events)
                self.assertTrue(verdict['checks']['wrapper_completed'])
                self.assertTrue(verdict['checks']['sleep_selection_restored'])
                self.assertTrue(verdict['checks']['uart_wakeup_restored'])
                self.assertEqual(target.read(target.uart), 'disabled')
                self.assertFalse(verdict['checks']['suspend_exit_zero'])

    def test_two_router_ttys_are_not_chosen_between(self):
        # Both ttys have a wakeup attribute, so only the count can stop the trial.
        other = self.root / 'sys/class/tty/ttyHS2/power/wakeup'
        other.parent.mkdir(parents=True)
        other.write_text('disabled\n')
        _, verdict, _, target = self.trial(['--uart-wakeup', 'enabled'], ttys=('ttyHS1', 'ttyHS2'))
        self.assertIn('ttyHS1, ttyHS2: more than one', verdict['stopped_before_suspend'])
        self.assertEqual(target.uart_writes, [])

    def test_an_unreadable_attribute_stops_the_trial(self):
        _, verdict, _, target = self.trial(['--uart-wakeup', 'enabled', '--uart-wakeup-path',
                                            str(self.root / 'missing')])
        self.assertFalse(verdict['checks']['uart_wakeup_set'])
        self.assertIn('cannot be read', verdict['stopped_before_suspend'])
        self.assertEqual(target.uart_writes, [])

    def test_a_failure_of_the_wrapper_still_puts_the_attribute_back(self):
        _, verdict, _, target = self.trial(ALL, alarm_error=OSError(16, 'Device or resource busy'))
        self.assertFalse(verdict['checks']['wrapper_completed'])
        self.assertTrue(verdict['checks']['uart_wakeup_restored'])
        self.assertEqual(target.read(target.uart), 'disabled')

    def test_a_failed_suspend_with_probes_fails_and_still_reads_after(self):
        _, verdict, _, target = self.trial(['--probe', 'rpc'], exit_status=1, after=False, success_after=0)
        self.assertFalse(verdict['pass'])
        self.assertTrue(verdict['checks']['rpc_probe_after'])
        self.assertIsNone(verdict['stopped_before_suspend'])
        self.assertEqual(target.events.count('rpc_state'), 2)

    def test_the_same_probe_twice_is_one(self):
        _, verdict, _, target = self.trial(['--probe', 'rpc', '--probe', 'rpc'])
        self.assertEqual(target.events.count('rpc_state'), 2)
        self.assertEqual(sum(k.startswith('rpc_') for k in verdict['checks']), 4)


class ClockChecksTest(unittest.TestCase):
    def test_the_midpoints_are_compared(self):
        b = {'ok': True, 'boottime_ns': [0, 1000 * 10 ** 6], 'millis': [5000, 5010]}
        a = {'ok': True, 'boottime_ns': [30000 * 10 ** 6, 30400 * 10 ** 6], 'millis': [34700, 34710]}
        not_backwards, advanced, f = trial.clock_checks(b, a, 500, 0)
        self.assertTrue(not_backwards)
        self.assertTrue(advanced)
        self.assertEqual((f['linux_elapsed_ms'], f['mcu_elapsed_ms'], f['difference_ms']), (29700.0, 29700.0, 0.0))

    def test_the_tolerance_is_the_bound(self):
        b = {'ok': True, 'boottime_ns': [0, 0], 'millis': [0, 0]}
        for mcu_ms, want in ((1500, True), (1501, False), (500, True), (499, False)):
            a = {'ok': True, 'boottime_ns': [10 ** 9, 10 ** 9], 'millis': [mcu_ms, mcu_ms]}
            self.assertEqual(trial.clock_checks(b, a, 500, 0)[1], want, mcu_ms)

    def test_a_tick_that_did_not_move_is_not_backwards(self):
        b = {'ok': True, 'boottime_ns': [0, 0], 'millis': [7, 9]}
        self.assertTrue(trial.clock_checks(b, {'ok': True, 'boottime_ns': [0, 0], 'millis': [9, 9]}, 1, 0)[0])
        self.assertFalse(trial.clock_checks(b, {'ok': True, 'boottime_ns': [0, 0], 'millis': [8, 9]}, 1, 0)[0])

    def test_without_two_good_readings_nothing_passes(self):
        good_r = {'ok': True, 'boottime_ns': [0, 0], 'millis': [0, 0]}
        for b, a in ((None, good_r), (good_r, None), ({'ok': False}, good_r), (good_r, {'ok': False})):
            self.assertEqual(trial.clock_checks(b, a, 500, 0), (False, False, None))


class ParseTest(unittest.TestCase):
    def parse(self, *argv):
        return trial.parse(['s2idle', '--out', 'x', *argv])

    def test_refused_combinations(self):
        for argv in (['--probe-addr', '0x20000000'], ['--probe', 'rpc', '--probe-addr', '0x2000'],
                     ['--arm-ms', '20000', '--alarm-s', '60'],
                     ['--probe', 'rpc', '--arm-ms', '999', '--alarm-s', '60'],
                     ['--probe', 'rpc', '--arm-ms', '120001', '--alarm-s', '200'],
                     ['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '25'],
                     ['--probe', 'rpc', '--arm-ms', '20000'],
                     ['--probe', 'rpc', '--alarm-s', '60', '--arm-burst', '1'],
                     ['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60', '--arm-burst', '0'],
                     ['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60', '--arm-burst', '21'],
                     ['--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60', '--arm-burst', 'one'],
                     ['--wake-margin-s', '0'], ['--wake-margin-s', '20'], ['--wake-margin-s', 'nan'],
                     ['--clock-tolerance-ms', '0'], ['--clock-tolerance-ms', '-5'], ['--clock-tolerance-ms', 'inf'],
                     ['--clock-tolerance-ms', 'nan'], ['--clock-tolerance-ppm', '-1'],
                     ['--clock-tolerance-ppm', 'nan'], ['--clock-tolerance-ppm', 'inf'],
                     ['--uart-wakeup-path', '/sys/x'], ['--uart-wakeup', 'on'],
                     ['--probe', 'jtag'], ['--openocd', 'openocd "unclosed'], ['--probe-addr', 'zz']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.parse(*argv)

    def test_accepted(self):
        a = self.parse('--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60', '--probe', 'debug',
                       '--probe-addr', '0x2003a1c0', '--uart-wakeup', 'enabled', '--clock-tolerance-ms', '250')
        self.assertEqual((a.probe, a.probe_addr, a.arm_ms, a.clock_tolerance_ms), (['rpc', 'debug'], ADDR, 20000, 250))
        self.assertIsNone(a.arm_burst)
        for n in (1, 20):
            self.assertEqual(self.parse('--probe', 'rpc', '--arm-ms', '20000', '--alarm-s', '60',
                                        '--arm-burst', str(n)).arm_burst, n)
        self.assertTrue(trial.mcu_requested(a))
        b = self.parse()
        self.assertEqual((b.probe, b.arm_ms, b.uart_wakeup, b.expect_no_wake), ([], None, None, False))
        self.assertFalse(trial.mcu_requested(b))
        self.assertTrue(math.isclose(b.wake_margin_s, 5))


class ContractTest(unittest.TestCase):
    """The probe block and the arm range are written in two sketches and two scripts; they must agree."""

    FIRMWARE = pathlib.Path(__file__).resolve().parents[1] / 'firmware'

    def initializer(self, sketch):
        src = (self.FIRMWARE / sketch / (sketch + '.ino')).read_text()
        m = re.search(r'volatile uint32_t eel_probe\[6\]=\{([^}]*)\};', src)
        return [int(w.strip().rstrip('u'), 0) for w in m.group(1).split(',')], src

    def test_the_sketches_and_the_scripts_agree(self):
        probe, rpc = trial.mcuprobe, trial.bridge_rpc
        self.assertEqual(rpc.LAYOUT, probe.LAYOUT)
        for sketch, variant in (('uno_q_wake', 1), ('uno_q_wake_bridge', 2)):
            with self.subTest(sketch=sketch):
                words, src = self.initializer(sketch)
                self.assertEqual(words, [probe.MAGIC, probe.LAYOUT, variant, 0, 0, 0])
                self.assertEqual(probe.VARIANTS[variant], sketch)
        self.assertEqual(rpc.VARIANT_BRIDGE, 2)
        _, src = self.initializer('uno_q_wake_bridge')
        self.assertIn('ARM_MIN_MS=%d, ARM_MAX_MS=%d' % (rpc.ARM_MIN_MS, rpc.ARM_MAX_MS), src)
        self.assertIn('BURST=%d,' % rpc.BURST, src)
        self.assertIn('BURST_MIN=%d, BURST_MAX=%d' % (rpc.BURST_MIN, rpc.BURST_MAX), src)
        for method in ('eel_state', 'eel_arm', 'eel_arm_burst'):
            self.assertIn('Bridge.provide_safe("%s",' % method, src)
        self.assertNotIn('Arduino_RouterBridge', self.initializer('uno_q_wake')[1])  # REQ-011: no Bridge


class RealTargetTest(unittest.TestCase):
    """trial.Target's own methods, on a fake /proc and a fake router socket."""

    def setUp(self):
        self.dir = short_tmpdir()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = pathlib.Path(self.dir)

    def test_the_router_tty_is_found_from_its_open_files(self):
        McuTarget(self.root)
        t = trial.Target(self.root / 'sys', self.root / 'proc')
        self.assertEqual(t.router_ttys(), {'ttyHS1'})
        self.assertEqual(trial.Target(self.root / 'none', self.root / 'none').router_ttys(), set())

    def test_rpc_state_goes_to_the_socket_given(self):
        path = os.path.join(self.dir, 'r.sock')
        router = FakeRouter(path, [[state_reply(trial.bridge_rpc.LAYOUT, 2, 1234, 5, 0, 0)]])
        self.addCleanup(router.close)

        class T(trial.Target):
            def boottime_ns(self):
                return 42

        r = T(router_sock=path).rpc_state()
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['millis'], r['boottime_ns']), ([1234, 1234], [42, 42]))

    def test_rpc_arm_passes_the_burst_to_the_socket(self):
        path = os.path.join(self.dir, 'a.sock')
        router = FakeRouter(path, [[trial.bridge_rpc.packb([1, 1, None, 1])]])
        self.addCleanup(router.close)
        r = trial.Target(router_sock=path).rpc_arm(20000, 1)
        self.assertEqual((r['armed'], r['method'], r['burst']), (True, 'eel_arm_burst', 1))
        self.assertEqual(trial.bridge_rpc.unpack_one(router.requests[0])[0], [0, 1, 'eel_arm_burst', [20000, 1]])

    def test_the_debug_probe_uses_the_openocd_given(self):
        p = trial.Target(openocd='/usr/bin/openocd -f x.cfg').debug_probe()
        self.assertEqual(p.openocd, ['/usr/bin/openocd', '-f', 'x.cfg'])


if __name__ == '__main__':
    unittest.main()
