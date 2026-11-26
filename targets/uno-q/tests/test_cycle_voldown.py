"""host/cycle.py's host-timed VOL_DOWN wake, against the fake command runner and the fake clock (issue #83).

No adb, ssh or bughopper.py is run and no board or adapter is reached. The
boards are test_cycle.py's FakeHost (adb) and test_cycle_ssh.py's FakeSsh,
extended here with a stand-in for bughopper.py at the level of the command
cycle.py runs: it answers `status` and `vol-down-pulse` with the JSON objects
bughopper.py's contract gives (SPEC.md), as scripted, at a made-up cost in
seconds. A pulse that succeeds wakes the made-up board: its verdict's
suspended time is then the pulse's time less 1.5 s, made up as the time from
the start command to the suspend; with no pulse it sleeps to its alarm, less
0.2 s. The 3 of 3 woken by hand on 2026-11-18 (VALIDATION.md) are the shape
copied, not their figures. What the BugHopper and the board do is not shown.
"""
import contextlib
import io
import json
import os
import shlex
import sys
import unittest
from unittest import mock

from test_cycle import PASSWORD, CycleTest, FakeHost, cycle, stopped, verdict
from test_cycle_ssh import FakeSsh

HOPPER = 'FAKEHOP1'
ALARM, AT = 60, 20
ENTRY_S = 1.5  # made up: from the start command to the suspend
OK_STATUS = {'tool': 'bughopper', 'action': 'status', 'serial': HOPPER, 'ok': True, 'failure': None, 'detail': None,
             'io_mode': True, 'held': [], 'eeprom_cbus': ['IOMODE'] * 4}


def pulsed(ok=True, failure=None, detail=None):
    return {'tool': 'bughopper', 'action': 'vol-down-pulse', 'serial': HOPPER, 'ok': ok, 'failure': failure,
            'detail': detail, 'released': True, 'asserted_ms': 200.4, 'held': [],
            'pulse': {'cbus': 3, 'line': 'vol_down', 'requested_ms': 200}}


class Hopper:
    """bughopper.py as cycle.py runs it. `pulses[i]` is what the i-th pulse does: a dict with `answer` (`ok`,
    `failed`, `refused`, `garbage`, `hangs`) and `cost` (seconds); beyond the list, each succeeds in 0.6 s."""

    def __init__(self, status=OK_STATUS, status_rc=0, status_hangs=False, pulses=()):
        self.status, self.status_rc, self.status_hangs, self.pulses = status, status_rc, status_hangs, list(pulses)
        self.calls = []

    def answer(self, host, argv, timeout):
        assert argv[:4] == [sys.executable, str(cycle.BUGHOPPER), '--serial', HOPPER], argv
        words = argv[4:]
        self.calls.append({'t': host.t, 'words': words, 'timeout': timeout})
        if words == ['status']:
            if self.status_hangs:
                host.t += timeout
                return cycle.Result(None, timed_out=True)
            return cycle.Result(self.status_rc, json.dumps(self.status) + '\n')
        assert words[:2] == ['vol-down-pulse', '--ms'] and len(words) == 3, words
        index = sum(1 for c in self.calls if c['words'][0] == 'vol-down-pulse') - 1
        step = {'answer': 'ok', 'cost': 0.6}
        step.update(self.pulses[index] if index < len(self.pulses) else {})
        if step['answer'] == 'hangs':
            host.t += timeout
            return cycle.Result(None, timed_out=True)
        host.t += step['cost']
        if step['answer'] == 'ok':
            host.woken(host.t)
            return cycle.Result(0, json.dumps(pulsed()) + '\n')
        if step['answer'] == 'failed':
            return cycle.Result(1, json.dumps(pulsed(False, 'usb-error', 'USBTimeoutError: [Errno 60]')) + '\n')
        if step['answer'] == 'ok but exit 1':  # neither is believed alone: bughopper.py's contract is both at once
            return cycle.Result(1, json.dumps(pulsed()) + '\n')
        if step['answer'] == 'exit 0 but not ok':
            return cycle.Result(0, json.dumps(pulsed(False, 'readback-mismatch', 'drove 0x0, read back 0x8')) + '\n')
        if step['answer'] == 'refused':
            return cycle.Result(2, json.dumps({'error': 'adapter-not-found', 'serial': HOPPER, 'unreadable': []}))
        return cycle.Result(1, '', 'Traceback (most recent call last):\n  ...\nImportError: no module named usb\n')

    def pulse_calls(self):
        return [c for c in self.calls if c['words'][0] == 'vol-down-pulse']


class Woken:
    """A board whose trial is woken by a pulse that succeeds; it sleeps to its alarm otherwise."""

    def setup(self, hopper, start_cost):
        self.hopper, self.start_cost = hopper or Hopper(), start_cost

    def current(self):
        return max(self.remote.values(), key=lambda step: step['at'])

    def woken(self, at):
        step = self.current()
        if step.get('verdict') is not None and step['verdict'].get('pass') and not step.get('scripted_verdict'):
            step['verdict'] = verdict(suspended_s=round(at - step['at'] - ENTRY_S, 3))

    def asleep_to_alarm(self, step):
        if step.get('verdict') is not None and not step.get('scripted_verdict') and step['verdict'].get('pass'):
            step['verdict'] = verdict(suspended_s=ALARM - 0.2)


class AdbBoard(Woken, FakeHost):
    def __init__(self, script=(), *, hopper=None, start_cost=0.0, **kw):
        super().__init__([dict(s, scripted_verdict='verdict' in s) for s in script], **kw)
        self.setup(hopper, start_cost)

    def step(self, index):
        step = super().step(index)
        step.setdefault('scripted_verdict', False)
        return step

    def run(self, argv, stdin=None, timeout=None):
        if argv[:2] == [sys.executable, str(cycle.BUGHOPPER)]:
            return self.hopper.answer(self, argv, timeout)
        r = super().run(argv, stdin=stdin, timeout=timeout)
        if argv[3:4] == ['shell'] and 'systemd-run' in argv[4] and r.status == 0:
            self.asleep_to_alarm(self.current())
            self.t += self.start_cost
        return r


class SshBoard(Woken, FakeSsh):
    def __init__(self, script=(), *, hopper=None, start_cost=0.0, **kw):
        super().__init__([dict(s, scripted_verdict='verdict' in s) for s in script], **kw)
        self.setup(hopper, start_cost)

    def step(self, index):
        step = super().step(index)
        step.setdefault('scripted_verdict', False)
        return step

    def run(self, argv, stdin=None, timeout=None, env=None, binary=False):
        if argv[:2] == [sys.executable, str(cycle.BUGHOPPER)]:
            return self.hopper.answer(self, argv, timeout)
        r = super().run(argv, stdin=stdin, timeout=timeout, env=env, binary=binary)
        if 'systemd-run' in argv[1] and r.status == 0:
            self.asleep_to_alarm(self.current())
            self.t += self.start_cost
        return r


class WakeTest(CycleTest):
    def wake_argv(self, at=AT, extra=()):
        return ['--alarm-s', str(ALARM), '--vol-down-at-s', str(at), '--bughopper-serial', HOPPER, *extra]

    def run_ssh(self, host, cycles=1, extra=()):
        buf = io.StringIO()
        argv = ['s2idle', '--control', 'ssh', '--cycles', str(cycles), '--out', str(self.out), '--trial-py',
                '/home/arduino/eel/trial.py', '--password-env', 'UNOQ_SUDO', *extra]
        with contextlib.redirect_stdout(buf):
            status = cycle.main(argv, host)
        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        return status, json.loads(lines[0])


class APulseThatWakes(WakeTest):
    def test_each_trial_is_pulsed_at_its_time_and_wakes_before_the_backstop(self):
        host = AdbBoard()
        status, summary = self.go(host, cycles=3, extra=self.wake_argv())
        self.assertEqual((status, summary['pass'], summary['cycles_passed']), (0, True, 3))
        pulses = host.hopper.pulse_calls()
        self.assertEqual([c['words'] for c in pulses], [['vol-down-pulse', '--ms', '200']] * 3)
        self.assertEqual([c['timeout'] for c in pulses], [cycle.PULSE_CAP_S] * 3)
        for start, c in zip(host.started_at, pulses):
            self.assertAlmostEqual(c['t'] - start, AT, delta=0.2)
        for line in self.lines():
            self.assertEqual(line['wake_checks'], {'vol_down_pulsed': True, 'vol_down_on_time': True,
                                                   'woke_before_backstop': True})
            w = line['wake']
            self.assertEqual((w['source'], w['at_s'], w['ms'], w['exit_status'], w['detail']),
                             ('host_timed_vol_down', AT, 200, 0, None))
            self.assertLessEqual(w['late_s'], 0.1)
            self.assertTrue(w['result']['ok'])
            self.assertAlmostEqual(line['estimated_suspended_s'], AT - ENTRY_S, delta=1)

    def test_the_summary_names_the_wake_source_and_claims_no_acceptance_criterion(self):
        _, summary = self.go(AdbBoard(), cycles=1, extra=self.wake_argv())
        wake = summary['wake']
        self.assertEqual((wake['source'], wake['at_s'], wake['ms'], wake['adapter_serial'], wake['backstop_s'],
                          wake['late_limit_s'], wake['ac_003_claimed']),
                         ('host_timed_vol_down', AT, 200, HOPPER, ALARM - 5, cycle.LATE_S, False))
        self.assertIn('counts toward AC-003', wake['ac_003'])
        self.assertIn('energy window', wake['ac_003'])
        self.assertIn('does not meet AC-003', wake['ac_003'])
        self.assertEqual(summary['trials'][0]['wake_checks']['woke_before_backstop'], True)

    def test_the_adapter_is_asked_its_status_before_the_first_trial_and_the_pulse_precedes_the_wait(self):
        host = AdbBoard()
        self.go(host, cycles=1, extra=self.wake_argv())
        self.assertEqual(host.hopper.calls[0]['words'], ['status'])
        self.assertLess(host.hopper.calls[0]['t'], host.started_at[0])
        pulse_t = host.hopper.pulse_calls()[0]['t']
        self.assertFalse([c for c in host.asks() if c['t'] < pulse_t], 'no request for the record before the pulse')

    def test_an_adapter_not_driven_since_it_enumerated_holds_nothing_and_is_ready(self):
        undriven = dict(OK_STATUS, bitbang=False, held=None, pins_before=0xFF)  # as read on the bench, issue #95
        host = AdbBoard(hopper=Hopper(status=undriven))
        status, summary = self.go(host, cycles=1, extra=self.wake_argv())
        self.assertEqual((status, summary['pass']), (0, True))
        self.assertEqual(len(host.hopper.pulse_calls()), 1)

    def test_the_length_and_the_margin_are_passed_and_used(self):
        host = AdbBoard()
        _, summary = self.go(host, cycles=1, extra=self.wake_argv(extra=('--vol-down-ms', '350',
                                                                          '--vol-down-margin-s', '10')))
        self.assertEqual(host.hopper.pulse_calls()[0]['words'], ['vol-down-pulse', '--ms', '350'])
        self.assertEqual(summary['wake']['backstop_s'], ALARM - 10)

    def test_a_pulse_a_little_late_is_sent_and_recorded_late(self):
        host = AdbBoard(start_cost=AT + 0.6)  # the start command returns 0.6 s after the pulse's time
        status, summary = self.go(host, cycles=1, extra=self.wake_argv())
        w = self.lines()[0]['wake']
        self.assertEqual((status, len(host.hopper.pulse_calls())), (0, 1))
        self.assertAlmostEqual(w['late_s'], 0.65, delta=0.1)

    def test_over_ssh(self):
        host = SshBoard(hopper=Hopper())
        status, summary = self.run_ssh(host, cycles=2, extra=self.wake_argv())
        self.assertEqual((status, summary['pass'], summary['wake']['source']), (0, True, 'host_timed_vol_down'))
        self.assertEqual(len(host.hopper.pulse_calls()), 2)
        self.assertEqual([t['wake_checks']['woke_before_backstop'] for t in summary['trials']], [True, True])

    def test_without_the_option_the_adapter_is_never_run_and_nothing_is_said_of_a_wake(self):
        host = AdbBoard()
        status, summary = self.go(host, cycles=2, extra=('--alarm-s', str(ALARM)))
        self.assertEqual((status, host.hopper.calls, summary['wake']), (0, [], None))
        self.assertEqual([line['wake'] for line in self.lines()], [None, None])


class APulseThatFails(WakeTest):
    def ends_wake_fail(self, host, failed, extra=(), cycles=2):
        status, summary = self.go(host, cycles=cycles, extra=self.wake_argv() + list(extra))
        self.assertEqual((status, summary['stopped'], summary['cycles_attempted']), (1, 'wake_fail', 1))
        first = summary['first_failure']
        self.assertEqual((first['outcome'], first['phase'], first['failed_checks']), ('wake_fail', 'wake', failed))
        self.assertTrue((self.out / self.lines()[0]['dir'] / 'trial.ndjson').is_file(), 'the record is still pulled')
        return summary, self.lines()[0]

    def test_a_pulse_that_fails_is_a_wake_fail_after_the_board_slept_to_its_alarm(self):
        host = AdbBoard(hopper=Hopper(pulses=[{'answer': 'failed'}]))
        summary, line = self.ends_wake_fail(host, ['vol_down_pulsed', 'woke_before_backstop'])
        self.assertEqual(line['wake']['detail'], 'usb-error: USBTimeoutError: [Errno 60]')
        self.assertEqual(line['wake']['exit_status'], 1)
        self.assertAlmostEqual(line['estimated_suspended_s'], ALARM - 0.2)

    def test_a_pulse_too_late_to_tell_is_not_sent(self):
        host = AdbBoard(start_cost=AT + cycle.LATE_S + 0.5)
        summary, line = self.ends_wake_fail(host, ['vol_down_on_time', 'vol_down_pulsed', 'woke_before_backstop'])
        self.assertEqual(host.hopper.pulse_calls(), [])
        w = line['wake']
        self.assertEqual((w['sent_s'], w['exit_status'], w['result']), (None, None, None))
        self.assertTrue(w['detail'].startswith('not sent: '), w['detail'])
        self.assertGreater(w['late_s'], cycle.LATE_S)

    def test_a_pulse_that_returns_after_the_backstop_is_not_on_time(self):
        host = AdbBoard(hopper=Hopper(pulses=[{'cost': 6.0}]))
        summary, line = self.ends_wake_fail(host, ['vol_down_on_time'], extra=('--vol-down-at-s', '50'))
        self.assertGreater(line['wake']['returned_s'], ALARM - 5)

    def test_a_pulse_that_does_not_return_is_reported_with_the_lines_state_unknown(self):
        host = AdbBoard(hopper=Hopper(pulses=[{'answer': 'hangs'}]))  # killed at the cap, before the backstop
        summary, line = self.ends_wake_fail(host, ['vol_down_on_time', 'vol_down_pulsed', 'woke_before_backstop'])
        self.assertIn('whether VOL_DOWN was released is not known', line['wake']['detail'])
        self.assertEqual((line['wake']['returned_s'], line['wake']['exit_status']), (None, None), 'it never returned')
        self.assertEqual(host.hopper.pulse_calls()[0]['timeout'], cycle.PULSE_CAP_S)

    def test_a_refused_pulse_and_one_with_no_json_are_failed_pulses(self):
        for answer, detail in (('refused', 'adapter-not-found'), ('garbage', 'bughopper.py gave no JSON object: ')):
            with self.subTest(answer=answer):
                self.setUp()
                host = AdbBoard(hopper=Hopper(pulses=[{'answer': answer}]))
                summary, line = self.ends_wake_fail(host, ['vol_down_pulsed', 'woke_before_backstop'])
                self.assertTrue(line['wake']['detail'].startswith(detail), line['wake']['detail'])

    def test_a_result_whose_exit_status_and_ok_disagree_is_not_a_pulse(self):
        for answer in ('ok but exit 1', 'exit 0 but not ok'):
            with self.subTest(answer=answer):
                self.setUp()
                host = AdbBoard([{'verdict': verdict(suspended_s=AT)}], hopper=Hopper(pulses=[{'answer': answer}]))
                self.ends_wake_fail(host, ['vol_down_pulsed'])

    def test_the_margin_decides_what_is_before_the_backstop(self):
        host = AdbBoard([{'verdict': verdict(suspended_s=ALARM - 8)}])  # before 60 - 5, not before 60 - 10
        self.ends_wake_fail(host, ['woke_before_backstop'], extra=('--vol-down-margin-s', '10'))
        self.setUp()
        status, _ = self.go(AdbBoard([{'verdict': verdict(suspended_s=ALARM - 8)}]), cycles=1, extra=self.wake_argv())
        self.assertEqual(status, 0)

    def test_a_pulse_that_did_not_wake_the_board_is_a_wake_fail(self):
        host = AdbBoard([{'verdict': verdict(suspended_s=ALARM - 0.2)}])  # the pulse went; Linux slept on
        summary, line = self.ends_wake_fail(host, ['woke_before_backstop'])
        self.assertEqual(line['wake_checks'], {'vol_down_pulsed': True, 'vol_down_on_time': True,
                                               'woke_before_backstop': False})
        self.assertIsNone(line['detail'])

    def test_a_failed_verdict_is_a_verdict_fail_with_the_pulse_still_recorded(self):
        host = AdbBoard([{'verdict': stopped(), 'stops_after': 1.0, 'drops': False}])
        status, summary = self.go(host, cycles=2, extra=self.wake_argv())
        self.assertEqual((status, summary['stopped']), (1, 'verdict_fail'))
        line = self.lines()[0]
        self.assertEqual((line['wake']['exit_status'], line['wake_checks']), (0, None))

    def test_over_ssh_a_failed_pulse(self):
        host = SshBoard(hopper=Hopper(pulses=[{'answer': 'failed'}]))
        status, summary = self.run_ssh(host, cycles=2, extra=self.wake_argv())
        self.assertEqual((status, summary['stopped'], summary['first_failure']['failed_checks']),
                         (1, 'wake_fail', ['vol_down_pulsed', 'woke_before_backstop']))


class AnAdapterNotReady(WakeTest):
    def refused(self, hopper):
        host = AdbBoard(hopper=hopper)
        status, why = self.go(host, cycles=1, extra=self.wake_argv())
        self.assertEqual((status, why['error'], why['serial']), (2, 'bughopper-unavailable', HOPPER))
        self.assertEqual((host.starts(), self.out.exists()), ([], False), 'no trial, and nothing left behind')
        self.assertNotIn(PASSWORD, json.dumps(why))
        return why

    def test_each_status_that_is_not_ready_is_a_refusal_before_any_trial(self):
        for status in (dict(OK_STATUS, ok=False), dict(OK_STATUS, io_mode=False),
                       dict(OK_STATUS, held=['forced_boot']), dict(OK_STATUS, held=None),
                       dict(OK_STATUS, held=None, bitbang=True), dict(OK_STATUS, held=['forced_boot'], bitbang=False),
                       {'error': 'adapter-not-found', 'serial': HOPPER}):
            with self.subTest(status=status):
                self.setUp()
                self.refused(Hopper(status=status, status_rc=0 if 'error' not in status else 2))

    def test_a_status_that_does_not_return_is_a_refusal(self):
        self.assertEqual(self.refused(Hopper(status_hangs=True))['detail'], 'timed out')


class TheCommandLine(WakeTest):
    def refused(self, extra, environ=None):
        with mock.patch.dict(os.environ, environ or {}, clear=environ is not None), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cycle.parse(self.argv(1, ['--alarm-s', str(ALARM)] + list(extra)))

    def test_what_the_parser_refuses(self):
        for extra in (['--vol-down-at-s', str(AT), '--bughopper-serial', '/dev/cu.usbserial-X'],
                      ['--vol-down-at-s', str(AT), '--bughopper-serial', ''],
                      ['--vol-down-at-s', str(AT), '--bughopper-serial', HOPPER, '--vol-down-ms', '49'],
                      ['--vol-down-at-s', str(AT), '--bughopper-serial', HOPPER, '--vol-down-ms', '501'],
                      ['--vol-down-at-s', '54', '--bughopper-serial', HOPPER],  # 54 + 1 is the backstop, 60 - 5
                      ['--vol-down-at-s', '0', '--bughopper-serial', HOPPER],
                      ['--vol-down-at-s', str(AT), '--bughopper-serial', HOPPER, '--vol-down-margin-s', '60'],
                      ['--vol-down-ms', '200'], ['--vol-down-ms=200'], ['--vol-down-margin-s', '5']):
            with self.subTest(extra=extra):
                self.refused(extra)

    def test_the_serial_is_needed_and_may_come_from_the_environment(self):
        self.refused(['--vol-down-at-s', str(AT)], environ={})
        with mock.patch.dict(os.environ, {'BUGHOPPER_SERIAL': HOPPER}):
            a = cycle.parse(self.argv(1, ['--alarm-s', str(ALARM), '--vol-down-at-s', str(AT)]))
        self.assertEqual((a.bughopper_serial, a.vol_down_ms, a.vol_down_margin_s), (HOPPER, 200, 5.0))

    def test_the_latest_pulse_that_can_be_told_from_the_backstop_is_taken(self):
        a = cycle.parse(self.argv(1, self.wake_argv(at=53.9)))
        self.assertEqual(a.vol_down_at_s, 53.9)

    def test_the_options_after_the_separator_are_still_trial_pys(self):
        a = cycle.parse(self.argv(1, self.wake_argv() + ['--', '--probe', 'rpc']))
        self.assertEqual(a.trial_options, ['--probe', 'rpc'])
        self.assertNotIn('--vol-down-at-s', shlex.join(a.trial_options))


if __name__ == '__main__':
    unittest.main()
