"""host/bench.py against fakes (issue #115).

No test runs adb, ssh or sudo. The board is a fake transport: the shell text bench.py would send through adb or
unoq-ssh.sh is run here under /bin/sh, with a PATH whose first directory holds stand-ins for `sudo`, `pgrep`,
`sha256sum` and `python3`, and with paths under a temporary directory in place of /sys and the tools directory.
The venv step runs against a fake host that records each command and answers `pip freeze` as told. Deploy reads a
real git repository made in a temporary directory. The password used is made up.
"""
import contextlib
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'host'))

import bench  # noqa: E402

PW = 's3cret-pw'
EEL_OK = {'method': 'eel_state', 'ok': True, 'failure': None, 'detail': None,
          'result': [0x5EED0003, 2, 6388, 2883, 0, 0]}

SUDO = r'''
import os, sys
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as fh:
    fh.write('sudo %r\n' % (args,))
i = args.index('--')
if args[:i] != ['-k', '-S', '-p', '']:
    sys.exit('fake sudo: options %r' % (args[:i],))
if not os.environ.get('FAKE_SUDO_CACHED'):  # a cached credential that ignores -k: the password reaches the command
    if sys.stdin.buffer.readline() != (os.environ['FAKE_SUDO_PW'] + '\n').encode():
        sys.stderr.write('Sorry, try again.\n')
        sys.exit(1)
os.execvp(args[i + 1], args[i + 1:])
'''
PGREP = r'''
import os, sys
with open(os.environ['FAKE_LOG'], 'a') as fh:
    fh.write('pgrep %r\n' % (sys.argv[1:],))
text = os.environ.get('FAKE_PGREP', '')
sys.stdout.write(text)
sys.exit(0 if text else 1)
'''
SHA256SUM = r'''
import hashlib, os, sys
if os.environ.get('FAKE_SHA_FAIL'):
    sys.exit('sha256sum: ' + os.environ['FAKE_SHA_FAIL'])
for name in sys.argv[1:]:
    if name == '--':
        continue
    with open(name, 'rb') as fh:
        print('%s  %s' % (hashlib.sha256(fh.read()).hexdigest(), name))
'''
BRIDGE_RPC = 'import os, sys\nsys.stdout.write(os.environ["FAKE_EEL"] + "\\n")\n'


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as fh:
        fh.write(text)
    os.chmod(path, mode)


STUBS = None  # one directory of stand-ins for the module: macOS checks each new executable on its first run


def setUpModule():
    global STUBS
    STUBS = tempfile.TemporaryDirectory()
    for name, src in (('sudo', SUDO), ('pgrep', PGREP), ('sha256sum', SHA256SUM)):
        write(os.path.join(STUBS.name, name), '#!%s\n%s' % (sys.executable, src), 0o755)
    os.symlink(sys.executable, os.path.join(STUBS.name, 'python3'))


def tearDownModule():
    STUBS.cleanup()


class FakeBoardHost(bench.Host):
    """adb and unoq-ssh.sh stand-in: runs the board's shell text here. git still runs for real."""

    def __init__(self, root, reachable=True):
        self.root, self.reachable, self.calls, self.env = root, reachable, [], {}
        self.bin = STUBS.name
        self.log = os.path.join(root, 'stub.log')

    def run(self, argv, stdin=None, timeout=bench.TIMEOUT_S, env=None):
        if argv[0] == 'git':
            return bench.Host.run(self, argv, stdin, timeout, env)
        self.calls.append({'argv': argv, 'stdin': stdin, 'env': env})
        if not self.reachable:
            return bench.Result(None, timed_out=True)
        p = subprocess.run(['/bin/sh', '-c', argv[-1]], input=stdin if stdin is not None else b'',
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(self.env, PATH=self.bin + ':/usr/bin:/bin', FAKE_LOG=self.log))
        return bench.Result(p.returncode, p.stdout, p.stderr.decode('utf-8', 'replace'))

    def stub_log(self):
        if not os.path.exists(self.log):
            return ''
        with open(self.log) as fh:
            return fh.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(bench.PASSWORD_ENV, None)

    def main(self, argv, host):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = bench.main(argv, host)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, out.getvalue())
        return code, json.loads(lines[0])


class TestFlight(Case):
    def setUp(self):
        super().setUp()
        self.host = FakeBoardHost(self.root)
        self.sys = os.path.join(self.root, 'sys')
        self.tools = os.path.join(self.root, 'tools')
        write(os.path.join(self.sys, 'power', 'mem_sleep'), 's2idle [deep]\n')
        write(os.path.join(self.sys, 'class', 'tty', 'ttyHS1', 'power', 'wakeup'), 'disabled\n')
        write(os.path.join(self.tools, 'bridge_rpc.py'), BRIDGE_RPC)
        self.host.env['FAKE_EEL'] = json.dumps(EEL_OK)

    def flight(self, phase='preflight', via='adb'):
        return bench.flight(bench.Board(self.host, via, 'S1'), phase, self.tools, self.sys)

    def test_defaults_pass(self):
        r = self.flight()
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['step'], r['failed']), ('preflight', []))
        self.assertEqual(self.host.calls[0]['argv'][:4], ['adb', '-s', 'S1', 'shell'])
        self.assertIn("pgrep ['-af', '[t]rial[.]py']", self.host.stub_log())
        self.assertEqual(self.flight('postflight')['step'], 'postflight')

    def test_each_departure_fails_alone(self):
        cases = [
            ('mem_sleep', lambda: write(os.path.join(self.sys, 'power', 'mem_sleep'), '[s2idle] deep\n')),
            ('uart_wakeup', lambda: write(os.path.join(self.sys, 'class', 'tty', 'ttyHS1', 'power', 'wakeup'),
                                          'enabled\n')),
            ('no_trial_running', lambda: self.host.env.update(
                FAKE_PGREP='812 python3 /home/arduino/eel-trials/repo/trial.py s2idle\n')),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL=json.dumps(
                dict(EEL_OK, result=[0x5EED0003, 2, 1, 1, 0, 1])))),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL=json.dumps(
                dict(EEL_OK, result=[0x5EED0003, 1, 1, 1, 0, 0])))),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL=json.dumps(
                dict(EEL_OK, result=[0x5EED0002, 2, 1, 1, 0, 0])))),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL=json.dumps(
                dict(EEL_OK, ok=False, failure='connect', result=None)))),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL='Traceback (most recent call last):')),
            ('eel_state', lambda: self.host.env.update(FAKE_EEL=json.dumps(dict(EEL_OK, result=[1, 2])))),
        ]
        for want, change in cases:
            with self.subTest(want=want):
                self.setUp()
                change()
                r = self.flight()
                self.assertFalse(r['ok'])
                self.assertEqual(r['failed'], [want], r)

    def test_missing_attribute_fails_its_check(self):
        os.remove(os.path.join(self.sys, 'class', 'tty', 'ttyHS1', 'power', 'wakeup'))
        self.assertEqual(self.flight()['failed'], ['uart_wakeup'])

    def test_constants_are_bridge_rpcs(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'target'))
        try:
            import bridge_rpc
        finally:
            sys.path.pop(0)
        self.assertEqual((bench.LAYOUT, bench.VARIANT_BRIDGE), (bridge_rpc.LAYOUT, bridge_rpc.VARIANT_BRIDGE))
        self.assertEqual(bridge_rpc.ARM_STATES[bench.ARM_IDLE], 'idle')

    def test_pattern_finds_trials_and_not_the_probe_shell(self):
        pattern = re.compile(r'[t]rial[.]py')
        self.assertTrue(pattern.search('python3 /home/arduino/eel-trials/repo/trial.py s2idle --out x'))
        self.assertIsNone(pattern.search(bench.probe_script(bench.TOOLS_DIR)))
        self.assertIsNone(pattern.search('python3 /home/arduino/eel-trials/repo/trialXpy'))

    def test_unreachable_is_a_refusal(self):
        self.host.reachable = False
        with self.assertRaises(bench.Refusal) as c:
            self.flight()
        self.assertEqual(c.exception.payload['error'], 'board-unreachable')

    def test_output_without_end_marker_is_a_refusal(self):
        class Ssh255(FakeBoardHost):
            def run(self, argv, stdin=None, timeout=None, env=None):
                return bench.Result(255, b'', 'ssh: connect to host: Operation timed out\n')
        with self.assertRaises(bench.Refusal) as c:
            bench.flight(bench.Board(Ssh255(os.path.join(self.root, 'x')), 'ssh'), 'preflight')
        self.assertEqual(c.exception.payload['error'], 'board-unreachable')
        self.assertIn('timed out', c.exception.payload['detail'])

    def test_ssh_transport_names_the_board_by_environment(self):
        self.flight(via='ssh')
        call = self.host.calls[0]
        self.assertEqual(call['argv'][0], bench.SSH)
        self.assertEqual(len(call['argv']), 2)
        self.assertEqual(call['env'], {'UNOQ_SERIAL': 'S1'})
        self.assertEqual(bench.Board(self.host, 'ssh').argv('x'), [bench.SSH, 'x'])
        self.assertEqual(bench.Board(self.host, 'adb').argv('x'), ['adb', 'shell', 'x'])


class TestDeploy(Case):
    @classmethod
    def setUpClass(cls):
        cls.repo_tmp = tempfile.TemporaryDirectory()
        cls.repo = os.path.join(os.path.realpath(cls.repo_tmp.name), 'repo')
        target = os.path.join(cls.repo, bench.TARGET_DIR)
        write(os.path.join(target, 'trial.py'), 'print("trial")\n')
        write(os.path.join(target, 'bridge_rpc.py'), 'print("rpc")\n')
        write(os.path.join(target, 'notes.txt'), 'not a tool\n')
        git = ['git', '-C', cls.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
               '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
        subprocess.run(git[:3] + ['init', '-q'], check=True)
        subprocess.run(git + ['add', '.'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'tools'], check=True)
        write(os.path.join(target, 'trial.py'), 'print("uncommitted")\n')  # the working tree is never deployed
        cls.blob = {'trial.py': b'print("trial")\n', 'bridge_rpc.py': b'print("rpc")\n'}

    @classmethod
    def tearDownClass(cls):
        cls.repo_tmp.cleanup()

    def setUp(self):
        super().setUp()
        self.host = FakeBoardHost(self.root)
        self.tools = os.path.join(self.root, 'board', 'eel-trials', 'repo')

    def deploy(self, ref='HEAD', check=False):
        return bench.deploy(bench.Board(self.host, 'adb'), self.repo, ref, self.tools, check)

    def board_file(self, name):
        with open(os.path.join(self.tools, name), 'rb') as fh:
            return fh.read()

    def test_copies_the_ref_and_checks_each_hash(self):
        r = self.deploy()
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['copied'], ['bridge_rpc.py', 'trial.py'])
        for row in r['files']:
            self.assertEqual(row['sha256'], hashlib.sha256(self.blob[row['file']]).hexdigest())
            self.assertEqual(row['board_sha256'], row['sha256'])
            self.assertEqual(self.board_file(row['file']), self.blob[row['file']])
        self.assertEqual(sorted(os.listdir(self.tools)), ['bridge_rpc.py', 'trial.py'])
        self.assertEqual(len(r['commit']), 40)

    def test_check_copies_nothing_and_finds_a_changed_copy(self):
        self.deploy()
        write(os.path.join(self.tools, 'trial.py'), 'print("edited on the board")\n')
        write(os.path.join(self.tools, 'stale.py'), 'old\n')
        r = self.deploy(check=True)
        self.assertFalse(r['ok'])
        self.assertEqual((r['copied'], r['mismatched'], r['extra_on_board']), ([], ['trial.py'], ['stale.py']))
        self.assertEqual(self.board_file('trial.py'), b'print("edited on the board")\n')
        self.assertTrue(self.deploy()['ok'])

    def test_a_listing_that_fails_is_a_refusal(self):
        self.deploy()
        self.host.env['FAKE_SHA_FAIL'] = 'Permission denied'
        for check in (True, False):
            with self.subTest(check=check), self.assertRaises(bench.Refusal) as c:
                self.deploy(check=check)
            self.assertEqual(c.exception.payload['error'], 'hash-failed')
            self.assertIn('Permission denied', c.exception.payload['detail'])

    def test_check_with_nothing_on_the_board_fails(self):
        for made in (False, True):  # no directory, then a directory with no tools in it
            with self.subTest(made=made):
                if made:
                    os.makedirs(self.tools)
                r = self.deploy(check=True)
                self.assertFalse(r['ok'])
                self.assertEqual(r['mismatched'], ['bridge_rpc.py', 'trial.py'])

    def test_unknown_ref_is_a_refusal_before_the_board(self):
        with self.assertRaises(bench.Refusal) as c:
            self.deploy(ref='no-such-ref')
        self.assertEqual(c.exception.payload['error'], 'git-failed')
        self.assertEqual(self.host.calls, [])

    def test_copy_that_fails_is_a_refusal(self):
        write(os.path.join(self.root, 'board', 'eel-trials', 'repo'), 'a file where the directory goes\n')
        with self.assertRaises(bench.Refusal) as c:
            self.deploy()
        self.assertEqual(c.exception.payload['error'], 'copy-failed')


class TestSudo(Case):
    def setUp(self):
        super().setUp()
        self.host = FakeBoardHost(self.root)
        self.host.env['FAKE_SUDO_PW'] = PW
        os.environ[bench.PASSWORD_ENV] = PW

    def assertNoPassword(self, verdict):
        self.assertNotIn(PW, json.dumps(verdict))
        for call in self.host.calls:
            self.assertNotIn(PW, ' '.join(call['argv']))
            self.assertNotIn(PW, json.dumps(call['env']))

    def test_one_quoting_through_the_board_shell(self):
        words = ['printf', '%s|', 'a b', "it's", '$HOME', ';', 'x', '"q"', '`id`']
        code, r = self.main(['sudo', '--via', 'adb', '--serial', 'S1', '--'] + words, self.host)
        self.assertEqual(code, 0, r)
        self.assertEqual(r['stdout'], 'a b|it\'s|$HOME|;|x|"q"|`id`|')
        self.assertEqual(r['command'], words)
        self.assertEqual(self.host.calls[0]['stdin'], (PW + '\n').encode())
        self.assertTrue(self.host.calls[0]['argv'][-1].startswith("sudo -k -S -p '' -- printf "))
        self.assertNoPassword(r)

    def test_wrong_password_fails(self):
        self.host.env['FAKE_SUDO_PW'] = 'another'
        code, r = self.main(['sudo', '--via', 'adb', '--', 'true'], self.host)
        self.assertEqual((code, r['ok'], r['status']), (1, False, 1))
        self.assertIn('Sorry', r['stderr'])
        self.assertNoPassword(r)

    def test_password_echoed_by_the_command_is_redacted(self):
        self.host.env['FAKE_SUDO_CACHED'] = '1'
        code, r = self.main(['sudo', '--via', 'adb', '--', 'cat'], self.host)
        self.assertEqual(code, 1)
        self.assertTrue(r['password_redacted'])
        self.assertEqual(r['stdout'], bench.REDACTED + '\n')
        self.assertNoPassword(r)

    def test_password_on_stderr_is_redacted(self):
        self.host.env['FAKE_SUDO_CACHED'] = '1'
        code, r = self.main(['sudo', '--via', 'adb', '--', 'sh', '-c', 'cat >&2'], self.host)
        self.assertEqual((code, r['password_redacted'], r['stdout']), (1, True, ''))
        self.assertEqual(r['stderr'], bench.REDACTED + '\n')
        self.assertNoPassword(r)

    def test_unreachable_board_is_a_refusal(self):
        self.host.reachable = False
        code, r = self.main(['sudo', '--via', 'adb', '--', 'true'], self.host)
        self.assertEqual((code, r['error']), (2, 'board-unreachable'))
        self.assertNoPassword(r)

    def test_refusals_reach_no_board(self):
        for env, argv, error in (
                ({}, ['sudo', '--', 'true'], 'no-password'),
                ({bench.PASSWORD_ENV: PW}, ['sudo'], 'no-command'),
                ({bench.PASSWORD_ENV: PW}, ['sudo', '--', 'echo', PW], 'password-in-command'),
                ({bench.PASSWORD_ENV: 'wifi secret'}, ['sudo', '--', 'echo', 'wifi', 'secret'], 'password-in-command'),
                ({bench.PASSWORD_ENV: 'a\nb'}, ['sudo', '--', 'true'], 'password-has-newline'),
                ({'OTHER': PW}, ['sudo', '--password-env', 'NOPE', '--', 'true'], 'no-password')):
            with self.subTest(error=error):
                os.environ.pop(bench.PASSWORD_ENV, None)
                os.environ.update(env)
                code, r = self.main(argv, self.host)
                self.assertEqual((code, r['error']), (2, error))
                self.assertNotIn(PW, json.dumps(r))
        self.assertEqual(self.host.calls, [])

    def test_password_env_names_the_variable(self):
        os.environ.pop(bench.PASSWORD_ENV)
        os.environ['BOARD_PW'] = PW
        code, r = self.main(['sudo', '--via', 'adb', '--password-env', 'BOARD_PW', '--', 'true'], self.host)
        self.assertEqual(code, 0, r)


class FixedClock(bench.Host):
    def utcnow(self):
        return datetime.datetime(2026, 11, 30, 1, 2, 3, 456789, tzinfo=datetime.timezone.utc)


class TestRec(Case):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.root, 'steps', 'e1.log')

    def read(self):
        with open(self.log) as fh:
            return fh.read()

    def test_step_log_form(self):
        code, r = self.main(['rec', '--log', self.log, '--', 'echo hi; echo err >&2; exit 3'], FixedClock())
        self.assertEqual((code, r['status'], r['ok']), (1, 3, False))
        self.assertEqual(self.read(), '=== 2026-11-30T01:02:03.456Z $ echo hi; echo err >&2; exit 3\n'
                                      'hi\nerr\n--- exit 3\n')
        code, r = self.main(['rec', '--log', self.log, 'printf', 'x'], FixedClock())
        self.assertEqual(code, 0, r)
        self.assertTrue(self.read().endswith('--- exit 3\n=== 2026-11-30T01:02:03.456Z $ printf x\nx--- exit 0\n'))

    def test_output_holding_the_password_is_redacted(self):
        os.environ[bench.PASSWORD_ENV] = PW
        code, r = self.main(['rec', '--log', self.log, '--', 'echo "$%s" was here' % bench.PASSWORD_ENV],
                            FixedClock())
        self.assertEqual(code, 0)
        self.assertTrue(r['password_redacted'])
        self.assertNotIn(PW, self.read())
        self.assertIn(bench.REDACTED + ' was here\n', self.read())

    def test_refusals_write_no_log(self):
        os.environ[bench.PASSWORD_ENV] = PW
        for argv, error in ((['rec', '--log', self.log, '--', 'echo', PW], 'password-in-command'),
                            (['rec', '--log', self.log], 'no-command'),
                            (['rec', 'echo'], 'usage')):
            with self.subTest(error=error):
                code, r = self.main(argv, FixedClock())
                self.assertEqual((code, r['error']), (2, error))
        self.assertFalse(os.path.exists(self.log))


class FakeVenvHost(bench.Host):
    def __init__(self, freeze='pyserial==3.5\npyusb==1.3.1\n', fail=None):
        self.calls, self.freeze, self.fail = [], freeze, fail

    def run(self, argv, stdin=None, timeout=None, env=None):
        self.calls.append(argv)
        if self.fail and self.fail in argv:
            return bench.Result(1, b'', 'ERROR: no matching distribution\n')
        if argv[1:3] == ['-m', 'venv']:
            write(os.path.join(argv[3], 'bin', 'python'), '', 0o755)
        if 'freeze' in argv:
            return bench.Result(0, self.freeze.encode())
        return bench.Result(0)


class TestVenv(Case):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.root, 'venv')

    def test_requirements_are_pinned(self):
        self.assertEqual(bench.read_pins(), {'pyserial': '3.5', 'pyusb': '1.3.1'})

    def test_builds_installs_and_checks(self):
        host = FakeVenvHost(freeze='PySerial==3.5\npyusb==1.3.1\nother==1\n')
        r = bench.venv(host, self.path, python='/usr/bin/python3')
        self.assertTrue(r['ok'], r)
        self.assertTrue(r['created'])
        self.assertEqual([c[1:3] for c in host.calls], [['-m', 'venv'], ['-m', 'pip'], ['-m', 'pip']])
        self.assertIn(bench.REQUIREMENTS, host.calls[1])
        r = bench.venv(FakeVenvHost(), self.path)
        self.assertFalse(r['created'])

    def test_a_version_that_differs_fails(self):
        r = bench.venv(FakeVenvHost(freeze='pyserial==3.5\npyusb==1.2.1\n'), self.path)
        self.assertFalse(r['ok'])
        self.assertEqual(r['mismatched'], {'pyusb': {'pinned': '1.3.1', 'installed': '1.2.1'}})
        r = bench.venv(FakeVenvHost(freeze='pyusb==1.3.1\n'), self.path)
        self.assertEqual(r['mismatched'], {'pyserial': {'pinned': '3.5', 'installed': None}})

    def test_check_builds_nothing(self):
        host = FakeVenvHost()
        code, r = self.main(['venv', '--path', self.path, '--check'], host)
        self.assertEqual((code, r['error']), (2, 'no-venv'))
        self.assertEqual(host.calls, [])

    def test_unpinned_requirement_is_refused_before_anything_runs(self):
        req = os.path.join(self.root, 'requirements.txt')
        for text, error in (('pyserial>=3.5,<4\n', 'unpinned'), ('pyusb==1.3.1\npyserial\n', 'unpinned'),
                            ('# only a comment\n', 'no-pins')):
            with self.subTest(text=text):
                write(req, text)
                host = FakeVenvHost()
                with self.assertRaises(bench.Refusal) as c:
                    bench.venv(host, self.path, requirements=req)
                self.assertEqual(c.exception.payload['error'], error)
                self.assertEqual(host.calls, [])

    def test_failed_install_is_a_refusal(self):
        with self.assertRaises(bench.Refusal) as c:
            bench.venv(FakeVenvHost(fail='install'), self.path)
        self.assertEqual(c.exception.payload['error'], 'pip-install-failed')

    def test_default_path_is_fixed(self):
        os.environ['XDG_CACHE_HOME'] = '/c'
        self.assertEqual(bench.default_venv(), '/c/edge-efficiency-lab/venv')
        os.environ.pop('XDG_CACHE_HOME')
        self.assertEqual(bench.default_venv(), os.path.expanduser('~/.cache/edge-efficiency-lab/venv'))


class TestUsage(Case):
    def test_usage_errors_are_refusals(self):
        for argv in ([], ['nope'], ['preflight', '--via', 'usb'], ['deploy', '--bogus']):
            with self.subTest(argv=argv):
                code, r = self.main(argv, FakeVenvHost())
                self.assertEqual((code, r['error']), (2, 'usage'))


if __name__ == '__main__':
    unittest.main()
