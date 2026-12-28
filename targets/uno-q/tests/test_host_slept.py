"""Issue #148: capture.py's host_slept record has no t_us, and the analyzer counts it like a parse_error.

While the bench host sleeps the recorder's loop stalls on its output and does not poll its input pins, so an edge can
be missed: a window the host slept through must not report `valid_continuity` (REQ-024), and its energy is void as
for any error record in it (REQ-008). Synthetic records only: no board, no recorder and no host sleep.
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'host'))
from analyze import errors, report

WINDOW = (1000000, 2000000)


def samples(count=301):
    return [dict(type='sample', t_us=n * 10000, seq=n, p=.5, v=5, i=.1) for n in range(count)]


def slept(parted_s=600.123):
    return dict(type='host_slept', parted_s=parted_s, host_monotonic_ns=1)


def trace_with(index, window=WINDOW, **kw):
    """Samples with unbroken sequence numbers and a host_slept record before the one at `index`."""
    d = samples()
    d.insert(index, dict(slept(), **kw))
    return report(d, *window)


class HostSleptRecord(unittest.TestCase):
    def test_a_sleep_inside_the_window_voids_continuity_and_energy(self):
        for k in (101, 150, 200):
            r = trace_with(k)
            self.assertEqual(r['error_records'], 1, k)
            self.assertFalse(r['valid_continuity'], k)
            self.assertFalse(r['valid_energy'], k)
            self.assertEqual(r['gap_intervals'], 0, 'the sequence is whole: only the record says the host slept')

    def test_a_sleep_whose_span_touches_the_window_edge_counts(self):
        for k in (100, 201):
            r = trace_with(k)
            self.assertEqual(r['error_records'], 1, k)
            self.assertFalse(r['valid_continuity'], k)

    def test_a_sleep_outside_the_window_costs_it_nothing(self):
        for k in (0, 10, 99, 202, 301):
            r = trace_with(k)
            self.assertEqual(r['error_records'], 0, k)
            self.assertTrue(r['valid_continuity'], k)
            self.assertTrue(r['valid_energy'], k)

    def test_a_sleep_with_no_timed_neighbour_on_one_side(self):
        self.assertFalse(trace_with(0, (0, 1000000))['valid_continuity'])
        self.assertFalse(trace_with(301, (2000000, 3000000))['valid_continuity'])

    def test_each_sleep_is_counted(self):
        d = samples()
        d[150:150] = [slept(), slept(-3600.0), slept(1.5)]
        r = report(d, *WINDOW)
        self.assertEqual(r['error_records'], 3)
        self.assertFalse(r['valid_continuity'])

    def test_a_sleep_across_a_recorder_restart_may_lie_on_either_clock(self):
        d = samples() + [slept()] + [dict(type='sample', t_us=n * 10000, seq=n, p=.5, v=5, i=.1) for n in range(5)]
        self.assertFalse(report(d[100:], 2500000, 3000000)['valid_continuity'])
        self.assertTrue(report(d[100:], 1500000, 2000000)['valid_continuity'])

    def test_a_window_with_no_sample_loses_continuity_to_a_sleep(self):
        """A no-sensor recorder (REQ-024) polls pins only: the sleep still stalls it."""
        d = [dict(type='start', sensor=False, t_us=0),
             dict(type='event', name='heartbeat', level=1, t_us=500000), slept(),
             dict(type='event', name='heartbeat', level=0, t_us=3500000)]
        self.assertFalse(report(d, 1000000, 3000000)['valid_continuity'])
        self.assertTrue(report(d, 100000, 400000)['valid_continuity'])
        self.assertTrue(report(d, 3600000, 4000000)['valid_continuity'])

    def test_errors_counts_the_sleep_by_default_and_only_when_asked_by_kind(self):
        d = samples()
        d.insert(150, slept())
        self.assertEqual(errors(d, *WINDOW), 1)
        self.assertEqual(errors(d, *WINDOW, ('parse_error', 'start')), 0)

    def test_an_acq_error_still_costs_energy_and_not_continuity(self):
        d = samples()
        d.insert(150, dict(type='acq_error', t_us=1500000))
        r = report(d, *WINDOW)
        self.assertFalse(r['valid_energy'])
        self.assertTrue(r['valid_continuity'])


if __name__ == '__main__':
    unittest.main()
