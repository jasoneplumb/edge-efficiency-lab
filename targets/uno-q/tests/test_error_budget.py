"""The analyzer's datasheet error budget and its `uncalibrated` marking (issue #154, D69).

Synthetic records only: no board, no trace, no measurement. The bounds are datasheet and vendor candidates, and every
number here is arithmetic on made-up codes.
"""
import copy
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'host'))
from analyze import BUDGET, NOMINAL, NOT_INCLUDED, report

START = dict(type='start', sensor=True, shunt_ohm=0.015, shunt_lsb_v=0.0000003125, bus_lsb_v=0.0001953125,
             period_us=10000, offset_v=0.0, gain=1.0, calibration=None, t_us=0)
TERMS = ('shunt_offset', 'shunt_gain', 'shunt_tolerance', 'bus_offset', 'bus_gain')
NAMED = dict(START, calibration='made-up-record', offset_v=0.0000004, gain=1.002)
V = 5.0  # code 25600
CODES = {0.05: 2400, 0.3: 14400, 1.0: 48000}  # amperes: shunt code over 15 mOhm


def raw(amps, count=101, first_us=10000, first_seq=0, sign=1):
    return [dict(type='sample', t_us=first_us + n * 10000, seq=first_seq + n, raw_s=sign * CODES[amps], raw_b=25600,
                 saturated=False) for n in range(count)]


def window(records, end=1010000):
    return report(records, 10000, end)  # 1 s: joules and watts are the same numbers


class Arithmetic(unittest.TestCase):

    def check(self, amps, percent):
        r = window([START] + raw(amps))
        power = V * amps
        want = dict(shunt_offset=V * 0.000001 / 0.015, shunt_gain=0.0005 * power, shunt_tolerance=0.001 * power,
                    bus_offset=0.0025 * amps, bus_gain=0.0005 * power)
        for figure in ('mean_w', 'energy_j'):
            got = r['uncertainty'][figure]
            self.assertEqual(set(got['terms']), set(TERMS))
            for name in TERMS:
                self.assertAlmostEqual(got['terms'][name], want[name], places=12, msg=(figure, name))
            self.assertAlmostEqual(got['worst_case_sum'], sum(want.values()), places=12)
            self.assertAlmostEqual(got['fraction_of_figure'], sum(want.values()) / power, places=12)
        self.assertEqual(round(100 * r['uncertainty']['mean_w']['fraction_of_figure'], 2), percent)
        self.assertIsNone(r['uncertainty_absent_because'])

    def test_at_50_ma(self):
        self.check(0.05, 0.38)

    def test_at_300_ma(self):
        self.check(0.3, 0.27)

    def test_at_1_a(self):
        self.check(1.0, 0.26)

    def test_energy_and_mean_power_differ_by_the_covered_time(self):
        r = window([START] + raw(0.3, count=201), end=2010000)
        e, w = r['uncertainty']['energy_j'], r['uncertainty']['mean_w']
        for name in TERMS:
            self.assertAlmostEqual(e['terms'][name], 2 * w['terms'][name], places=12)
        self.assertAlmostEqual(e['worst_case_sum'], 2 * w['worst_case_sum'], places=12)

    def test_time_a_gap_leaves_uncovered_is_not_bounded(self):
        d = [START] + raw(1.0)
        del d[20]
        r = window(d)
        self.assertAlmostEqual(r['uncertainty']['energy_j']['terms']['shunt_tolerance'], 0.001 * 5.0 * 0.98)
        self.assertAlmostEqual(r['uncertainty']['mean_w']['terms']['shunt_tolerance'], 0.001 * 5.0)

    def test_a_negative_current_does_not_shrink_the_bound(self):
        down = window([START] + raw(0.3, sign=-1))['uncertainty']['mean_w']
        up = window([START] + raw(0.3))['uncertainty']['mean_w']
        for name in TERMS:
            self.assertAlmostEqual(down['terms'][name], up['terms'][name], places=12)
        self.assertAlmostEqual(down['fraction_of_figure'], up['fraction_of_figure'])

    def test_samples_that_carry_their_values_are_bounded_the_same(self):
        old = [dict(s, v=5.0, i=1.0, p=5.0) for s in raw(1.0)]
        self.assertAlmostEqual(window([START] + old)['uncertainty']['mean_w']['terms']['shunt_tolerance'], 0.005)

    def test_the_verdict_carries_each_constant_s_source_and_what_is_left_out(self):
        u = window([START] + raw(0.3))['uncertainty']
        self.assertEqual(u['constants'], BUDGET)
        self.assertEqual(set(u['constants']), set(TERMS))
        for c in u['constants'].values():
            self.assertEqual(c['kind'], 'maximum')
            self.assertTrue(c['source'] and c['unit'])
        self.assertEqual(u['not_included'], NOT_INCLUDED)
        self.assertTrue({'shunt_solder_and_layout', 'shunt_temperature_coefficient', 'temperature_drift',
                         'aliasing'} <= set(u['not_included']))


class Marking(unittest.TestCase):

    def judged(self, start, **kw):
        r = window([start] + raw(0.3), **kw)
        return r['uncalibrated'], r['uncalibrated_reasons'], r['uncertainty_absent_because']

    def test_the_recorder_s_nominal_constants_are_uncalibrated(self):
        self.assertEqual(self.judged(START),
                         (True, ['no-calibration-named', 'nominal-shunt-ohm', 'no-offset', 'unit-gain'], None))

    def test_a_start_record_from_before_the_field_is_uncalibrated(self):
        old = {k: v for k, v in START.items() if k != 'calibration'}
        self.assertTrue(self.judged(old)[0])

    def test_a_named_calibration_that_set_the_gain_is_not_marked(self):
        self.assertEqual(self.judged(NAMED), (False, [], 'calibrated'))
        self.assertIsNone(window([NAMED] + raw(0.3))['uncertainty'])

    def test_a_named_calibration_that_set_the_shunt_is_not_marked(self):
        self.assertEqual(self.judged(dict(NAMED, shunt_ohm=0.01502, gain=1.0))[:2], (False, []))

    def test_a_measured_offset_of_zero_does_not_mark_a_named_calibration(self):
        self.assertFalse(self.judged(dict(NAMED, offset_v=0.0))[0])

    def test_changed_numbers_with_no_name_stay_marked_and_get_no_bound(self):
        for name in (None, '', '  ', True, 1):
            with self.subTest(name=name):
                self.assertEqual(self.judged(dict(NAMED, calibration=name)),
                                 (True, ['no-calibration-named', 'nominal-shunt-ohm'], 'constants-not-nominal'))

    def test_a_name_over_the_nominal_scale_stays_marked(self):
        self.assertEqual(self.judged(dict(START, calibration='made-up-record')),
                         (True, ['nominal-shunt-ohm', 'no-offset', 'unit-gain'], None))
        offset_only = dict(START, calibration='made-up-record', offset_v=0.0000004)
        self.assertEqual(self.judged(offset_only),
                         (True, ['nominal-shunt-ohm', 'unit-gain'], 'constants-not-nominal'))

    def test_nominal_printed_in_single_precision_is_still_nominal(self):
        got = self.judged(dict(START, calibration='made-up-record', shunt_ohm=0.0149999997))
        self.assertTrue(got[0])
        self.assertIsNone(got[2])

    def test_one_uncalibrated_sample_marks_the_window_in_either_order(self):
        for first, second in ((START, NAMED), (NAMED, START)):
            r = window([first] + raw(0.3, count=50) + [second] + raw(0.3, count=51, first_us=510000))
            self.assertTrue(r['uncalibrated'])
            self.assertEqual(r['uncertainty_absent_because'], 'constants-not-nominal')

    def test_samples_outside_the_window_do_not_mark_it(self):
        r = window([NAMED] + raw(0.3) + [START] + raw(0.3, count=5, first_us=2000000))
        self.assertFalse(r['uncalibrated'])

    def test_values_with_no_constants_are_marked_and_not_bounded(self):
        old = [dict(s, v=5.0, i=1.0, p=5.0) for s in raw(1.0)]
        r = window(old)
        self.assertEqual((r['uncalibrated'], r['uncalibrated_reasons'], r['uncertainty'], r['uncertainty_absent_because']),
                         (True, ['constants-missing'], None, 'constants-missing'))

    def test_no_sample_is_neither_calibrated_nor_not(self):
        r = window([START])
        self.assertEqual((r['uncalibrated'], r['uncalibrated_reasons'], r['uncertainty'], r['uncertainty_absent_because']),
                         (None, None, None, 'no-energy'))

    def test_a_window_with_nothing_covered_has_no_bound_and_keeps_the_marking(self):
        r = window([START] + [dict(s, saturated=True) for s in raw(0.3)])
        self.assertEqual((r['uncalibrated'], r['uncertainty'], r['uncertainty_absent_because']),
                         (True, None, 'nothing-covered'))

    def test_the_marking_does_not_change_the_window_s_validity(self):
        for start in (START, NAMED):
            self.assertTrue(window([copy.deepcopy(start)] + raw(0.3))['valid_energy'])


class Recorder(unittest.TestCase):

    def test_the_committed_recorder_is_nominal_and_names_no_calibration(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / 'firmware' / 'pico2' / 'main.py').read_text()
        constant = lambda name: re.search(r'^%s = ([^ #\n]+)' % name, source, re.M).group(1)
        self.assertEqual(constant('CALIBRATION'), 'None')
        for name, key in (('SHUNT_OHM', 'shunt_ohm'), ('OFFSET_V', 'offset_v'), ('GAIN', 'gain')):
            self.assertEqual(float(constant(name)), NOMINAL[key])


if __name__ == '__main__':
    unittest.main()
