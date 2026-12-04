"""host/cycle.py and the bench host's sleep, against the fake command runner and the fake clock (issue #100).

No adb, ssh, bughopper.py or caffeinate is run, no board or adapter is
reached, and the host running the tests is not put to sleep. A sleep of the
host is made up: the fakes' wall clock is moved ahead of their monotonic
clock, which is what time.monotonic() and time.time() are believed to do on a
Mac that sleeps (`mach_absolute_time()` stopping is Apple's documentation, not
measured here). The run of 2026-11-21 in `trials/bench-2026-11-20T2337Z/`,
whose host slept, is the shape copied; its figures are not used. The real
Host's sleep assertion is tested with `subprocess.Popen` and `shutil.which`
replaced, so what macOS does with `caffeinate -i -w` is not shown.
"""
import os
import subprocess
import unittest
from unittest import mock

from test_cycle import FakeHost, cycle, verdict
from test_cycle_ssh import FakeSsh
from test_cycle_voldown import AdbBoard, WakeTest

SLEPT = 600.0                            # made up: a sleep of the host, as the wall clock counts it
UNDER = cycle.HOST_SLEPT_S - 0.5          # a parting the check must let through


class Dozing:
    """A fake whose host sleeps `seconds`, by the wall clock, once: just after the first command `when(argv, host)`
    matches has run, or during the first of cycle.py's sleeps `on_sleep(seconds, host)` matches."""

    when = on_sleep = None

    def doze(self, seconds, when=None, on_sleep=None):
        self.doze_s, self.when, self.on_sleep, self.dozed_at = seconds, when, on_sleep, None
        return self

    def fall_asleep(self):
        if self.dozed_at is None:
            self.dozed += self.doze_s
            self.dozed_at = self.t

    def run(self, argv, *args, **kw):
        r = super().run(argv, *args, **kw)
        if self.when and self.when(argv, self):
            self.fall_asleep()
        return r

    def sleep(self, seconds):
        super().sleep(seconds)
        if self.on_sleep and self.on_sleep(seconds, self):
            self.fall_asleep()


class DozingAdb(Dozing, FakeHost):
    pass


class DozingSsh(Dozing, FakeSsh):
    pass


class DozingWakeBoard(Dozing, AdbBoard):
    pass


def waiting_for_the_pulse(seconds, host):
    return bool(host.started_at) and not host.hopper.pulse_calls() and seconds > 1


def settling(seconds, host):
    return seconds == 7.0


def adb_start(argv, host):
    return argv[3:4] == ['shell'] and 'systemd-run' in argv[4]


def adb_ask(n):
    """The n-th request for the record, through `adb shell cat`."""
    return lambda argv, host: argv[3:4] == ['shell'] and argv[4].startswith('cat ') and len(host.asks()) == n


def adb_devices_while_gone(argv, host):
    return argv == ['adb', 'devices'] and host.started_at and not host.on_usb()


def adb_pull(argv, host):
    return argv[3:4] == ['pull']


def ssh_ask(n):
    def when(argv, host):
        asked = [c for c in host.calls if c['argv'][1].startswith('cat ')]
        return argv[1].startswith('cat ') and len(asked) == n
    return when


class HostSleepTest(WakeTest):
    def slept(self, status, summary, phase, cycle_no=1, attempted=1, parted=SLEPT):
        self.assertEqual((status, summary['pass'], summary['stopped'], summary['cycles_attempted']),
                         (1, False, 'host_slept', attempted))
        hs = summary['host_slept']
        self.assertEqual((hs['cycle'], hs['phase']), (cycle_no, phase))
        self.assertAlmostEqual(hs['parted_s'], parted, delta=0.01)
        self.assertIn('the host slept or its wall clock was set', hs['detail'])
        return hs


class AJumpBetweenTheStartCommandAndThePulse(HostSleepTest):
    def test_the_pulse_is_not_sent_and_the_trial_ends_host_slept(self):
        host = DozingWakeBoard().doze(SLEPT, on_sleep=waiting_for_the_pulse)
        status, summary = self.go(host, cycles=3, extra=self.wake_argv())
        self.slept(status, summary, 'pulse')
        self.assertEqual(host.hopper.pulse_calls(), [], 'no pulse sent after a sleep')
        line = self.lines()[0]
        self.assertEqual((line['outcome'], line['phase'], line['host_slept_s']), ('host_slept', 'pulse', SLEPT))
        w = line['wake']
        self.assertTrue(w['detail'].startswith('not sent: the host slept'), w['detail'])
        self.assertEqual((w['sent_s'], w['exit_status'], w['result']), (None, None, None))
        # By time.monotonic() alone the pulse is on time: the lateness check could not have seen the sleep.
        self.assertLessEqual(w['late_s'], 0.1)
        self.assertEqual(len(host.starts()), 1, 'no trial after it')
        self.assertEqual(summary['first_failure']['outcome'], 'host_slept')
        self.assertEqual(summary['trials'][0]['host_slept_s'], SLEPT)

    def test_a_sleep_during_the_start_command_ends_the_trial_before_any_pulse(self):
        host = DozingWakeBoard().doze(SLEPT, when=adb_start)
        status, summary = self.go(host, cycles=2, extra=self.wake_argv())
        self.slept(status, summary, 'start')
        self.assertEqual((host.hopper.pulse_calls(), self.lines()[0]['wake']), ([], None))

    def test_a_parting_under_the_bound_is_not_a_sleep(self):
        host = DozingWakeBoard().doze(UNDER, on_sleep=waiting_for_the_pulse)
        status, summary = self.go(host, cycles=2, extra=self.wake_argv())
        self.assertEqual((status, summary['stopped'], summary['host_slept']), (0, 'completed', None))
        self.assertEqual(len(host.hopper.pulse_calls()), 2)

    def test_a_parting_just_over_the_bound_is_a_sleep(self):
        host = DozingWakeBoard().doze(cycle.HOST_SLEPT_S + 0.5, on_sleep=waiting_for_the_pulse)
        status, summary = self.go(host, cycles=1, extra=self.wake_argv())
        self.slept(status, summary, 'pulse', parted=cycle.HOST_SLEPT_S + 0.5)

    def test_a_wall_clock_set_back_is_a_parting_too(self):
        host = DozingWakeBoard().doze(-SLEPT, on_sleep=waiting_for_the_pulse)
        status, summary = self.go(host, cycles=1, extra=self.wake_argv())
        self.slept(status, summary, 'pulse', parted=-SLEPT)


class AJumpDuringAPoll(HostSleepTest):
    def test_over_adb_while_waiting_for_the_board_to_leave(self):
        host = DozingAdb().doze(SLEPT, when=adb_ask(2))
        status, summary = self.go(host, cycles=3)
        self.slept(status, summary, 'wait_drop')
        line = self.lines()[0]
        self.assertEqual((line['time_to_drop_s'], line['dir']), (None, None), 'no time taken and nothing copied')
        self.assertEqual(host.pulls(), [])

    def test_over_adb_while_waiting_for_the_board_to_return(self):
        host = DozingAdb().doze(SLEPT, when=adb_devices_while_gone)
        status, summary = self.go(host, cycles=3)
        self.slept(status, summary, 'wait_return')
        self.assertEqual(host.pulls(), [])
        self.assertIsNone(self.lines()[0]['time_to_drop_s'], 'taken before the sleep was seen, and void')

    def test_over_ssh_while_waiting_for_the_verdict(self):
        host = DozingSsh().doze(SLEPT, when=ssh_ask(3))
        status, summary = self.run_ssh(host, cycles=3)
        self.slept(status, summary, 'wait_verdict')
        self.assertIsNone(self.lines()[0]['time_to_verdict_s'])

    def test_after_the_last_poll_the_copy_is_kept_and_the_trial_still_ends_host_slept(self):
        host = DozingAdb().doze(SLEPT, when=adb_pull)
        status, summary = self.go(host, cycles=3)
        self.slept(status, summary, 'pull')
        line = self.lines()[0]
        self.assertIsNotNone(line['dir'], 'what arrived is kept')
        self.assertIsNone(line['estimated_suspended_s'], 'not judged')
        self.assertEqual((line['time_to_drop_s'], line['time_to_return_s'], line['time_to_verdict_s']),
                         (None, None, None), 'the times taken before the sleep was seen are void')

    def test_a_trial_is_measured_from_its_own_start(self):
        # Partings under the bound in each of three trials add to more than it, and do not stop the run.
        host = DozingAdb()
        original = host.run

        def run(argv, *args, **kw):
            r = original(argv, *args, **kw)
            if adb_start(argv, host):
                host.dozed += UNDER
            return r
        host.run = run
        status, summary = self.go(host, cycles=3)
        self.assertEqual((status, summary['cycles_passed'], summary['host_slept']), (0, 3, None))
        self.assertGreater(host.dozed, cycle.HOST_SLEPT_S)


    def test_a_sleep_before_the_first_trial_voids_nothing(self):
        host = DozingAdb().doze(SLEPT, when=lambda argv, host: argv == ['adb', 'devices'] and not host.started_at)
        status, summary = self.go(host, cycles=2)
        self.assertEqual((status, summary['host_slept'], host.dozed_at is not None), (0, None, True))


class AJumpDuringTheSettlingTime(HostSleepTest):
    def test_the_run_stops_after_the_trial_that_passed(self):
        host = DozingAdb().doze(SLEPT, on_sleep=settling)
        status, summary = self.go(host, cycles=3, extra=('--settle-s', '7'))
        hs = self.slept(status, summary, 'settle')
        self.assertIn('settling time after this cycle', hs['detail'])
        self.assertEqual([t['outcome'] for t in summary['trials']], ['pass'], 'the trial before it stays a pass')
        self.assertEqual(len(host.starts()), 1, 'no trial after it')
        self.assertIsNone(summary['first_failure'])

    def test_the_settling_time_is_measured_from_its_own_start(self):
        # A parting under the bound in the trial and another in the settling time: neither alone is a sleep.
        host = DozingAdb()
        original_run, original_sleep = host.run, host.sleep

        def run(argv, *args, **kw):
            r = original_run(argv, *args, **kw)
            if adb_pull(argv, host):
                host.dozed += UNDER
            return r

        def sleep(seconds):
            original_sleep(seconds)
            if settling(seconds, host):
                host.dozed += UNDER
        host.run, host.sleep = run, sleep
        status, summary = self.go(host, cycles=2, extra=('--settle-s', '7'))
        self.assertEqual((status, summary['cycles_passed'], summary['host_slept']), (0, 2, None))

    def test_over_ssh(self):
        host = DozingSsh().doze(SLEPT, on_sleep=settling)
        status, summary = self.run_ssh(host, cycles=2, extra=('--settle-s', '7'))
        self.slept(status, summary, 'settle')


class TheSleepAssertion(HostSleepTest):
    def test_the_summary_says_what_was_held_and_it_is_released_once(self):
        host = FakeHost()
        _, summary = self.go(host, cycles=2)
        self.assertEqual(summary['sleep_assertion'], FakeHost.assertion)
        self.assertEqual(host.released, 1)

    def test_one_not_held_is_a_warning_in_the_summary_not_a_refusal(self):
        host = FakeHost()
        host.assertion = {'held': False, 'by': None, 'detail': 'caffeinate is not on PATH'}
        status, summary = self.go(host, cycles=1)
        self.assertEqual((status, summary['sleep_assertion']['held']), (0, False))

    def test_it_is_released_on_an_early_stop_and_on_an_interrupt(self):
        for script in ([{'verdict': verdict(False, failed=('same_boot',))}], [{'interrupt': True}]):
            with self.subTest(script=script):
                self.setUp()
                host = FakeHost(script)
                self.go(host, cycles=2)
                self.assertEqual(host.released, 1)

    def test_a_refused_run_takes_none(self):
        host = FakeHost(adb_status=1)
        host.hold_awake = mock.Mock(side_effect=AssertionError('taken for a refused run'))
        status, why = self.go(host, cycles=1)
        self.assertEqual((status, why['error']), (2, 'adb-unavailable'))


class TheRealHostsAssertion(unittest.TestCase):
    """cycle.Host's hold_awake(), which is host/hostsleep.py's hold() (#146), with the process and the lookup replaced:
    no caffeinate is run."""

    def hold(self, platform='darwin', which='/usr/bin/caffeinate', popen=None):
        host = cycle.Host()
        with mock.patch.object(cycle.hostsleep.sys, 'platform', platform), \
                mock.patch.object(cycle.hostsleep.shutil, 'which', return_value=which), \
                mock.patch.object(cycle.hostsleep.subprocess, 'Popen', popen or mock.Mock()) as p:
            return host, host.hold_awake(), p

    def test_on_macos_caffeinate_waits_on_this_process(self):
        child = mock.Mock()
        child.poll.return_value = None
        host, held, popen = self.hold(popen=mock.Mock(return_value=child))
        argv = ['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())]
        self.assertEqual(held, {'held': True, 'by': ' '.join(argv), 'detail': None})
        self.assertEqual(popen.call_args[0][0], argv)
        self.assertEqual(popen.call_args[1]['stdin'], subprocess.DEVNULL)
        host.release_awake()
        child.terminate.assert_called_once_with()
        self.assertIsNone(host.awake)
        host.release_awake()  # a second release does nothing
        child.terminate.assert_called_once_with()

    def test_what_is_said_when_none_is_held(self):
        self.assertEqual(self.hold(platform='linux')[1]['detail'], 'not macOS: no sleep assertion is taken')
        self.assertEqual(self.hold(which=None)[1]['detail'], 'caffeinate is not on PATH')
        _, held, _ = self.hold(popen=mock.Mock(side_effect=PermissionError('denied')))
        self.assertEqual((held['held'], held['detail']), (False, 'PermissionError: denied'))
        child = mock.Mock(returncode=1)
        child.poll.return_value = 1
        host, held, _ = self.hold(popen=mock.Mock(return_value=child))
        self.assertEqual((held['held'], held['detail'], host.awake), (False, 'caffeinate exited at once, status 1', None))
        for platform in ('linux', 'darwin'):
            self.assertEqual(set(self.hold(platform=platform, which=None)[1]), {'held', 'by', 'detail'})

    def test_the_wall_clock_is_the_one_that_counts_sleep(self):
        with mock.patch.object(cycle.time, 'time', return_value=1234.5):
            self.assertEqual(cycle.Host().wall(), 1234.5)


if __name__ == '__main__':
    unittest.main()
