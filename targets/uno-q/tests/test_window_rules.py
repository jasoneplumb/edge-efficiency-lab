"""The analyzer's rules for refusing a window, each shown to fire (issue #5).

Synthetic records only: no board, no trace, no measurement. test_analysis.py
holds the three tests the archive came with and is left as received. The
placement of a parse_error record is issue #3's and is not tested here.
"""
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'host'))
import analyze
from analyze import Refusal, mark, report

# 1/64 s. Exact in binary floating point, so a coverage fraction built from
# whole steps is exact and the 98% threshold can be met with equality.
STEP_US = 15625


def samples(count, step_us=10000, first_us=0):
    """`count` consecutive samples of a constant 0.5 W load, as the recorder emits them."""
    return [dict(type='sample', t_us=first_us + n * step_us, seq=n, p=.5, v=5, i=.1, saturated=False)
            for n in range(count)]


def event(name, t_us, level=1):
    return dict(type='event', name=name, level=level, t_us=t_us)


class SampleRules(unittest.TestCase):
    """REQ-007 and REQ-008: what stops an interval from being integrated."""

    def test_clean_window_is_valid(self):
        r = report(samples(101), 0, 1000000)
        self.assertTrue(r['valid_energy'])
        self.assertEqual(r['gap_intervals'], 0)
        self.assertEqual(r['error_records'], 0)
        self.assertAlmostEqual(r['coverage_fraction'], 1.0)

    def test_saturated_sample_invalidates_and_is_not_integrated(self):
        d = samples(101)
        d[50]['saturated'] = True
        r = report(d, 0, 1000000)
        self.assertFalse(r['valid_energy'])
        # Both intervals that touch the saturated sample are dropped.
        self.assertEqual(r['gap_intervals'], 2)
        self.assertAlmostEqual(r['covered_s'], .98)
        self.assertAlmostEqual(r['energy_j_covered_only'], .49)
        self.assertEqual(r['saturated_samples'], 1)  # the verdict says why, not only that it is invalid (issue #119)

    def test_saturated_sample_outside_the_window_is_ignored(self):
        d = samples(301)
        d[50]['saturated'] = True
        r = report(d, 1000000, 2000000)
        self.assertTrue(r['valid_energy'])
        self.assertEqual(r['gap_intervals'], 0)
        self.assertEqual(r['saturated_samples'], 0)

    def test_skipped_sequence_number_invalidates(self):
        # Timestamps stay evenly spaced, so only the sequence rule can fire,
        # and coverage stays above the threshold.
        d = samples(101)
        for s in d[50:]:
            s['seq'] += 1
        r = report(d, 0, 1000000)
        self.assertFalse(r['valid_energy'])
        self.assertEqual(r['gap_intervals'], 1)
        self.assertGreaterEqual(r['coverage_fraction'], .98)
        self.assertAlmostEqual(r['energy_j_covered_only'], .495)

    def test_repeated_and_backward_sequence_numbers_invalidate(self):
        for delta in (-1, -2):
            d = samples(101)
            for s in d[50:]:
                s['seq'] += delta
            r = report(d, 0, 1000000)
            self.assertFalse(r['valid_energy'], delta)
            self.assertEqual(r['gap_intervals'], 1, delta)

    def long_interval(self, dt_us):
        """10 s of samples with one interval of dt_us between consecutive sequence numbers."""
        d = samples(1001)
        for s in d[500:]:
            s['t_us'] += dt_us - 10000
        return report(d, 0, d[-1]['t_us'])

    def test_interval_longer_than_25_ms_invalidates(self):
        r = self.long_interval(30000)
        self.assertFalse(r['valid_energy'])
        self.assertEqual(r['gap_intervals'], 1)
        # The window is long enough that coverage alone would have passed.
        self.assertGreaterEqual(r['coverage_fraction'], .98)
        # 999 intervals of 10 ms are integrated; the 30 ms one is not bridged.
        self.assertAlmostEqual(r['covered_s'], 9.99)
        self.assertAlmostEqual(r['energy_j_covered_only'], 4.995)

    def test_25_ms_limit_from_both_sides(self):
        at = self.long_interval(25000)
        self.assertTrue(at['valid_energy'])
        self.assertEqual(at['gap_intervals'], 0)
        over = self.long_interval(25001)
        self.assertFalse(over['valid_energy'])
        self.assertEqual(over['gap_intervals'], 1)

    def test_repeated_and_backward_timestamps_invalidate(self):
        for dt_us in (0, -5000):
            r = self.long_interval(dt_us)
            self.assertFalse(r['valid_energy'], dt_us)
            self.assertGreaterEqual(r['gap_intervals'], 1, dt_us)

    def test_window_must_be_positive_and_not_hold_one_sample_alone(self):  # none at all is a verdict: test_continuity_only.py
        d = samples(101)
        for start, end, why in (
                (500000, 500000, dict(error='window-not-positive', start_us=500000, end_us=500000)),
                (500000, 400000, dict(error='window-not-positive', start_us=500000, end_us=400000)),
                (500000, 509999, dict(error='too-few-samples', samples=1))):
            with self.assertRaises(Refusal) as raised:
                report(d, start, end)
            self.assertEqual(raised.exception.why, why)


class CoverageThreshold(unittest.TestCase):
    """REQ-008: at least 98% of the window is covered. No gap, no error record, only missing ends."""

    WINDOW_US = 100 * STEP_US

    def assert_only_coverage_decides(self, r):
        self.assertEqual(r['gap_intervals'], 0)
        self.assertEqual(r['error_records'], 0)

    def test_exactly_98_percent_is_valid(self):
        r = report(samples(99, STEP_US), 0, self.WINDOW_US)  # 98 of 100 steps
        self.assertEqual(r['coverage_fraction'], .98)
        self.assertTrue(r['valid_energy'])
        self.assert_only_coverage_decides(r)

    def test_one_step_short_is_invalid(self):
        r = report(samples(98, STEP_US), 0, self.WINDOW_US)  # 97 of 100 steps
        self.assertEqual(r['coverage_fraction'], .97)
        self.assertFalse(r['valid_energy'])
        self.assert_only_coverage_decides(r)

    def test_one_microsecond_short_is_invalid(self):
        r = report(samples(99, STEP_US), 0, self.WINDOW_US + 1)
        self.assertLess(r['coverage_fraction'], .98)
        self.assertFalse(r['valid_energy'])
        self.assert_only_coverage_decides(r)

    def test_samples_missing_at_the_start_count_like_those_at_the_end(self):
        late = samples(98, STEP_US, first_us=3 * STEP_US)  # steps 3 to 100: 97 covered
        r = report(late, 0, self.WINDOW_US)
        self.assertFalse(r['valid_energy'])
        self.assert_only_coverage_decides(r)
        r = report(samples(99, STEP_US, first_us=2 * STEP_US), 0, self.WINDOW_US)  # 98 covered
        self.assertTrue(r['valid_energy'])

    def test_full_coverage_is_valid(self):
        r = report(samples(101, STEP_US), 0, self.WINDOW_US)
        self.assertEqual(r['coverage_fraction'], 1.0)
        self.assertTrue(r['valid_energy'])


class ErrorRecords(unittest.TestCase):
    """REQ-008: an acq_error or a start record in the window invalidates it; one outside does not."""

    START, END = 1000000, 2000000

    def with_record(self, kind, t_us):
        extra = dict(type=kind, t_us=t_us)
        d = sorted(samples(301) + [extra], key=lambda r: r['t_us'])
        return report(d, self.START, self.END)

    def test_inside_the_window(self):
        for kind in ('acq_error', 'start'):
            for t_us in (self.START, 1500005, self.END):  # the window's bounds are inside it
                r = self.with_record(kind, t_us)
                self.assertEqual(r['error_records'], 1, (kind, t_us))
                self.assertFalse(r['valid_energy'], (kind, t_us))
                # Nothing else is wrong with the window.
                self.assertEqual(r['gap_intervals'], 0, (kind, t_us))
                self.assertAlmostEqual(r['coverage_fraction'], 1.0)

    def test_outside_the_window(self):
        for kind in ('acq_error', 'start'):
            for t_us in (5, self.START - 1, self.END + 1, 2999995):
                r = self.with_record(kind, t_us)
                self.assertEqual(r['error_records'], 0, (kind, t_us))
                self.assertTrue(r['valid_energy'], (kind, t_us))

    def test_each_record_is_counted(self):
        d = samples(301) + [dict(type='acq_error', t_us=1200000), dict(type='acq_error', t_us=1300000),
                            dict(type='start', t_us=1400000), dict(type='acq_error', t_us=2500000)]
        self.assertEqual(report(d, self.START, self.END)['error_records'], 3)


class Heartbeat(unittest.TestCase):
    """REQ-009: heartbeat edge count and the longest stretch without one, window ends included."""

    def gap(self, edges_us, start=0, end=1000000):
        d = samples(301) + [event('heartbeat', t, level=n % 2) for n, t in enumerate(edges_us)]
        r = report(d, start, end)
        return r['heartbeat_edges'], r['max_heartbeat_gap_s']

    def test_no_heartbeat_gives_the_whole_window(self):
        self.assertEqual(self.gap([]), (0, 1.0))

    def test_evenly_spaced(self):
        edges, gap = self.gap(range(100000, 1000000, 100000))
        self.assertEqual(edges, 9)
        self.assertAlmostEqual(gap, .1)

    def test_longest_gap_between_edges(self):
        edges, gap = self.gap([100000, 200000, 650000, 700000, 900000])
        self.assertEqual(edges, 5)
        self.assertAlmostEqual(gap, .45)

    def test_stretch_from_window_start_to_first_edge(self):
        edges, gap = self.gap([400000, 500000, 600000, 700000, 800000, 900000])
        self.assertEqual(edges, 6)
        self.assertAlmostEqual(gap, .4)

    def test_stretch_from_last_edge_to_window_end(self):
        edges, gap = self.gap([100000, 200000, 300000, 400000])
        self.assertEqual(edges, 4)
        self.assertAlmostEqual(gap, .6)

    def test_single_edge_splits_the_window(self):
        self.assertEqual(self.gap([250000]), (1, .75))

    def test_edges_outside_the_window_do_not_count(self):
        # Heartbeat is present before and after, and absent in the window.
        edges, gap = self.gap([900000, 950000, 2050000, 2100000], start=1000000, end=2000000)
        self.assertEqual(edges, 0)
        self.assertAlmostEqual(gap, 1.0)

    def test_both_edge_directions_count(self):
        d = samples(101) + [event('heartbeat', 300000, level=1), event('heartbeat', 600000, level=0)]
        r = report(d, 0, 1000000)
        self.assertEqual(r['heartbeat_edges'], 2)
        self.assertAlmostEqual(r['max_heartbeat_gap_s'], .4)


class WakeEdges(unittest.TestCase):
    """REQ-009: the time from a single wake edge to the window's end, and nothing when it is not single."""

    def wake(self, *events):
        r = report(samples(101) + list(events), 0, 1000000)
        return r['wake_rising_edges'], r['wake_to_end_s']

    def test_no_wake_edge(self):
        self.assertEqual(self.wake(), (0, None))

    def test_one_wake_edge(self):
        self.assertEqual(self.wake(event('wake', 250000)), (1, .75))

    def test_two_wake_edges(self):
        self.assertEqual(self.wake(event('wake', 250000), event('wake', 600000)), (2, None))

    def test_falling_edge_is_not_a_wake(self):
        self.assertEqual(self.wake(event('wake', 450000, level=0)), (0, None))
        self.assertEqual(self.wake(event('wake', 250000), event('wake', 450000, level=0)), (1, .75))

    def test_wake_edge_outside_the_window_does_not_count(self):
        r = report(samples(301) + [event('wake', 500000), event('wake', 1250000)], 1000000, 2000000)
        self.assertEqual((r['wake_rising_edges'], r['wake_to_end_s']), (1, .75))

    def test_boot_marker_counts_rising_edges_only(self):
        d = samples(101) + [event('boot', 100000), event('boot', 200000, level=0), event('boot', 700000)]
        self.assertEqual(report(d, 0, 1000000)['boot_rising_edges'], 2)


class MarkerLookup(unittest.TestCase):
    """REQ-006: each mark must occur exactly once in the trace, or the analysis is refused."""

    def trace(self):
        return ([dict(type='start', t_us=0)] + samples(301, first_us=10)
                + [dict(type='mark', name='sleep', t_us=1000010), dict(type='mark', name='awake', t_us=2000010)])

    def assert_refused(self, records, name, error, count):
        with self.assertRaises(Refusal) as raised:
            mark(records, name)
        self.assertEqual(raised.exception.why, dict(error=error, mark=name, count=count))

    def test_single_mark_gives_its_time(self):
        self.assertEqual(mark(self.trace(), 'sleep'), 1000010)
        self.assertEqual(mark(self.trace(), 'awake'), 2000010)

    def test_missing_mark_is_refused(self):
        self.assert_refused(self.trace(), 'nosuch', 'mark-missing', 0)
        self.assert_refused([], 'sleep', 'mark-missing', 0)

    def test_duplicated_mark_is_refused(self):
        d = self.trace() + [dict(type='mark', name='sleep', t_us=2500000)]
        self.assert_refused(d, 'sleep', 'mark-repeated', 2)
        self.assertEqual(mark(d, 'awake'), 2000010)

    def test_mark_repeated_at_the_same_time_is_still_refused(self):
        d = self.trace() + [dict(type='mark', name='sleep', t_us=1000010)]
        self.assert_refused(d, 'sleep', 'mark-repeated', 2)

    def test_only_mark_records_are_marks(self):
        d = self.trace() + [event('sleep', 1500000), dict(type='command_error', name='awake', t_us=1600000)]
        self.assertEqual(mark(d, 'sleep'), 1000010)
        self.assertEqual(mark(d, 'awake'), 2000010)
        self.assert_refused(d, 'heartbeat', 'mark-missing', 0)

    def test_names_match_exactly(self):
        for name in ('slee', 'sleep ', 'Sleep', ''):
            self.assert_refused(self.trace(), name, 'mark-missing', 0)



class CommandLine(unittest.TestCase):
    """analyze.py as it is run: one JSON object on stdout, a verdict with exit status 0 or a refusal with 2 (issue #24)."""

    trace = MarkerLookup.trace

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = pathlib.Path(tmp.name) / 'trace.ndjson'

    def write(self, records, tail=''):
        self.path.write_text(''.join(json.dumps(r) + '\n' for r in records) + tail)

    def run_main(self, start='sleep', end='awake'):
        """Returns (exit status, the one JSON object on stdout). A refusal that raises fails the test here."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = analyze.main([str(self.path), '--start', start, '--end', end])
        return status, json.loads(out.getvalue())

    def assert_refused(self, why, **marks):
        self.assertEqual(self.run_main(**marks), (2, why))

    def test_command_line_reports_the_window_between_two_marks(self):
        # The window runs to the trace's last record, so the trace must say the operator ended it (REQ-018, issue #22).
        self.write(self.trace() + [dict(type='capture_end', reason='quit', detail=None)])
        status, verdict = self.run_main()
        self.assertEqual(status, 0)
        self.assertNotIn('error', verdict)
        self.assertEqual(verdict['duration_s'], 1.0)
        self.assertEqual(verdict['samples'], 101)
        self.assertTrue(verdict['valid_energy'])
        self.assertAlmostEqual(verdict['energy_j_covered_only'], .5)

    def test_a_window_that_is_not_valid_is_a_verdict_and_not_a_refusal(self):
        d = self.trace()
        del d[150]  # a sample inside the window
        self.write(d + [dict(type='capture_end', reason='quit', detail=None)])
        status, verdict = self.run_main()
        self.assertEqual(status, 0)
        self.assertNotIn('error', verdict)
        self.assertFalse(verdict['valid_energy'])

    def test_a_missing_mark_is_refused(self):
        self.write(self.trace())
        self.assert_refused(dict(error='mark-missing', mark='nosuch', count=0), end='nosuch')
        self.assert_refused(dict(error='mark-missing', mark='nosuch', count=0), start='nosuch')

    def test_a_duplicated_mark_is_refused(self):
        self.write(self.trace() + [dict(type='mark', name='awake', t_us=2500000)])
        self.assert_refused(dict(error='mark-repeated', mark='awake', count=2))

    def test_marks_in_the_wrong_order_are_refused(self):
        self.write(self.trace())
        self.assert_refused(dict(error='window-not-positive', start_us=2000010, end_us=1000010),
                            start='awake', end='sleep')

    def test_a_window_with_fewer_than_two_samples_is_refused(self):
        self.write(self.trace() + [dict(type='mark', name='soon', t_us=1005010)])
        self.assert_refused(dict(error='too-few-samples', samples=1), end='soon')

    def test_a_trace_that_cannot_be_read_is_refused(self):
        status, why = self.run_main()  # never written
        self.assertEqual((status, why['error']), (2, 'trace-unreadable'))
        self.assertIn('FileNotFoundError', why['detail'])
        self.path.write_bytes(b'{"type": "mark", "name": "sleep", "t_us": 1}\n\xff\xfe\n')
        status, why = self.run_main()
        self.assertEqual((status, why['error']), (2, 'trace-unreadable'))
        self.assertIn('UnicodeDecodeError', why['detail'])

    def test_a_trace_cut_in_the_middle_of_a_line_is_refused_and_the_line_is_named(self):
        # From #22: such a trace used to end the analyzer on a JSONDecodeError.
        self.write(self.trace(), tail='{"type": "sam')
        status, why = self.run_main()
        self.assertEqual((status, why['error'], why['line']), (2, 'trace-malformed', len(self.trace()) + 1))
        self.assertIn('JSONDecodeError', why['detail'])

    def test_a_line_that_is_not_a_json_object_is_refused(self):
        for n, line in ((1, '[1, 2]'), (1, '7'), (1, 'null'), (1, 'not json')):
            self.write([], tail=line + '\n' + ''.join(json.dumps(r) + '\n' for r in self.trace()))
            status, why = self.run_main()
            self.assertEqual((status, why['error'], why['line']), (2, 'trace-malformed', n), line)

    def test_blank_lines_are_not_records_and_do_not_shift_the_line_number(self):
        self.write(self.trace()[:2], tail='\n  \n{"type": "sam\n')
        self.assertEqual(self.run_main()[1]['line'], 5)
        self.write(self.trace() + [dict(type='capture_end', reason='quit', detail=None)], tail='\n\n')
        self.assertEqual(self.run_main()[0], 0)

    def test_a_record_the_analyzer_cannot_use_is_refused_and_not_a_traceback(self):
        d = self.trace()
        del d[150]['seq']  # not `p`: a sample without its values is converted from its codes or refused (D66)
        self.write(d)
        status, why = self.run_main()
        self.assertEqual((status, why), (2, dict(error='internal-error', detail="KeyError: 'seq'")))

    def run_script(self, start='sleep', end='awake'):
        return subprocess.run([sys.executable, str(pathlib.Path(analyze.__file__)), str(self.path),
                               '--start', start, '--end', end], capture_output=True, text=True, timeout=60)

    def test_the_script_exits_2_on_a_refusal_with_nothing_on_stderr(self):
        self.write(self.trace())
        for marks, error in ((dict(end='nosuch'), 'mark-missing'), (dict(start='awake', end='sleep'), 'window-not-positive')):
            done = self.run_script(**marks)
            self.assertEqual((done.returncode, done.stderr), (2, ''))
            self.assertEqual(json.loads(done.stdout)['error'], error)

    def test_the_script_exits_0_on_a_verdict(self):
        self.write(self.trace() + [dict(type='capture_end', reason='quit', detail=None)])
        done = self.run_script()
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertTrue(json.loads(done.stdout)['valid_energy'])


if __name__ == '__main__':
    unittest.main()
