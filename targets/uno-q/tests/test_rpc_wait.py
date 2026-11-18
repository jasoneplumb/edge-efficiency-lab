"""The first reading over the Bridge waits for a sketch that has not registered yet (issue #78).

target/trial.py against McuTarget (test_trial_mcu's fake), and
target/bridge_rpc.py's `unregistered()` against made-up readings and the fake
router of test_bridge_rpc. The two answers waited on are the ones the board
gave on 2026-11-18 while the Bridge sketch was not registered
(`targets/uno-q/trials/bridge-reboot-2026-11-18/`): the router's
`[2, 'method eel_state not available']`, and no router socket, which is the
router not started and was not itself seen in those records. Nothing here is
the router, the Bridge or the STM32; the times are the fake's.
"""
import contextlib
import io
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_trial_mcu import ALL, McuTrialCase, good, reading, trial  # noqa: E402
from test_bridge_rpc import FakeRouter, reply, rpc, short_tmpdir  # noqa: E402

NOT_AVAILABLE = [2, 'method eel_state not available']  # as the board's router answered, trials/bridge-reboot-2026-11-18


def unregistered(t_s=90.0, failure='remote-error'):
    """A reading in bridge_rpc.state's shape for a sketch not registered yet: the router's error, or no socket."""
    r = reading('rpc', t_s, 0, ok=False, failure=failure)
    if failure == 'remote-error':
        r.update(remote_error=NOT_AVAILABLE, detail=str(NOT_AVAILABLE))
    else:
        r.update(remote_error=None, detail='FileNotFoundError: [Errno 2] No such file or directory')
    return r


class WaitTest(McuTrialCase):
    def test_a_sketch_that_registers_late_is_waited_for(self):
        rpc_seq = [unregistered(), unregistered(failure='connect'), unregistered()] + good('rpc')
        status, verdict, log, target = self.trial(ALL, rpc=rpc_seq)
        self.assertEqual(status, 0)
        self.assertTrue(verdict['pass'], self.failed(verdict))
        self.assertEqual(target.events[:6], ['locate', 'debug_read 0x2003a1c0', 'rpc_state', 'rpc_state',
                                             'rpc_state', 'rpc_state'])
        self.assertEqual(target.events[6:9], ['uart enabled', 'arm 20000', 'alarm'])  # the alarm after the wait
        self.assertEqual(target.slept[:3], [1, 1, 1])
        wait = [r for r in log if r['type'] == 'rpc_wait']
        self.assertEqual(len(wait), 1)
        self.assertEqual((wait[0]['tries'], wait[0]['slept_s'], wait[0]['limit_s'], wait[0]['ok']), (4, 3, 30, True))
        self.assertEqual(wait[0]['first_failure'], {'failure': 'remote-error', 'detail': str(NOT_AVAILABLE)})
        types = [r['type'] for r in log]
        self.assertLess(types.index('rpc_wait'), types.index('alarm_armed'))
        self.assertEqual(verdict['mcu']['probes']['rpc']['wait']['tries'], 4)
        self.assertTrue(verdict['mcu']['probes']['rpc']['before']['ok'])  # the clock is judged on the good one
        self.assertEqual(log[0]['options']['rpc_wait_s'], 30)

    def test_a_sketch_that_answers_at_once_costs_no_wait(self):
        _, verdict, log, target = self.trial(ALL)
        self.assertTrue(verdict['pass'])
        self.assertNotIn('rpc_wait', [r['type'] for r in log])
        self.assertEqual(target.events.count('rpc_state'), 2)  # before and after
        self.assertEqual(verdict['mcu']['probes']['rpc']['wait'],
                         {'tries': 1, 'slept_s': 0.0, 'limit_s': 30, 'first_failure': None})

    def test_the_wait_ends_at_its_limit_and_stops_the_trial(self):
        status, verdict, log, target = self.trial(ALL + ['--rpc-wait-s', '2.5'], rpc=[unregistered()] * 6)
        self.assertEqual(status, 1)
        self.assertEqual(target.slept, [1, 1, 0.5])
        self.assertEqual(target.events.count('rpc_state'), 4)
        self.assertNotIn('alarm', target.events)
        self.assertNotIn('suspend', target.events)
        self.assertFalse(verdict['checks']['rpc_probe_before'])
        self.assertEqual(verdict['stopped_before_suspend'],
                         "rpc probe before the suspend: remote-error: %s (after 4 tries over 2.5 s)" % NOT_AVAILABLE)
        wait = next(r for r in log if r['type'] == 'rpc_wait')
        self.assertEqual((wait['tries'], wait['slept_s'], wait['ok'], wait['failure']), (4, 2.5, False, 'remote-error'))

    def test_no_wait_when_asked_for_none(self):
        status, verdict, log, target = self.trial(ALL + ['--rpc-wait-s', '0'], rpc=[unregistered()])
        self.assertEqual(status, 1)
        self.assertEqual((target.slept, target.events.count('rpc_state')), ([], 1))
        self.assertNotIn('rpc_wait', [r['type'] for r in log])
        self.assertEqual(verdict['stopped_before_suspend'],
                         "rpc probe before the suspend: remote-error: %s" % NOT_AVAILABLE)

    def test_other_failures_are_not_waited_for(self):
        other = dict(reading('rpc', 90, 0, ok=False, failure='remote-error'), remote_error=[4, 'generic'])
        cases = [reading('rpc', 90, 0, ok=False, failure=f) for f in ('timeout', 'closed', 'malformed',
                                                                       'layout-mismatch', 'variant-unknown')]
        for r in cases + [other, dict(other, remote_error=[True, 'x']), dict(other, remote_error='x')]:
            with self.subTest(failure=r['failure'], remote_error=r.get('remote_error')):
                self.fresh()
                status, verdict, log, target = self.trial(ALL, rpc=[r])
                self.assertEqual(status, 1)
                self.assertEqual((target.slept, target.events.count('rpc_state')), ([], 1))
                self.assertNotIn('rpc_wait', [x['type'] for x in log])
                self.assertTrue(verdict['stopped_before_suspend'].startswith('rpc probe before the suspend: '))

    def test_a_failure_after_waiting_is_not_waited_on_further(self):
        # Waiting is for a sketch not yet registered; one that then answers wrongly stops the trial at once.
        bad = reading('rpc', 92, 0, ok=False, failure='layout-mismatch')
        status, verdict, log, target = self.trial(ALL, rpc=[unregistered(), bad, unregistered()])
        self.assertEqual(status, 1)
        self.assertEqual((target.slept, target.events.count('rpc_state')), ([1], 2))
        self.assertIn('layout-mismatch', verdict['stopped_before_suspend'])
        self.assertIn('(after 2 tries over 1 s)', verdict['stopped_before_suspend'])

    def test_the_after_reading_is_not_waited_for(self):
        rpc_seq = good('rpc')[:1] + [unregistered()]
        status, verdict, _, target = self.trial(ALL, rpc=rpc_seq)
        self.assertEqual(status, 1)
        self.assertFalse(verdict['checks']['rpc_probe_after'])
        self.assertEqual(target.events.count('rpc_state'), 2)

    def test_the_debug_probe_alone_is_not_affected(self):
        _, verdict, log, target = self.trial(['--probe', 'debug'])
        self.assertTrue(verdict['pass'])
        self.assertNotIn('rpc_state', target.events)
        self.assertEqual(log[0]['options']['rpc_wait_s'], 0)


class ParseTest(unittest.TestCase):
    def parse(self, *argv):
        return trial.parse(['s2idle', '--out', 'x', *argv])

    def test_the_default_is_thirty_seconds_with_rpc_and_none_without(self):
        self.assertEqual(self.parse('--probe', 'rpc').rpc_wait_s, trial.RPC_WAIT_S)
        self.assertEqual(trial.RPC_WAIT_S, 30)
        self.assertEqual(self.parse('--probe', 'debug').rpc_wait_s, 0)
        self.assertEqual(self.parse().rpc_wait_s, 0)
        self.assertEqual(self.parse('--probe', 'rpc', '--rpc-wait-s', '0').rpc_wait_s, 0)
        self.assertEqual(self.parse('--probe', 'rpc', '--rpc-wait-s', '300').rpc_wait_s, 300)

    def test_refused(self):
        for argv in (['--rpc-wait-s', '10'], ['--probe', 'debug', '--rpc-wait-s', '10'],
                     ['--probe', 'rpc', '--rpc-wait-s', '-1'], ['--probe', 'rpc', '--rpc-wait-s', '300.5'],
                     ['--probe', 'rpc', '--rpc-wait-s', 'nan'], ['--probe', 'rpc', '--rpc-wait-s', 'inf'],
                     ['--probe', 'rpc', '--rpc-wait-s', 'soon']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.parse(*argv)


class UnregisteredTest(unittest.TestCase):
    def test_the_two_answers_of_a_sketch_not_registered_yet(self):
        self.assertTrue(rpc.unregistered({'ok': False, 'failure': 'connect', 'remote_error': None}))
        self.assertTrue(rpc.unregistered({'ok': False, 'failure': 'remote-error', 'remote_error': NOT_AVAILABLE}))
        self.assertTrue(rpc.unregistered({'ok': False, 'failure': 'remote-error', 'remote_error': [2]}))

    def test_anything_else_is_not(self):
        for r in ({'ok': True, 'failure': None}, {'ok': False, 'failure': 'timeout'},
                  {'ok': False, 'failure': 'remote-error', 'remote_error': [4, 'generic']},
                  {'ok': False, 'failure': 'remote-error', 'remote_error': [True, 'x']},
                  {'ok': False, 'failure': 'remote-error', 'remote_error': ['2', 'x']},
                  {'ok': False, 'failure': 'remote-error', 'remote_error': []},
                  {'ok': False, 'failure': 'remote-error', 'remote_error': 'method eel_state not available'},
                  {'ok': False, 'failure': 'remote-error'}, {'ok': False, 'failure': 'malformed',
                                                              'remote_error': NOT_AVAILABLE}):
            with self.subTest(r=r):
                self.assertFalse(rpc.unregistered(r))

    def test_the_constant_is_the_routers(self):
        self.assertEqual(rpc.METHOD_NOT_AVAILABLE, 2)


class StateCarriesTheRemoteErrorTest(unittest.TestCase):
    def setUp(self):
        self.dir = short_tmpdir()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'r.sock')

    def test_state_keeps_the_routers_error_and_is_unregistered(self):
        router = FakeRouter(self.path, [[reply(None, NOT_AVAILABLE)]])
        self.addCleanup(router.close)
        r = rpc.state(self.path, clock=lambda: 0)
        self.assertEqual((r['ok'], r['failure'], r['remote_error']), (False, 'remote-error', NOT_AVAILABLE))
        self.assertTrue(rpc.unregistered(r))

    def test_no_socket_is_unregistered_with_no_remote_error(self):
        r = rpc.state(os.path.join(self.dir, 'none.sock'), clock=lambda: 0)
        self.assertEqual((r['failure'], r['remote_error']), ('connect', None))
        self.assertTrue(rpc.unregistered(r))


class ContractTest(unittest.TestCase):
    FIRMWARE = pathlib.Path(__file__).resolve().parents[1] / 'firmware'

    def test_the_bridge_sketch_says_it_is_built_to_wait_for_linux(self):
        first = (self.FIRMWARE / 'uno_q_wake_bridge' / 'uno_q_wake_bridge.ino').read_text().splitlines()[0]
        self.assertIn('Startup mode = Wait for Linux: wait_linux_boot=yes (issue #78)', first)
        independent = (self.FIRMWARE / 'uno_q_wake' / 'uno_q_wake.ino').read_text().splitlines()[0]
        self.assertIn('Startup mode = Immediate', independent)  # REQ-011: it depends on nothing on Linux


if __name__ == '__main__':
    unittest.main()
