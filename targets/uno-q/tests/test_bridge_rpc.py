"""target/bridge_rpc.py against a fake router on a Unix socket (issues #55, #57).

FakeRouter listens on a socket in a temporary directory, reads one request per
connection and answers with the bytes a test gives it: a whole reply, a reply
cut short, bytes that are not MessagePack, or nothing. It is not
arduino-router and not the Bridge. The replies quoted from the board are the
`raw` fields recorded on 2026-11-16 in
`targets/uno-q/trials/bridge-2026-11-16T205136Z/`; what the router does with
anything else is not known here.
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

TARGET = pathlib.Path(__file__).resolve().parents[1] / 'target'
spec = importlib.util.spec_from_file_location('bridge_rpc_under_test', TARGET / 'bridge_rpc.py')
rpc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rpc)

HANG = 'hang'


def short_tmpdir():
    """A Unix socket's path is limited to about 100 bytes; macOS's temporary directory is long."""
    base = '/tmp' if os.path.isdir('/tmp') else None
    return tempfile.mkdtemp(prefix='eel-', dir=base)


class FakeRouter:
    """One scripted answer per connection: bytes to send, a pause in seconds, or HANG until closed."""

    def __init__(self, path, scripts):
        self.path, self.scripts, self.requests = path, list(scripts), []
        self.release = threading.Event()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(4)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        for script in self.scripts:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                data = b''
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                    try:
                        rpc.unpack_one(data)
                        break
                    except rpc.Truncated:
                        continue
                self.requests.append(data)
                try:
                    for step in script:
                        if step == HANG:
                            self.release.wait(10)
                        elif isinstance(step, (int, float)):
                            time.sleep(step)
                        else:
                            conn.sendall(step)
                except OSError:  # the client gave up first, which is what some tests ask of it
                    pass

    def close(self):
        self.release.set()
        self.server.close()
        self.thread.join(5)


def reply(result=None, error=None, msgid=1):
    return rpc.packb([1, msgid, error, result])


def state_reply(*words):
    return reply(list(words))


GOOD_STATE = (rpc.LAYOUT, 2, 50000, 45000, 3, 0)


class CodecTest(unittest.TestCase):
    def test_replies_recorded_on_the_board_decode(self):
        for raw, want in (('940101c0cd75df', [1, 1, None, 30175]),
                          ('940101c0ce00017c7c', [1, 1, None, 97404]),
                          ('940101c001', [1, 1, None, 1])):
            with self.subTest(raw=raw):
                self.assertEqual(rpc.unpack_one(bytes.fromhex(raw)), (want, len(raw) // 2))

    def test_round_trip(self):
        values = [None, True, False, 0, 1, 127, 128, 255, 256, 65535, 65536, 2 ** 32 - 1, 2 ** 32, 2 ** 64 - 1,
                  -1, -32, -33, -128, -129, -32768, -32769, -2 ** 31, -2 ** 31 - 1, -2 ** 63,
                  '', 'eel_state', 'x' * 31, 'x' * 32, 'x' * 255, 'x' * 256, 'é',
                  [], [1, [2, [3]]], list(range(15)), list(range(16)), list(range(300))]
        for v in values:
            with self.subTest(v=v if not isinstance(v, (str, list)) or len(v) < 20 else type(v)):
                b = rpc.packb(v)
                self.assertEqual(rpc.unpack_one(b), (v, len(b)))

    def test_a_request_is_what_the_router_reads(self):
        self.assertEqual(rpc.packb([0, 1, 'eel_arm', [20000]]), bytes.fromhex('940001a765656c5f61726d91cd4e20'))

    def test_what_it_cannot_encode_is_refused(self):
        for bad in (2 ** 64, -2 ** 63 - 1):
            with self.assertRaises(ValueError):
                rpc.packb(bad)
        with self.assertRaises(TypeError):
            rpc.packb(1.5)

    def test_other_types_the_router_may_send_decode(self):
        self.assertEqual(rpc.unpack_one(b'\xca' + struct.pack('>f', 1.5))[0], 1.5)
        self.assertEqual(rpc.unpack_one(b'\xcb' + struct.pack('>d', -2.25))[0], -2.25)
        self.assertEqual(rpc.unpack_one(b'\xc4\x02ab')[0], b'ab')
        self.assertEqual(rpc.unpack_one(b'\x82\xa1a\x01\xa1b\xc0')[0], {'a': 1, 'b': None})
        self.assertEqual(rpc.unpack_one(b'\xde\x00\x01\x01\x02')[0], {1: 2})
        self.assertEqual(rpc.unpack_one(b'\xdd\x00\x00\x00\x01\x05')[0], [5])

    def test_every_cut_of_a_reply_is_truncated_and_never_a_shorter_value(self):
        # The scratch client sliced strings without checking their length, so a cut reply
        # decoded as a shorter string. Every proper prefix here must say it is incomplete.
        whole = rpc.packb([1, 1, [2, 'method no_such_method not available'], [rpc.LAYOUT, 2, 70000, 1, 2, 0]])
        for n in range(len(whole)):
            with self.subTest(n=n), self.assertRaises(rpc.Truncated):
                rpc.unpack_one(whole[:n])
        self.assertEqual(rpc.unpack_one(whole)[1], len(whole))

    def test_bytes_that_are_not_messagepack_are_malformed(self):
        for raw in (b'\xc1', b'\xa2\xff\xfe', b'\x81\x91\x01\x02', b'\x91' * 40 + b'\x01'):
            with self.subTest(raw=raw[:4]), self.assertRaises(rpc.Malformed):
                rpc.unpack_one(raw)

    def test_a_count_larger_than_the_bytes_is_truncated_not_a_huge_allocation(self):
        with self.assertRaises(rpc.Truncated):
            rpc.unpack_one(b'\xdd\xff\xff\xff\xff')


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.dir = short_tmpdir()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'router.sock')

    def router(self, *scripts):
        r = FakeRouter(self.path, scripts)
        self.addCleanup(r.close)
        return r

    def test_a_good_reply(self):
        r = self.router([reply(30175)])
        out = rpc.call('eel_state', sock=self.path)
        self.assertTrue(out['ok'])
        self.assertEqual(out['result'], 30175)
        self.assertIsNone(out['failure'])
        self.assertEqual(rpc.unpack_one(r.requests[0])[0], [0, 1, 'eel_state', []])
        self.assertNotIn('error', out)  # a result is not a refusal (REQ-022)

    def test_a_reply_in_pieces(self):
        whole = reply([1, 2, 3])
        self.router([whole[:3], 0.05, whole[3:7], 0.05, whole[7:]])
        out = rpc.call('eel_state', sock=self.path)
        self.assertTrue(out['ok'])
        self.assertEqual(out['result'], [1, 2, 3])

    def test_an_unknown_method_is_a_remote_error(self):
        # The router's answer for a method nobody provides, as seen on the board.
        self.router([reply(None, [2, 'method no_such_method not available'])])
        out = rpc.call('no_such_method', sock=self.path)
        self.assertFalse(out['ok'])
        self.assertEqual(out['failure'], 'remote-error')
        self.assertEqual(out['remote_error'], [2, 'method no_such_method not available'])

    def test_a_reply_cut_short_is_truncated(self):
        self.router([reply('x' * 40)[:20]])
        out = rpc.call('eel_state', sock=self.path)
        self.assertEqual((out['ok'], out['failure']), (False, 'truncated'))

    def test_no_reply_at_all_is_closed(self):
        self.router([])
        self.assertEqual(rpc.call('eel_state', sock=self.path)['failure'], 'closed')

    def test_a_reply_that_stops_coming_is_a_timeout(self):
        self.router([reply([1, 2, 3])[:4], HANG])
        t0 = time.monotonic()
        out = rpc.call('eel_state', sock=self.path, timeout=0.3)
        self.assertEqual(out['failure'], 'timeout')
        self.assertLess(time.monotonic() - t0, 3)

    def test_a_reply_that_trickles_past_the_deadline_is_a_timeout(self):
        # Each piece arrives inside the socket's own timeout; the call as a whole does not.
        whole = reply('x' * 30)
        self.router([step for b in whole for step in (bytes([b]), 0.05)])
        out = rpc.call('eel_state', sock=self.path, timeout=0.3)
        self.assertEqual(out['failure'], 'timeout')

    def test_the_deadline_is_checked_before_each_read(self):
        # A clock that has passed the deadline before the first read: the call must say
        # `timeout`, not hand the socket a timeout of zero or less.
        self.router([reply(1)])
        ticks = iter(range(0, 1000))
        with mock.patch.object(rpc.time, 'monotonic', lambda: float(next(ticks))):
            out = rpc.call('eel_state', sock=self.path, timeout=0.5)
        self.assertEqual(out['failure'], 'timeout')

    def test_bytes_that_are_not_messagepack_are_malformed(self):
        self.router([b'\x94\x01\x01\xc1\x00'])
        out = rpc.call('eel_state', sock=self.path)
        self.assertEqual(out['failure'], 'malformed')

    def test_a_value_that_is_not_a_reply_is_malformed(self):
        for wrong in (rpc.packb([0, 1, 'eel_state', []]), rpc.packb([1, 1, None]), rpc.packb('hello'),
                      rpc.packb([2, 'eel_wake', [20]])):
            with self.subTest(wrong=wrong):
                self.router([wrong])
                self.assertEqual(rpc.call('eel_state', sock=self.path)['failure'], 'malformed')
                os.unlink(self.path)

    def test_a_reply_to_another_request_is_refused(self):
        self.router([reply(5, msgid=7)])
        self.assertEqual(rpc.call('eel_state', sock=self.path)['failure'], 'mismatched-id')

    def test_a_reply_that_never_completes_is_bounded(self):
        old = rpc.MAX_REPLY
        rpc.MAX_REPLY = 100
        self.addCleanup(setattr, rpc, 'MAX_REPLY', old)
        self.router([b'\xdc\xff\xff' + b'\x01' * 300, HANG])
        out = rpc.call('eel_state', sock=self.path, timeout=2)
        self.assertEqual(out['failure'], 'malformed')

    def test_a_connection_that_breaks_after_it_was_made_is_not_connect(self):
        # The router restarting mid-call: the socket was reached, so the failure is not `connect`.
        class Broken:
            def __init__(self, chunks, send_error=None):
                self.chunks, self.send_error = list(chunks), send_error

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def sendall(self, data):
                if self.send_error:
                    raise self.send_error

            def settimeout(self, t):
                pass

            def recv(self, n):
                if self.chunks:
                    return self.chunks.pop(0)
                raise ConnectionResetError(54, 'Connection reset by peer')

        for chunks, failure in (([], 'closed'), ([reply('x' * 20)[:5]], 'truncated')):
            with self.subTest(failure=failure), mock.patch.object(rpc, '_connect', lambda p, t: Broken(chunks)):
                out = rpc.call('eel_state', sock=self.path)
                self.assertEqual(out['failure'], failure)
                self.assertIn('ConnectionResetError', out['detail'])
        with mock.patch.object(rpc, '_connect', lambda p, t: Broken([], BrokenPipeError(32, 'Broken pipe'))):
            self.assertEqual(rpc.call('eel_state', sock=self.path)['failure'], 'closed')

    def test_no_router_is_connect(self):
        out = rpc.call('eel_state', sock=self.path)
        self.assertEqual(out['failure'], 'connect')
        self.assertFalse(out['ok'])

    def test_state_reads_the_block(self):
        self.router([state_reply(*GOOD_STATE)])
        ticks = iter([10, 20])
        r = rpc.state(self.path, clock=lambda: next(ticks))
        self.assertTrue(r['ok'])
        self.assertEqual(r['source'], 'rpc')
        self.assertEqual(r['boottime_ns'], [10, 20])
        self.assertEqual(r['millis'], [50000, 50000])
        self.assertEqual((r['loops'], r['fired'], r['variant'], r['arm_state']), (45000, 3, 2, 'idle'))

    def test_state_refuses_what_is_not_the_bridge_sketch(self):
        cases = {
            'layout-mismatch': state_reply(0x5EED0002, 2, 1, 1, 1, 0),
            'variant-unknown': state_reply(rpc.LAYOUT, 1, 1, 1, 1, 0),
            'malformed': state_reply(rpc.LAYOUT, 2, 1, 1, 1),
        }
        cases_more = [state_reply(rpc.LAYOUT, 2, 1, 1, 1, 7), state_reply(rpc.LAYOUT, 2, True, 1, 1, 0),
                      reply(30175), state_reply(rpc.LAYOUT, 2, 'x', 1, 1, 0)]
        for failure, raw in list(cases.items()) + [('malformed', raw) for raw in cases_more]:
            with self.subTest(failure=failure, raw=raw):
                self.router([raw])
                r = rpc.state(self.path, clock=lambda: 0)
                self.assertFalse(r['ok'])
                self.assertEqual(r['failure'], failure)
                self.assertNotIn('millis', r)
                os.unlink(self.path)

    def test_state_passes_on_a_failed_call(self):
        r = rpc.state(self.path, clock=lambda: 0)
        self.assertEqual((r['ok'], r['failure']), (False, 'connect'))

    def test_arm_says_what_the_sketch_answered(self):
        for code, armed, meaning in ((1, True, 'armed'), (0, False, 'busy'), (-1, False, 'out-of-range')):
            with self.subTest(code=code):
                r = self.router([reply(code)])
                out = rpc.arm(20000, self.path)
                self.assertEqual((out['armed'], out['meaning'], out['code']), (armed, meaning, code))
                self.assertEqual(rpc.unpack_one(r.requests[0])[0], [0, 1, 'eel_arm', [20000]])
                os.unlink(self.path)

    def test_arm_with_a_burst_calls_eel_arm_burst(self):
        # Issue #98: the count goes to the sketch as the second parameter; -2 is its refusal of the count.
        for code, armed, meaning in ((1, True, 'armed'), (0, False, 'busy'), (-1, False, 'out-of-range'),
                                     (-2, False, 'burst-out-of-range')):
            with self.subTest(code=code):
                r = self.router([reply(code)])
                out = rpc.arm(20000, self.path, burst=1)
                self.assertEqual((out['armed'], out['meaning'], out['code']), (armed, meaning, code))
                self.assertEqual((out['method'], out['burst']), ('eel_arm_burst', 1))
                self.assertEqual(rpc.unpack_one(r.requests[0])[0], [0, 1, 'eel_arm_burst', [20000, 1]])
                os.unlink(self.path)

    def test_arm_without_a_burst_is_eel_arm_and_says_the_sketch_s_count(self):
        self.router([reply(1)])
        out = rpc.arm(20000, self.path)
        self.assertEqual((out['method'], out['burst'], out['armed']), ('eel_arm', rpc.BURST, True))
        os.unlink(self.path)
        self.router([reply(-2)])  # eel_arm has no burst to refuse: -2 from it is not an answer it gives
        self.assertEqual(rpc.arm(20000, self.path)['failure'], 'malformed')

    def test_a_sketch_without_eel_arm_burst_fails_the_arm(self):
        # A sketch uploaded before #98 has no eel_arm_burst; the router answers that the method is not available.
        self.router([reply(None, [2, 'method eel_arm_burst not available'])])
        out = rpc.arm(20000, self.path, burst=1)
        self.assertEqual((out['armed'], out['failure'], out['code']), (False, 'remote-error', None))
        self.assertIn('not available', out['detail'])

    def test_arm_refuses_an_answer_it_does_not_know(self):
        for result in (5, True, None, 'armed'):
            with self.subTest(result=result):
                self.router([reply(result)])
                out = rpc.arm(20000, self.path)
                self.assertEqual((out['armed'], out['failure']), (False, 'malformed'))
                os.unlink(self.path)
        out = rpc.arm(20000, self.path)
        self.assertEqual((out['armed'], out['failure']), (False, 'connect'))

    def test_the_command_line(self):
        self.router([reply(1)], [reply(None, [2, 'no'])])
        for argv, status in ((['eel_arm', '3000'], 0), (['eel_nothing'], 1)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(rpc.main(argv + ['--sock', self.path]), status)
            lines = buf.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])['ok'], status == 0)


if __name__ == '__main__':
    unittest.main()
