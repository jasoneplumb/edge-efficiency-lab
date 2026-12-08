"""host/detach.sh, against a stand-in for ssh (issue #150).

No ssh command is run and no board is reached by anything here. The script is
run by /bin/sh with a PATH that holds one directory made by the test: links to
the few tools the scripts use, and a Python program named `ssh`, so that the
name can resolve to nothing else. The stand-in exits with the codes the test
lists, one per call, in order, and writes down the command of each. Exit 255
is what a real ssh returns when the remote end closes the connection, as the
board does while it shuts down; that the board does close it was seen on
2026-12-08 (docs/VALIDATION.md). The address (192.0.2.0/24, reserved for
documentation) is made up, and the remembered addresses are kept under a
temporary XDG_CACHE_HOME, never this machine's.
"""
import json
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HOST = pathlib.Path(__file__).resolve().parents[1] / 'host'
TOOLS = ('dirname', 'sleep', 'cat')
BOARD = '192.0.2.77'

FAKE_SSH = r'''#!%(python)s
"""Not ssh: writes down the command it was asked to run and exits as the test says."""
import json, os, sys
state = %(state)r
args = sys.argv[1:]
while args[:1] == ['-o']:
    args = args[2:]
with open(os.path.join(state, 'calls'), 'a') as f:
    f.write(json.dumps(' '.join(args[1:])) + '\n')
with open(os.path.join(state, 'codes')) as f:
    codes = json.load(f)
n = sum(1 for _ in open(os.path.join(state, 'calls')))
sys.exit(codes[n - 1] if n <= len(codes) else codes[-1])
'''


class Detach(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        bin_ = self.dir / 'bin'
        bin_.mkdir()
        for tool in TOOLS:
            found = shutil.which(tool)
            self.assertIsNotNone(found, tool)
            (bin_ / tool).symlink_to(found)
        ssh = bin_ / 'ssh'
        ssh.write_text(FAKE_SSH % {'python': sys.executable, 'state': str(self.dir)})
        ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
        self.env = {'PATH': str(bin_), 'HOME': str(self.dir), 'XDG_CACHE_HOME': str(self.dir / 'cache'),
                    'UNOQ_HOST': BOARD, 'DETACH_WAIT': '3'}

    def run_detach(self, codes):
        (self.dir / 'codes').write_text(json.dumps(codes))
        done = subprocess.run(['/bin/sh', str(HOST / 'detach.sh')], env=self.env,
                              capture_output=True, text=True, timeout=30)
        calls = (self.dir / 'calls').read_text().splitlines() if (self.dir / 'calls').exists() else []
        return done, [json.loads(c) for c in calls]

    def test_powers_off_and_waits_until_the_board_is_gone(self):
        # answers; the power-off closes the connection; still up once; then gone
        done, calls = self.run_detach([0, 255, 0, 255])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('unplug it', done.stdout)
        self.assertEqual(calls[0], 'true')
        self.assertIn('nsenter', calls[1])
        self.assertIn('-t 1', calls[1])
        self.assertTrue(calls[1].endswith('systemctl poweroff'))
        self.assertTrue(calls[1].startswith('sync;'))
        self.assertEqual(calls[2:], ['true', 'true'])

    def test_a_clean_exit_from_the_power_off_is_success_too(self):
        done, calls = self.run_detach([0, 0, 255])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_sends_nothing_when_the_board_does_not_answer(self):
        done, calls = self.run_detach([255])
        self.assertEqual(done.returncode, 2)
        self.assertEqual(calls, ['true'])
        self.assertIn('nothing was sent', done.stderr)

    def test_a_failed_power_off_says_the_board_is_still_on(self):
        done, calls = self.run_detach([0, 1])
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(calls), 2)
        self.assertIn('still on', done.stderr)

    def test_never_says_unplug_while_the_board_still_answers(self):
        done, calls = self.run_detach([0, 255, 0])
        self.assertEqual(done.returncode, 1)
        self.assertNotIn('unplug it', done.stdout)
        self.assertIn('do not unplug', done.stderr)
        self.assertEqual(calls[2:], ['true'] * 3)  # DETACH_WAIT=3: one probe a second

    def test_another_image_can_be_named(self):
        self.env['UNOQ_ROOT_IMAGE'] = 'example/root-image:1'
        done, calls = self.run_detach([0, 255, 255])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('example/root-image:1', calls[1])


if __name__ == '__main__':
    unittest.main()
