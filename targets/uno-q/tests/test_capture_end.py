"""How the capture ended, and when that costs a window its energy (issue #22, REQ-018).

Synthetic records only, plus the `capture_end` records host/capture.py itself
writes against tests/fake_serial/serial.py. No board, no Pico 2, no pyserial,
no measurement. A trace here is a list of records in file order; `whole=True`
tells the analyzer the list is a whole trace, as its command line always does.
"""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'host'))
sys.path.insert(0, str(HERE))
import analyze
from analyze import report
from test_capture import Capture

OPERATOR = ('quit', 'stdin_closed', 'interrupted')
FAILED = ('recorder_lost', 'internal_error')
START, END = 1000000, 2000000


def samples(count, first=0):
    """`count` consecutive samples of a constant 0.5 W load, 10 ms apart."""
    return [dict(type='sample', t_us=n * 10000, seq=n, p=.5, v=5, i=.1, saturated=False)
            for n in range(first, first + count)]


def capture_end(reason, detail=None):
    """The record as host/capture.py writes it: no t_us."""
    return dict(type='capture_end', reason=reason, detail=detail, host_monotonic_ns=1)


def trace(last_sample_us, *tail):
    """Samples from 0 to last_sample_us, then `tail`."""
    return samples(last_sample_us // 10000 + 1) + list(tail)


class ReportedEnding(unittest.TestCase):
    """The verdict states how the capture ended."""

    def test_each_reason_is_reported_as_written(self):
        for reason in OPERATOR + FAILED:
            r = report(trace(3000000, capture_end(reason)), START, END, whole=True)
            self.assertEqual(r['capture_end'], reason)

    def test_trace_without_the_record_is_reported_as_truncated(self):
        r = report(trace(3000000), START, END, whole=True)
        self.assertIn('capture_end', r)
        self.assertIsNone(r['capture_end'])

    def test_only_the_last_record_says_how_the_trace_ended(self):
        # Records after a capture_end: the file does not end with one, so it was cut short.
        d = trace(1500000, capture_end('quit')) + samples(150, first=151)
        r = report(d, START, END, whole=True)
        self.assertIsNone(r['capture_end'])

    def test_reason_on_a_record_of_another_type_is_not_an_ending(self):
        d = trace(END, dict(type='command_error', reason='quit', t_us=END))
        r = report(d, START, END, whole=True)
        self.assertIsNone(r['capture_end'])
        self.assertTrue(r['capture_lost_in_window'])

    def test_empty_reason_is_not_an_operator_ending(self):
        for record in (dict(type='capture_end'), capture_end(None), capture_end('new_reason'), capture_end(['quit'])):
            r = report(trace(END, record), START, END, whole=True)
            self.assertTrue(r['capture_lost_in_window'], record)
            self.assertFalse(r['valid_energy'], record)


class OperatorEnding(unittest.TestCase):
    """An ending the operator chose costs no window anything, wherever the window lies."""

    def test_window_is_valid_even_when_it_reaches_the_end_of_the_trace(self):
        for reason in OPERATOR:
            for last in (END, END + 10000, 3000000):
                r = report(trace(last, capture_end(reason)), START, END, whole=True)
                self.assertFalse(r['capture_lost_in_window'], (reason, last))
                self.assertTrue(r['valid_energy'], (reason, last))
                self.assertEqual(r['error_records'], 0, (reason, last))


class FailedOrTruncated(unittest.TestCase):
    """REQ-018: the loss lies after the trace's last timed record, and counts against a window that reaches it."""

    def endings(self):
        """Each failed ending, and the truncated trace, which has no record at all."""
        return [(reason, [capture_end(reason, 'SerialException: gone')]) for reason in FAILED] + [(None, [])]

    def test_window_wholly_before_the_loss_is_valid(self):
        for reason, tail in self.endings():
            for last in (END + 10000, 3000000):  # one sample after the window's end is enough
                r = report(trace(last, *tail), START, END, whole=True)
                self.assertEqual(r['capture_end'], reason)
                self.assertFalse(r['capture_lost_in_window'], (reason, last))
                self.assertTrue(r['valid_energy'], (reason, last))

    def test_window_that_reaches_the_last_timed_record_is_invalid(self):
        for reason, tail in self.endings():
            r = report(trace(END, *tail), START, END, whole=True)
            self.assertTrue(r['capture_lost_in_window'], reason)
            self.assertFalse(r['valid_energy'], reason)
            # Nothing else is wrong with the window: this rule alone decides.
            self.assertEqual((r['gap_intervals'], r['error_records']), (0, 0), reason)
            self.assertAlmostEqual(r['coverage_fraction'], 1.0)

    def test_window_that_runs_past_the_loss_is_invalid_while_coverage_alone_would_pass(self):
        # The trace stops 10 ms short of the window's end: 99% covered, no gap, no error record.
        for reason, tail in self.endings():
            r = report(trace(END - 10000, *tail), START, END, whole=True)
            self.assertGreaterEqual(r['coverage_fraction'], .98)
            self.assertEqual((r['gap_intervals'], r['error_records']), (0, 0), reason)
            self.assertTrue(r['capture_lost_in_window'], reason)
            self.assertFalse(r['valid_energy'], reason)

    def test_the_last_timed_record_need_not_be_a_sample(self):
        # The end mark is itself the last record that arrived before the loss.
        for reason, tail in self.endings():
            d = trace(END - 5000, dict(type='mark', name='end', t_us=END), *tail)
            self.assertTrue(report(d, START, END, whole=True)['capture_lost_in_window'], reason)
            d = trace(END - 5000, dict(type='mark', name='end', t_us=END), dict(type='event', name='heartbeat', level=1, t_us=END + 1), *tail)
            self.assertFalse(report(d, START, END, whole=True)['capture_lost_in_window'], reason)

    def test_records_without_t_us_after_the_last_timed_one_do_not_move_the_loss(self):
        d = trace(END + 10000, dict(type='parse_error', raw='x', host_monotonic_ns=1), capture_end('recorder_lost'))
        r = report(d, START, END, whole=True)
        self.assertFalse(r['capture_lost_in_window'])
        self.assertTrue(r['valid_energy'])

    def test_loss_is_placed_in_file_order_like_a_parse_error(self):
        # The recorder's clock restarted: the last record in the file is early on the new clock.
        d = trace(3000000) + samples(5) + [capture_end('recorder_lost')]
        r = report(d, START, END, whole=True)
        self.assertTrue(r['capture_lost_in_window'])
        self.assertFalse(r['valid_energy'])

    def test_loss_does_not_hide_another_reason(self):
        d = trace(3000000, capture_end('recorder_lost'))
        del d[150]
        r = report(d, START, END, whole=True)
        self.assertFalse(r['capture_lost_in_window'])
        self.assertEqual(r['gap_intervals'], 1)
        self.assertFalse(r['valid_energy'])


class RecordsThatAreNotAWholeTrace(unittest.TestCase):
    """report() on a bare list, as the archive's own tests call it, makes no claim about the ending."""

    def test_no_claim_and_no_rule(self):
        r = report(trace(END), START, END)
        self.assertNotIn('capture_end', r)
        self.assertNotIn('capture_lost_in_window', r)
        self.assertTrue(r['valid_energy'])
        r = report(trace(END, capture_end('recorder_lost')), START, END)
        self.assertNotIn('capture_end', r)
        self.assertTrue(r['valid_energy'])


class CommandLine(unittest.TestCase):
    """analyze.py on a trace file always applies the rule."""

    MARKS = [dict(type='mark', name='a', t_us=START), dict(type='mark', name='b', t_us=END)]

    def verdict(self, last_sample_us, *tail):
        records = sorted(trace(last_sample_us) + self.MARKS, key=lambda r: r['t_us']) + list(tail)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'trace.ndjson'
            path.write_text(''.join(json.dumps(r) + '\n' for r in records))
            out = io.StringIO()
            with mock.patch.object(sys, 'argv', ['analyze.py', str(path), '--start', 'a', '--end', 'b']), \
                    contextlib.redirect_stdout(out):
                analyze.main()
        return json.loads(out.getvalue())

    def test_operator_ending(self):
        v = self.verdict(END, capture_end('quit'))
        self.assertEqual((v['capture_end'], v['capture_lost_in_window'], v['valid_energy']), ('quit', False, True))

    def test_truncated_trace(self):
        v = self.verdict(END)
        self.assertEqual((v['capture_end'], v['capture_lost_in_window'], v['valid_energy']), (None, True, False))
        v = self.verdict(3000000)
        self.assertEqual((v['capture_end'], v['capture_lost_in_window'], v['valid_energy']), (None, False, True))

    def test_recorder_lost(self):
        v = self.verdict(END, capture_end('recorder_lost', 'SerialException: gone'))
        self.assertEqual((v['capture_end'], v['capture_lost_in_window'], v['valid_energy']), ('recorder_lost', True, False))
        v = self.verdict(3000000, capture_end('recorder_lost', 'SerialException: gone'))
        self.assertEqual((v['capture_end'], v['capture_lost_in_window'], v['valid_energy']), ('recorder_lost', False, True))


class TheRecordCaptureWrites(unittest.TestCase):
    """The analyzer reads the record host/capture.py really writes, not only this file's copy of it."""

    def written(self, mode, text=None):
        capture = Capture(mode)
        if text:
            capture.send('MARK a\n')
            capture.shown('mark')
            capture.send(text)
        code, records, _, err = capture.finish()
        self.assertIsNotNone(code, err)
        self.assertEqual(records[-1]['type'], 'capture_end', err)
        return records[-1]

    def test_lost_recorder(self):
        end = self.written('drop')
        r = report(trace(END, end), START, END, whole=True)
        self.assertEqual((r['capture_end'], r['capture_lost_in_window'], r['valid_energy']), ('recorder_lost', True, False))
        r = report(trace(3000000, end), START, END, whole=True)
        self.assertEqual((r['capture_end'], r['capture_lost_in_window'], r['valid_energy']), ('recorder_lost', False, True))

    def test_reader_that_died(self):
        r = report(trace(END, self.written('crash')), START, END, whole=True)
        self.assertEqual((r['capture_end'], r['capture_lost_in_window'], r['valid_energy']), ('internal_error', True, False))

    def test_quit(self):
        r = report(trace(END, self.written('ok', 'quit\n')), START, END, whole=True)
        self.assertEqual((r['capture_end'], r['capture_lost_in_window'], r['valid_energy']), ('quit', False, True))


class CutLastLine(unittest.TestCase):
    """The parse_error host/capture.py writes for a line cut by the operator's ending (issues #23 and #39, REQ-020).

    It has no t_us, so REQ-008 would place it after the trace's last timed record, ends included. It is marked
    `cut`, and REQ-018 does not count it: it is the start of what the ending left unread, which costs nothing.
    """
    CUT = dict(type='parse_error', raw='{"type": "sam', cut=True, host_monotonic_ns=1)
    CORRUPT = dict(type='parse_error', raw='{"type": "sam', host_monotonic_ns=1)  # a whole line: it had its newline

    def verdict(self, last_sample_us, *tail):
        r = report(trace(last_sample_us, *tail), START, END, whole=True)
        return r['error_records'], r['capture_cut_line'], r['capture_lost_in_window'], r['valid_energy']

    def test_it_costs_nothing_to_a_window_that_ends_before_the_drained_samples(self):
        # A streaming recorder: the drain wrote a second of samples after the window's end, then the cut line.
        self.assertEqual(self.verdict(3000000, self.CUT, capture_end('quit')), (0, True, False, True))

    def test_it_costs_nothing_to_a_window_that_ends_on_the_last_timed_record(self):
        # Issue #39: nothing whole arrived after the window's end, then part of a line. This window was refused.
        for reason in OPERATOR:
            self.assertEqual(self.verdict(END, self.CUT, capture_end(reason)), (0, True, False, True), reason)

    def test_it_costs_nothing_when_the_last_timed_record_is_the_end_mark(self):
        d = trace(END - 5000, dict(type='mark', name='end', t_us=END), self.CUT, capture_end('quit'))
        r = report(d, START, END, whole=True)
        self.assertEqual((r['error_records'], r['capture_cut_line'], r['valid_energy']), (0, True, True))

    def test_it_costs_nothing_to_a_window_that_runs_past_the_last_timed_record(self):
        # 99% covered. With no cut line an operator's ending leaves this window valid, and the cut line changes nothing.
        self.assertEqual(self.verdict(END - 10000, capture_end('quit')), (0, False, False, True))
        self.assertEqual(self.verdict(END - 10000, self.CUT, capture_end('quit')), (0, True, False, True))

    def test_a_whole_corrupt_line_in_the_same_place_still_costs(self):
        # Not marked: it arrived with its newline, so the ending did not cut it. REQ-008 as before.
        self.assertEqual(self.verdict(END, self.CORRUPT, capture_end('quit')), (1, False, False, False))
        self.assertEqual(self.verdict(3000000, self.CORRUPT, capture_end('quit')), (0, False, False, True))

    def test_only_true_marks_a_cut_line(self):
        for cut in (False, None, 1, 'true', [True]):
            self.assertEqual(self.verdict(END, dict(self.CORRUPT, cut=cut), capture_end('quit')), (1, False, False, False), cut)

    def test_the_mark_excuses_a_parse_error_and_nothing_else(self):
        for kind in ('acq_error', 'start'):
            self.assertEqual(self.verdict(END, dict(self.CUT, type=kind), capture_end('quit')), (1, False, False, False), kind)
            self.assertEqual(self.verdict(3000000, dict(self.CUT, type=kind, t_us=1500000), capture_end('quit')),
                             (1, False, False, False), kind)

    def test_it_is_excused_only_directly_before_the_capture_end(self):
        # capture.py writes it there and nowhere else. Anywhere else it is a parse_error like any other.
        self.assertEqual(self.verdict(END, self.CUT, self.CORRUPT, capture_end('quit')), (2, False, False, False))
        self.assertEqual(self.verdict(END, self.CUT, self.CUT, capture_end('quit')), (1, True, False, False))
        d = trace(1500000, self.CUT) + samples(150, first=151) + [capture_end('quit')]
        r = report(d, START, END, whole=True)
        self.assertEqual((r['error_records'], r['capture_cut_line'], r['valid_energy']), (1, False, False))

    def test_a_corrupt_line_before_it_still_costs(self):
        self.assertEqual(self.verdict(END, self.CORRUPT, self.CUT, capture_end('quit')), (1, True, False, False))

    def test_it_is_not_excused_when_the_operator_did_not_end_the_capture(self):
        # A lost recorder's cut line is marked too (#36). It counts: the loss it lies in already costs this window.
        for tail in ([capture_end('recorder_lost')], [capture_end('internal_error')], [capture_end('new_reason')],
                     [capture_end(None)], []):
            self.assertEqual(self.verdict(END, self.CUT, *tail), (1, False, True, False), tail)

    def test_no_claim_is_made_about_records_that_are_not_a_whole_trace(self):
        r = report(trace(END, self.CUT, capture_end('quit')), START, END)
        self.assertNotIn('capture_cut_line', r)
        self.assertEqual((r['error_records'], r['valid_energy']), (1, False))

    def test_a_trace_of_nothing_but_the_two_host_records(self):
        self.assertEqual(analyze.cut_line([self.CUT, capture_end('quit')]), 0)
        self.assertIsNone(analyze.cut_line([capture_end('quit')]))
        self.assertIsNone(analyze.cut_line([]))

    def test_the_record_capture_writes_is_the_one_excused(self):
        # host/capture.py against the fake port: `MARK a` is answered with the mark and the first part of a sample.
        capture = Capture('partial')
        capture.send('MARK a\nquit\n')
        code, records, _, err = capture.finish()
        self.assertEqual(code, 0, err)
        self.assertEqual([r['type'] for r in records], ['start', 'mark', 'parse_error', 'capture_end'], err)
        cut = records[-2]
        self.assertIs(cut.get('cut'), True)
        self.assertNotIn('t_us', cut)
        self.assertEqual(self.verdict(END, cut, records[-1]), (0, True, False, True))
        del cut['cut']  # as #23 wrote it
        self.assertEqual(self.verdict(END, cut, records[-1]), (1, False, False, False))


if __name__ == '__main__':
    unittest.main()
