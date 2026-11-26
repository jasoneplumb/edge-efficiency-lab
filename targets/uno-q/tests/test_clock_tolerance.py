"""target/trial.py's clock tolerance: a fixed part plus a rate of Linux's elapsed time (issue #66).

Two kinds of test. RecordsTest reads the records committed under `trials/`
from the board of 2026-11-16 and 2026-11-17, one unit, and derives the default
rate from them: nothing here copies a figure out of a document. The others
are made-up readings on both sides of the bound, and resets, some of them
inside an awake interval with a stand-in for arduino-reset.sh (issue #99).
No test runs
anything on a board, and the records are read, never written.
"""
import contextlib
import io
import json
import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_trial import trial  # noqa: E402
import test_trial_mcu as mcu  # noqa: E402  (the module, so its test classes are not collected here again)

TRIALS = pathlib.Path(__file__).resolve().parents[1] / 'trials'
LONG = TRIALS / 'long-2026-11-17T060200Z'
SHORT = TRIALS / 'mcuwake-x100-2026-11-16T221933Z' / 'cycles.ndjson'
FIXED, RATE = trial.CLOCK_TOLERANCE_MS, trial.CLOCK_TOLERANCE_PPM


def readings(linux_ms, mcu_ms, start_millis=50000):
    """A before and an after with no bracket width, this far apart on each clock."""
    return ({'ok': True, 'boottime_ns': [0, 0], 'millis': [start_millis, start_millis]},
            {'ok': True, 'boottime_ns': [linux_ms * 10 ** 6] * 2, 'millis': [start_millis + mcu_ms] * 2})


def long_records():
    out = {}
    for path in sorted(LONG.glob('*.verdict.json')):
        probe = json.loads(path.read_text())['mcu']['probes']['rpc']
        out[path.name.split('.')[0]] = (probe['before'], probe['after'])
    return out


def short_records():
    return [json.loads(line) for line in SHORT.read_text().splitlines()]


class RecordsTest(unittest.TestCase):
    """What the board's records say, and that the default is derived from them."""

    def setUp(self):
        self.long = long_records()
        self.assertEqual(sorted(self.long), ['L1-10min', 'L2-armed-120s', 'L3-60min'])

    def rates(self):
        return {name: trial.clock_checks(b, a, FIXED, RATE)[2] for name, (b, a) in self.long.items()}

    def test_the_fixed_tolerance_alone_fails_the_longer_records(self):
        """The defect: with no rate, the trials of ten minutes and an hour fail and the two-minute one passes."""
        got = {name: trial.clock_checks(b, a, 500, 0)[1] for name, (b, a) in self.long.items()}
        self.assertEqual(got, {'L1-10min': False, 'L2-armed-120s': True, 'L3-60min': False})

    def test_the_defaults_pass_every_long_record(self):
        for name, (b, a) in self.long.items():
            with self.subTest(name):
                not_backwards, advanced, figures = trial.clock_checks(b, a, FIXED, RATE)
                self.assertTrue(not_backwards)
                self.assertTrue(advanced)
                self.assertLess(abs(figures['difference_ms']), figures['tolerance_ms'])

    def test_the_rate_in_the_verdict_is_the_records_rate(self):
        """Negative: the microcontroller's clock advanced less than Linux's. Which of the two is off is not known."""
        figures = self.rates()
        for name, f in figures.items():
            with self.subTest(name):
                # From the rounded figures the rate is the same to within the rounding of the difference.
                self.assertAlmostEqual(f['rate_ppm'], f['difference_ms'] / f['linux_elapsed_ms'] * 1e6, delta=0.5)
                self.assertTrue(-1000 < f['rate_ppm'] < -970, f['rate_ppm'])
        self.assertGreater(figures['L3-60min']['linux_elapsed_ms'], 3600e3)
        self.assertLess(figures['L2-armed-120s']['linux_elapsed_ms'], 130e3)

    def test_the_default_rate_is_twice_the_largest_measured_rounded_up(self):
        """The derivation: twice the largest rate over the three long intervals, up to the next 100 ppm."""
        largest = max(abs(f['rate_ppm']) for f in self.rates().values())
        self.assertEqual(RATE, math.ceil(2 * largest / 100) * 100)
        self.assertEqual(FIXED, 500)  # not derived from these records: D39's candidate, kept

    def test_the_hundred_short_intervals_are_inside_the_default_bound(self):
        records = short_records()
        self.assertEqual(len(records), 100)
        rates = []
        for r in records:
            self.assertTrue(22e3 < r['linux_elapsed_ms'] < 24e3, r)
            self.assertLessEqual(abs(r['difference_ms']), trial.clock_tolerance(r['linux_elapsed_ms'], FIXED, RATE))
            rates.append(abs(r['difference_ms']) / r['linux_elapsed_ms'] * 1e6)
        # Over 23 s one count of millis() is 43 ppm, so these scatter more than the long ones; none reaches the default.
        self.assertLess(max(rates), RATE)
        self.assertGreater(min(rates), RATE / 4)

    def test_the_rate_part_exceeds_what_every_record_needs(self):
        """With no fixed part at all the rate alone covers every record, so the fixed part is all read allowance."""
        for name, (b, a) in self.long.items():
            f = trial.clock_checks(b, a, FIXED, RATE)[2]
            self.assertLess(abs(f['difference_ms']), trial.clock_tolerance(f['linux_elapsed_ms'], 0, RATE), name)
        for r in short_records():
            self.assertLess(abs(r['difference_ms']), trial.clock_tolerance(r['linux_elapsed_ms'], 0, RATE), r['cycle'])


class BoundTest(unittest.TestCase):
    def test_the_bound_is_the_fixed_part_plus_the_rate_of_linux_elapsed(self):
        self.assertEqual(trial.clock_tolerance(1000e3, 500, 2000), 2500)
        self.assertEqual(trial.clock_tolerance(1000e3, 500, 0), 500)
        self.assertEqual(trial.clock_tolerance(0, 500, 2000), 500)
        self.assertEqual(trial.clock_tolerance(-5.0, 500, 2000), 500)  # a Linux clock that did not advance adds nothing

    def test_both_sides_of_the_bound_in_both_directions(self):
        for mcu_ms, want in ((1000000 - 2500, True), (1000000 - 2501, False),
                             (1000000 + 2500, True), (1000000 + 2501, False)):
            with self.subTest(mcu_ms=mcu_ms):
                not_backwards, advanced, f = trial.clock_checks(*readings(1000000, mcu_ms), 500, 2000)
                self.assertTrue(not_backwards)
                self.assertEqual(advanced, want)
                self.assertEqual((f['tolerance_ms'], f['tolerance_fixed_ms'], f['tolerance_rate_ppm']),
                                 (2500.0, 500, 2000))

    def test_the_bound_grows_with_the_interval(self):
        """A shortfall at the measured rate passes at every length; the same milliseconds over a short one do not."""
        for linux_ms in (23000, 126000, 606000, 3606000, 8 * 3600 * 1000):
            short = round(linux_ms * 990 / 1e6)
            with self.subTest(linux_ms=linux_ms):
                self.assertTrue(trial.clock_checks(*readings(linux_ms, linux_ms - short), FIXED, RATE)[1])
        self.assertFalse(trial.clock_checks(*readings(606000, 606000 - 3570), FIXED, RATE)[1])

    def test_the_rate_is_recorded_signed_and_null_when_linux_did_not_advance(self):
        self.assertEqual(trial.clock_checks(*readings(1000000, 999000), FIXED, RATE)[2]['rate_ppm'], -1000.0)
        self.assertEqual(trial.clock_checks(*readings(1000000, 1000250), FIXED, RATE)[2]['rate_ppm'], 250.0)
        self.assertIsNone(trial.clock_checks(*readings(0, 0), FIXED, RATE)[2]['rate_ppm'])

    def test_a_rate_outside_the_bound_fails_however_long_the_interval(self):
        for linux_ms in (3606000, 24 * 3600 * 1000):
            for sign in (-1, 1):
                off = sign * (round(linux_ms * RATE / 1e6) + FIXED + 1)
                self.assertFalse(trial.clock_checks(*readings(linux_ms, linux_ms + off), FIXED, RATE)[1])


class ResetTest(unittest.TestCase):
    """A clock that restarts loses far more than the rate allows."""

    HOUR = 3606000

    def test_a_restart_from_a_long_uptime_goes_backwards_and_fails_both(self):
        b, a = readings(self.HOUR, 0, start_millis=28000000)
        a['millis'] = [1800000, 1800000]
        self.assertEqual(trial.clock_checks(b, a, FIXED, RATE)[:2], (False, False))

    def test_a_restart_that_does_not_go_backwards_fails_the_advance(self):
        """Up for 10 s at the first reading and restarted half way through an hour: ahead of where it was, far short."""
        b, a = readings(self.HOUR, 0, start_millis=10000)
        a['millis'] = [1803000, 1803000]
        not_backwards, advanced, f = trial.clock_checks(b, a, FIXED, RATE)
        self.assertTrue(not_backwards)
        self.assertFalse(advanced)
        self.assertLess(f['rate_ppm'], -400000)

    def test_a_restart_as_late_as_the_bound_allows_is_the_only_one_not_seen(self):
        """What D39 said of the fixed tolerance, now of the scaled one: uptime plus time to the restart inside it."""
        bound = trial.clock_tolerance(self.HOUR, FIXED, RATE)
        self.assertEqual(bound, 7712.0)
        for lost_ms, want in ((bound, True), (bound + 1, False)):
            b, a = readings(self.HOUR, self.HOUR - lost_ms, start_millis=1000)
            self.assertEqual(trial.clock_checks(b, a, FIXED, RATE)[1], want, lost_ms)


class TrialTest(unittest.TestCase):
    """Through trial.run, on the fakes of test_trial_mcu, with its helpers and none of its tests."""

    setUp, trial, fresh, failed = (getattr(mcu.McuTrialTest, name) for name in ('setUp', 'trial', 'fresh', 'failed'))

    HOUR_ARGS = ['--probe', 'rpc', '--alarm-s', '3600']

    def hour(self, mcu_short_ms):
        return dict(rpc=mcu.good('rpc', t_s=100.0 + 3606, millis=50000 + 3606000 - mcu_short_ms), suspended_s=3599.7)

    def test_an_hour_at_the_measured_rate_passes_on_the_defaults(self):
        status, verdict, log, _ = self.trial(self.HOUR_ARGS, **self.hour(3521))
        self.assertEqual(status, 0, verdict)
        clock = verdict['mcu']['probes']['rpc']['clock']
        self.assertEqual(clock, {'linux_elapsed_ms': 3606000.0, 'mcu_elapsed_ms': 3602479.0, 'difference_ms': -3521.0,
                                 'rate_ppm': -976.4, 'tolerance_ms': 7712.0, 'tolerance_fixed_ms': FIXED,
                                 'tolerance_rate_ppm': RATE})
        self.assertEqual((log[0]['options']['clock_tolerance_ms'], log[0]['options']['clock_tolerance_ppm']),
                         (FIXED, RATE))

    def test_an_hour_past_the_bound_fails_the_one_check(self):
        for short in (7713, -7713):
            with self.subTest(short=short):
                self.fresh()
                status, verdict, _, _ = self.trial(self.HOUR_ARGS, **self.hour(short))
                self.assertEqual(status, 1)
                self.assertEqual(self.failed(verdict), {'rpc_clock_advanced'})

    def test_no_rate_is_the_fixed_tolerance_as_it_was(self):
        status, verdict, _, _ = self.trial(self.HOUR_ARGS + ['--clock-tolerance-ppm', '0'], **self.hour(3521))
        self.assertEqual(status, 1)
        self.assertEqual(self.failed(verdict), {'rpc_clock_advanced'})
        self.assertEqual(verdict['mcu']['probes']['rpc']['clock']['tolerance_ms'], 500.0)

    def test_a_restart_during_an_hour_fails(self):
        kw = self.hour(0)
        kw['rpc'][1]['millis'] = [1800000, 1800006]
        status, verdict, _, _ = self.trial(self.HOUR_ARGS, **kw)
        self.assertEqual(status, 1)
        self.assertEqual(self.failed(verdict), {'rpc_clock_advanced'})
        self.assertIn('--clock-tolerance-ppm', verdict['mcu']['reset_detection'])

    def test_the_rate_option_is_parsed_and_refused(self):
        def parse(*argv):
            return trial.parse(['s2idle', '--out', 'x', *argv])

        self.assertEqual(parse().clock_tolerance_ppm, RATE)
        self.assertEqual(parse('--clock-tolerance-ppm', '0').clock_tolerance_ppm, 0)
        self.assertEqual(parse('--clock-tolerance-ppm', '1500.5').clock_tolerance_ppm, 1500.5)
        for bad in ('-1', 'nan', 'inf', 'x', '1000000'):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                parse('--clock-tolerance-ppm', bad)


class AwakeTest(unittest.TestCase):
    """The same bound over an awake interval (issue #99), through trial.run on test_trial_mcu's AwakeTarget."""

    setUp, fresh, failed = (getattr(mcu.McuTrialCase, name) for name in ('setUp', 'fresh', 'failed'))
    trial = mcu.AwakeTest.trial

    def test_an_hour_awake_at_the_measured_rate_passes_and_infers_no_reset(self):
        status, verdict, _, _ = self.trial(['--probe', 'rpc', '--awake-s', '3600'],
                                           rpc=mcu.good('rpc', t_s=100.0 + 3606, millis=50000 + 3606000 - 3521))
        self.assertEqual(status, 0, self.failed(verdict))
        probe = verdict['mcu']['probes']['rpc']
        self.assertEqual((probe['clock']['rate_ppm'], probe['clock']['tolerance_ms']), (-976.4, 7712.0))
        self.assertFalse(probe['reset_inferred'])

    def test_a_reset_late_in_an_awake_hour_that_does_not_go_backwards_fails_the_advance(self):
        """Up 10 s at the first reading, reset by the command, and up 1803 s at the second: ahead, and far short."""
        status, verdict, _, _ = self.trial(
            ['--probe', 'rpc', '--awake-s', '3600', '--awake-command', mcu.RESET],
            rpc=[mcu.reading('rpc', 100.0, 10000)], reset=[mcu.reading('rpc', 3706.0, 1803000)])
        self.assertEqual(status, 1)
        self.assertEqual(self.failed(verdict), {'rpc_clock_advanced'})
        probe = verdict['mcu']['probes']['rpc']
        self.assertTrue(probe['reset_inferred'])
        self.assertLess(probe['clock']['rate_ppm'], -400000)

    def test_a_reset_lost_inside_the_bound_is_not_seen(self):
        """What D39 says of the bound holds awake too: a restart costing no more than the tolerance passes."""
        bound = trial.clock_tolerance(3606000, FIXED, RATE)
        for lost_ms, want in ((bound, 0), (bound + 1, 1)):
            with self.subTest(lost_ms=lost_ms):
                self.fresh()
                status, verdict, _, _ = self.trial(
                    ['--probe', 'rpc', '--awake-s', '3600', '--awake-command', mcu.RESET],
                    rpc=[mcu.reading('rpc', 100.0, 1000, span_ms=0)],
                    reset=[mcu.reading('rpc', 3706.0, int(1000 + 3606000 - lost_ms), span_ms=0)])
                self.assertEqual(status, want, verdict['mcu']['probes']['rpc']['clock'])
                self.assertEqual(verdict['mcu']['probes']['rpc']['reset_inferred'], bool(want))


if __name__ == '__main__':
    unittest.main()
