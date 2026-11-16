"""A window with no sample in it: continuity and wake fields, and no energy claim (issue #31).

Synthetic records only: no board, no Pico 2, no trace from a recorder. The
records a no-sensor recorder would emit are written here by hand, as
SPEC.md's contract describes them; `test_recorder_modes.py` passes the ones
`firmware/pico2/main.py` emits under stand-ins through the same analyzer.
"""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'host'))
import analyze
from analyze import Refusal, report

ENERGY_FIELDS = ('energy_j_covered_only', 'mean_w_covered', 'median_w', 'min_v', 'max_i')
START, END = 1000000, 21000000


def event(name, t_us, level=1):
    return dict(type='event', name=name, level=level, t_us=t_us)


def no_sensor_trace(end_us=22000000):
    """What a no-sensor recorder emits around a 20 s window: start, a heartbeat edge every 250 ms, one wake pulse, two marks."""
    d = [dict(type='start', sensor=False, levels=dict(heartbeat=0, wake=0, boot=0), t_us=0)]
    d += [event('heartbeat', t, level=n % 2) for n, t in enumerate(range(250000, end_us, 250000))]
    d += [dict(type='mark', name='request', t_us=START), dict(type='mark', name='ARM_PICO', delay_ms=15000, t_us=1000100),
          event('external_assert', 16000100), event('wake', 16000200), event('external_assert', 16200100, level=0),
          event('wake', 16200200, level=0), dict(type='mark', name='end', t_us=END)]
    return sorted(d, key=lambda r: r['t_us'])


def samples(count, step_us=10000, first_us=0):
    return [dict(type='sample', t_us=first_us + n * step_us, seq=n, p=.5, v=5, i=.1, saturated=False)
            for n in range(count)]


class NoSamples(unittest.TestCase):
    """REQ-024: a verdict, with the continuity fields, and nothing that reads as an energy figure."""

    def test_it_is_a_verdict_and_energy_is_not_measured(self):
        r = report(no_sensor_trace(), START, END)
        self.assertNotIn('error', r)
        self.assertIs(r['energy_measured'], False)
        self.assertIs(r['valid_energy'], False)
        self.assertEqual((r['samples'], r['gap_intervals'], r['duration_s']), (0, 0, 20.0))

    def test_no_energy_field_is_a_number(self):
        r = report(no_sensor_trace(), START, END)
        for field in ENERGY_FIELDS:
            self.assertIsNone(r[field], field)  # None, and so not 0 and not 0.0
        self.assertEqual((r['covered_s'], r['coverage_fraction']), (0, 0))

    def test_the_continuity_and_wake_fields_are_reported(self):
        r = report(no_sensor_trace(), START, END)
        self.assertEqual(r['heartbeat_edges'], 81)  # 1 s to 21 s every 250 ms, the window's bounds being inside it
        self.assertEqual(r['max_heartbeat_gap_s'], .25)
        self.assertEqual((r['boot_rising_edges'], r['wake_rising_edges']), (0, 1))
        self.assertEqual(r['wake_to_end_s'], 4.9998)
        self.assertIs(r['valid_continuity'], True)
        self.assertEqual(r['error_records'], 0)

    def test_a_stopped_heartbeat_and_a_boot_edge_are_seen(self):
        d = [r for r in no_sensor_trace() if not (r.get('name') == 'heartbeat' and 5000000 < r['t_us'] < 9000000)]
        d = sorted(d + [event('boot', 9000100), event('boot', 10000100, level=0)], key=lambda r: r['t_us'])
        r = report(d, START, END)
        self.assertEqual((r['max_heartbeat_gap_s'], r['boot_rising_edges']), (4.0, 1))
        self.assertIs(r['valid_continuity'], True)  # the record is whole; what it shows is the device's failure

    def test_an_empty_window_of_no_events_is_still_a_verdict(self):
        r = report([dict(type='start', sensor=False, t_us=0)], START, END)
        self.assertEqual((r['heartbeat_edges'], r['max_heartbeat_gap_s'], r['wake_to_end_s']), (0, 20.0, None))
        self.assertIs(r['energy_measured'], False)

    def test_a_sensor_trace_with_no_sample_in_the_window_gets_no_energy_either(self):
        # Samples before and after, none inside: nothing is carried into the window from outside it.
        d = samples(100) + samples(100, first_us=3000000)
        r = report(d, 1500000, 2500000)
        self.assertEqual((r['energy_measured'], r['valid_energy'], r['samples']), (False, False, 0))
        for field in ENERGY_FIELDS:
            self.assertIsNone(r[field], field)

    def test_one_sample_alone_is_still_refused(self):
        with self.assertRaises(Refusal) as raised:
            report(no_sensor_trace() + samples(1, first_us=5000000), START, END)
        self.assertEqual(raised.exception.why, dict(error='too-few-samples', samples=1))


class ValidContinuity(unittest.TestCase):
    """REQ-024: the record of edges is whole, as far as the trace shows."""

    def placed(self, extra, after_us):
        d = no_sensor_trace()
        at = max(n for n, r in enumerate(d) if r['t_us'] <= after_us) + 1
        return d[:at] + [extra] + d[at:]

    def test_a_lost_line_in_the_window_costs_it(self):
        r = report(self.placed(dict(type='parse_error', raw='{"type": "eve'), 7000000), START, END)
        self.assertEqual((r['valid_continuity'], r['error_records']), (False, 1))

    def test_a_lost_line_outside_the_window_does_not(self):
        for after_us in (500000, 21500000):
            r = report(self.placed(dict(type='parse_error', raw='x'), after_us), START, END)
            self.assertEqual((r['valid_continuity'], r['error_records']), (True, 0), after_us)

    def test_a_restarted_recorder_in_the_window_costs_it(self):
        r = report(self.placed(dict(type='start', sensor=False, t_us=7000001), 7000000), START, END)
        self.assertEqual((r['valid_continuity'], r['error_records']), (False, 1))

    def test_the_trace_s_own_start_before_the_window_does_not(self):
        self.assertIs(report(no_sensor_trace(), START, END)['valid_continuity'], True)
        self.assertIs(report(no_sensor_trace(), 0, END)['valid_continuity'], False)  # a window that begins at the start record

    def test_an_acquisition_error_costs_energy_and_not_continuity(self):
        d = sorted(samples(301) + [dict(type='acq_error', t_us=1500005)], key=lambda r: r['t_us'])
        r = report(d, 1000000, 2000000)
        self.assertEqual((r['valid_energy'], r['valid_continuity'], r['error_records']), (False, True, 1))

    def ended(self, *last):
        return report(no_sensor_trace(end_us=END) + list(last), START, END, whole=True)

    def test_an_operator_s_ending_costs_nothing(self):
        for reason in analyze.OPERATOR:
            r = self.ended(dict(type='capture_end', reason=reason, detail=None))
            self.assertEqual((r['valid_continuity'], r['capture_lost_in_window']), (True, False), reason)

    def test_the_line_an_operator_s_ending_cut_costs_nothing(self):
        r = self.ended(dict(type='parse_error', raw='{"ty', cut=True), dict(type='capture_end', reason='quit', detail=None))
        self.assertEqual((r['valid_continuity'], r['capture_cut_line'], r['error_records']), (True, True, 0))

    def test_a_lost_or_truncated_capture_that_reaches_the_window_costs_it(self):
        for last in ([dict(type='capture_end', reason='recorder_lost', detail='x')],
                     [dict(type='capture_end', reason='internal_error', detail='x')], []):
            r = self.ended(*last)
            self.assertEqual((r['valid_continuity'], r['capture_lost_in_window'], r['error_records']), (False, True, 0), last)

    def test_a_lost_capture_after_the_window_does_not(self):
        r = report(no_sensor_trace() + [dict(type='capture_end', reason='recorder_lost', detail='x')], START, END, whole=True)
        self.assertEqual((r['valid_continuity'], r['capture_lost_in_window']), (True, False))


class WithSamples(unittest.TestCase):
    """A window that has samples says so, and its continuity is judged by the same rule."""

    def test_a_clean_window(self):
        r = report(samples(101), 0, 1000000)
        self.assertEqual((r['energy_measured'], r['valid_energy'], r['valid_continuity']), (True, True, True))
        self.assertAlmostEqual(r['energy_j_covered_only'], .5)

    def test_a_window_that_fails_for_energy_alone_keeps_its_continuity(self):
        d = samples(101)
        d[50]['saturated'] = True
        r = report(d, 0, 1000000)
        self.assertEqual((r['energy_measured'], r['valid_energy'], r['valid_continuity']), (True, False, True))

    def test_a_lost_line_costs_both(self):
        d = samples(101)
        r = report(d[:50] + [dict(type='parse_error', raw='x')] + d[50:], 0, 1000000)
        self.assertEqual((r['valid_energy'], r['valid_continuity']), (False, False))


class CommandLine(unittest.TestCase):
    """analyze.py as it is run on a no-sensor trace: exit status 0, one JSON verdict, and null where energy would be."""

    def run_main(self, records):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'trace.ndjson'
            path.write_text(''.join(json.dumps(r) + '\n' for r in records))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = analyze.main([str(path), '--start', 'request', '--end', 'end'])
        return status, out.getvalue()

    def test_a_no_sensor_trace_is_a_verdict_with_null_energy(self):
        status, text = self.run_main(no_sensor_trace() + [dict(type='capture_end', reason='quit', detail=None)])
        verdict = json.loads(text)
        self.assertEqual(status, 0)
        self.assertNotIn('error', verdict)
        self.assertIn('"energy_j_covered_only": null', text)
        self.assertEqual((verdict['energy_measured'], verdict['valid_energy'], verdict['valid_continuity']),
                         (False, False, True))
        self.assertEqual((verdict['wake_rising_edges'], verdict['capture_end']), (1, 'quit'))

    def test_a_truncated_no_sensor_trace_is_not_valid_for_continuity(self):
        status, text = self.run_main(no_sensor_trace(end_us=END))
        verdict = json.loads(text)
        self.assertEqual((status, verdict['valid_continuity'], verdict['capture_end']), (0, False, None))

    def test_a_missing_mark_is_still_a_refusal(self):
        status, text = self.run_main([r for r in no_sensor_trace() if r.get('name') != 'end'])
        self.assertEqual((status, json.loads(text)), (2, dict(error='mark-missing', mark='end', count=0)))


if __name__ == '__main__':
    unittest.main()
