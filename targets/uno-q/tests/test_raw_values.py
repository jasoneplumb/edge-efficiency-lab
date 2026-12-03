"""The analyzer turns a sample's raw codes into volts, amperes and watts (D66, issue #8).

The recorder emits raw codes only, because turning a float into text costs about 2.2 ms on an RP2040. Synthetic
records only: no board, no trace, no measurement. Every number here is arithmetic on made-up codes.
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'host'))
from analyze import Refusal, report, valued

START = dict(type='start', sensor=True, shunt_ohm=0.015, shunt_lsb_v=0.0000003125, bus_lsb_v=0.0001953125,
             period_us=10000, offset_v=0.0, gain=1.0, t_us=0)
RAW_S, RAW_B = 32000, 25600  # 10 mV over 15 mOhm, 5.0 V


def raw(count, first_us=10000, step_us=10000, raw_s=RAW_S, raw_b=RAW_B, first_seq=0):
    return [dict(type='sample', t_us=first_us + n * step_us, seq=first_seq + n, raw_s=raw_s, raw_b=raw_b, missed=0,
                 errors=0, saturated=False, conversion_start_us=first_us + n * step_us - 4000) for n in range(count)]


class FromCodes(unittest.TestCase):

    def test_values_follow_the_start_records_constants(self):
        r = next(x for x in valued([START] + raw(1), 0, 10 ** 9)[0] if x['type'] == 'sample')
        self.assertAlmostEqual(r['v'], 5.0)
        self.assertAlmostEqual(r['i'], 0.01 / 0.015)
        self.assertAlmostEqual(r['p'], 5.0 * 0.01 / 0.015)

    def test_offset_and_gain_are_applied_as_the_spec_says(self):
        start = dict(START, offset_v=0.002, gain=1.5)
        r = next(x for x in valued([start] + raw(1), 0, 10 ** 9)[0] if x['type'] == 'sample')
        self.assertAlmostEqual(r['i'], (0.01 - 0.002) / 0.015 * 1.5)
        self.assertAlmostEqual(r['p'], 5.0 * (0.01 - 0.002) / 0.015 * 1.5)

    def test_a_negative_shunt_code_gives_a_negative_current(self):
        r = next(x for x in valued([START] + raw(1, raw_s=-RAW_S), 0, 10 ** 9)[0] if x['type'] == 'sample')
        self.assertAlmostEqual(r['i'], -0.01 / 0.015)

    def test_the_window_is_integrated_from_the_codes_and_says_so(self):
        v = report([START] + raw(101), 10000, 1010000)
        self.assertTrue(v['valid_energy'])
        self.assertEqual(v['sample_values'], 'raw_codes')
        self.assertAlmostEqual(v['energy_j_covered_only'], 5.0 * 0.01 / 0.015 * 1.0)
        self.assertAlmostEqual(v['min_v'], 5.0)
        self.assertAlmostEqual(v['max_i'], 0.01 / 0.015)

    def test_a_restarted_recorder_s_samples_use_its_own_start_record(self):
        later = dict(START, gain=2.0, t_us=0)
        d = [START] + raw(3) + [later] + raw(3, first_seq=0)
        got = [x['i'] for x in valued(d, 0, 10 ** 9)[0] if x['type'] == 'sample']
        for i, want in zip(got, [0.01 / 0.015] * 3 + [2 * 0.01 / 0.015] * 3):
            self.assertAlmostEqual(i, want)

    def test_samples_that_carry_their_values_are_used_as_they_are(self):
        old = [dict(s, v=1.0, i=2.0, p=3.0) for s in raw(101)]
        v = report([START] + old, 10000, 1010000)
        self.assertEqual(v['sample_values'], 'recorder')
        self.assertAlmostEqual(v['energy_j_covered_only'], 3.0)
        self.assertEqual((v['min_v'], v['max_i']), (1.0, 2.0))


class Refused(unittest.TestCase):

    def test_codes_with_no_start_record_are_refused_not_guessed(self):
        with self.assertRaises(Refusal) as c:
            report(raw(101), 10000, 1010000)
        self.assertEqual(c.exception.why, dict(error='sample-constants-missing', t_us=10000, seq=0))

    def test_a_start_record_without_the_sensor_s_constants_gives_none(self):
        no_sensor = dict(type='start', sensor=False, levels=dict(heartbeat=0, wake=0, boot=0), t_us=0)
        with self.assertRaises(Refusal) as c:
            report([no_sensor] + raw(101), 10000, 1010000)
        self.assertEqual(c.exception.why['error'], 'sample-constants-missing')

    def test_a_start_record_without_the_sensor_s_constants_replaces_an_earlier_one(self):
        no_sensor = dict(type='start', sensor=False, levels=dict(heartbeat=0, wake=0, boot=0), t_us=0)
        with self.assertRaises(Refusal):
            report([START, no_sensor] + raw(101), 10000, 1010000)

    def test_codes_outside_the_window_do_not_stop_it(self):
        d = raw(5, first_us=0) + [START] + raw(101, first_us=100000, first_seq=5)
        v = report(d, 100000, 1100000)
        self.assertEqual(v['sample_values'], 'raw_codes')


if __name__ == '__main__':
    unittest.main()
