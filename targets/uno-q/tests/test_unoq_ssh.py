"""host/unoq-ssh.sh's search for the board's address, against stand-ins for adb and ssh (issue #67).

No ssh or adb command is run and no board is reached by anything here. The
script itself is run, by /bin/sh, with a PATH that holds one directory made by
the test: links to the few tools the script and the stand-ins use, and two
Python programs written here and named `adb` and `ssh`, so that those names
can resolve to nothing else. The stand-in adb answers the two commands the
script sends, from a file the test writes; the stand-in ssh writes down its
arguments and connects to nothing. The line the stand-in adb prints for
`ip -4 -o addr show wlan0` is written from iproute2's documented one-line
format, not copied from the board, and that `adb get-serialno` prints the
serial alone on a line, or `unknown`, is adb's documented behaviour and has
not been tried: what the UNO Q and a real adb do is in docs/VALIDATION.md. The
addresses (192.0.2.0/24, reserved for documentation) and the serials are made
up. The remembered addresses are kept under a temporary XDG_CACHE_HOME, never
this machine's.
"""
import json
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from test_cycle import CYCLE, PASSWORD

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'host' / 'unoq-ssh.sh'
TOOLS = ('awk', 'mkdir', 'tar', 'cat')  # all the script and the stand-ins may find besides the two stand-ins
BOARD, MOVED, OTHER = '192.0.2.77', '192.0.2.78', '192.0.2.99'
S, T = '0000FAKE01', '0000FAKE02'

FAKE_ADB = r'''#!%(python)s
"""Not adb: answers the script's two commands from board.json, and anything else with a failure."""
import json, os, sys
state = %(state)r
args = sys.argv[1:]
sys.stdin.read()  # as `adb shell` does: whatever the caller left on stdin is gone after this (issue #120)
with open(os.path.join(state, 'adb-calls'), 'a') as f:
    f.write(json.dumps(args) + '\n')
try:
    with open(os.path.join(state, 'board.json')) as f:
        board = json.load(f)
except OSError:
    sys.exit('adb: no devices/emulators found')
if args[:1] == ['-s']:
    if args[1] != board['serial']:
        sys.exit("adb: device '%%s' not found" %% args[1])
    args = args[2:]
if args == ['get-serialno']:
    print(board['says_serial'])
elif args == ['shell', 'ip -4 -o addr show wlan0']:
    if board['address']:
        print('3: wlan0    inet %%s/24 brd 192.0.2.255 scope global dynamic noprefixroute wlan0\\       '
              'valid_lft 86000sec preferred_lft 86000sec' %% board['address'])
else:
    sys.exit('adb: the stand-in knows no such command: %%r' %% args)
'''

FAKE_SSH = r'''#!%(python)s
"""Not ssh: writes down its arguments, connects to nothing, and answers cycle.py's four commands on this machine."""
import json, os, shlex, subprocess, sys
state = %(state)r
args, options = sys.argv[1:], []
while args[:1] == ['-o']:
    options.append(args[1])
    args = args[2:]
destination, words = args[0], args[1:]
with open(os.path.join(state, 'ssh-calls'), 'a') as f:
    f.write(json.dumps({'options': options, 'destination': destination, 'words': words}) + '\n')
command = ' '.join(words)
if os.environ.get('EEL_STAND_IN_SSH_WARNS'):  # a line of the client's own on stderr, as a real ssh may write one
    sys.stderr.write("Warning: Permanently added 'unoq-made-up' (ED25519) to the list of known hosts.\n")
if command == 'stdin-probe':  # writes down the stdin it was given (issue #120)
    with open(os.path.join(state, 'ssh-stdin'), 'w') as f:
        f.write(sys.stdin.read())
elif command == 'echo "$SSH_CONNECTION"':
    print('192.0.2.10 50000 %%s 22' %% destination.partition('@')[2])
elif command.startswith('sudo '):
    if sys.stdin.read() != %(password)r + '\n':
        sys.exit('sudo: 1 incorrect password attempt')
    out = shlex.split(command)[shlex.split(command).index('--out') + 1]
    os.makedirs(out)
    with open(os.path.join(out, 'suspend.json'), 'w') as f:
        f.write('{"phase": "before", "boot_id": "boot-stand-in"}\n')
    with open(os.path.join(out, 'trial.ndjson'), 'w') as f:
        f.write('{"type": "start"}\n{"type": "verdict", "pass": true, "checks": {}, "estimated_suspended_s": 19.4}\n')
elif command.startswith(('cat ', 'tar ')):
    sys.exit(subprocess.call(shlex.split(command)))
elif command == 'exit 7':
    sys.exit(7)
'''


@unittest.skipUnless(all(shutil.which(t) for t in TOOLS) and pathlib.Path('/bin/sh').exists(),
                     'needs /bin/sh, awk, mkdir, tar and cat on this machine')
class ScriptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = pathlib.Path(tmp.name)
        self.bin, self.memory = self.d / 'bin', self.d / 'cache' / 'edge-efficiency-lab'
        self.bin.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.stand_in('ssh', FAKE_SSH)
        self.stand_in('adb', FAKE_ADB)
        self.env = {'PATH': str(self.bin), 'HOME': str(self.d / 'home'), 'XDG_CACHE_HOME': str(self.d / 'cache')}

    def stand_in(self, name, source):
        p = self.bin / name
        p.write_text(source % {'python': sys.executable, 'state': str(self.d), 'password': PASSWORD})
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def board_on_usb(self, address=BOARD, serial=S, says_serial=None):
        (self.d / 'board.json').write_text(json.dumps(
            {'address': address, 'serial': serial, 'says_serial': serial if says_serial is None else says_serial}))

    def remember(self, unit, text):
        self.memory.mkdir(parents=True, exist_ok=True)
        (self.memory / ('unoq-host-' + unit)).write_text(text)

    def remembered(self):
        return {p.name[len('unoq-host-'):]: p.read_text() for p in self.memory.glob('unoq-host-*')}

    def calls(self, name):
        p = self.d / (name + '-calls')
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def run_script(self, *words, **env):
        p = subprocess.run(['/bin/sh', str(SCRIPT), *words], env={**self.env, **env}, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def reached(self):
        """The one destination and host-key name the stand-in ssh was given."""
        calls = self.calls('ssh')
        self.assertEqual(len(calls), 1, calls)
        alias = [o for o in calls[0]['options'] if o.startswith('HostKeyAlias=')]
        self.assertEqual(len(alias), 1, calls)
        return calls[0]['destination'], alias[0][len('HostKeyAlias='):]

    def refused(self, **env):
        status, out, err = self.run_script('true', **env)
        self.assertEqual((status, out, self.calls('ssh')), (2, '', []), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith('unoq-ssh: no address for the board. Set UNOQ_HOST'), err)
        return err


class TheAddressAnOperatorGives(ScriptTest):
    def test_it_is_used_as_given_and_nothing_is_asked_or_remembered(self):
        self.board_on_usb()
        self.remember('default', OTHER + '\n')
        status, out, err = self.run_script('uname', '-a', UNOQ_HOST='unoq.example')
        self.assertEqual((status, out, err), (0, '', ''))
        self.assertEqual(self.reached(), ('arduino@unoq.example', 'unoq-default'))
        self.assertEqual(self.calls('ssh')[0]['words'], ['uname', '-a'])
        self.assertEqual((self.calls('adb'), self.remembered()), ([], {'default': OTHER + '\n'}))

    def test_the_options_are_key_only_and_the_exit_status_is_the_commands(self):
        status, _, _ = self.run_script('exit 7', UNOQ_HOST=BOARD, UNOQ_USER='root', UNOQ_SERIAL=S)
        self.assertEqual((status, self.reached()), (7, ('root@' + BOARD, 'unoq-' + S)))
        self.assertEqual(self.calls('ssh')[0]['options'], ['BatchMode=yes', 'ConnectTimeout=8', 'HostKeyAlias=unoq-' + S,
                                                          'StrictHostKeyChecking=accept-new'])


class TheAddressReadOverAdb(ScriptTest):
    def test_without_a_serial_it_is_remembered_with_the_serial_adb_names(self):
        self.board_on_usb()
        status, _, err = self.run_script('true')
        self.assertEqual((status, err, self.reached()), (0, '', ('arduino@' + BOARD, 'unoq-default')))
        self.assertEqual(self.remembered(), {'default': '%s\n%s\n' % (BOARD, S)})
        self.assertEqual(self.calls('adb'), [['shell', 'ip -4 -o addr show wlan0'], ['get-serialno']])

    def test_the_callers_stdin_reaches_ssh_whole_whatever_adb_reads(self):
        # bench.py's sudo step writes the password on stdin for `sudo -S` (issue #120).
        for serial in ({}, {'UNOQ_SERIAL': S}):
            with self.subTest(**serial):
                self.board_on_usb()
                p = subprocess.run(['/bin/sh', str(SCRIPT), 'stdin-probe'], env={**self.env, **serial},
                                   input='made-up-password\n', stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   universal_newlines=True, timeout=60)
                self.assertEqual((p.returncode, p.stderr), (0, ''))
                self.assertGreaterEqual(len(self.calls('adb')), 1)  # the lookup did run
                self.assertEqual((self.d / 'ssh-stdin').read_text(), 'made-up-password\n')
                (self.d / 'adb-calls').unlink()

    def test_with_a_serial_that_board_is_asked_and_it_is_remembered_under_the_serial(self):
        self.board_on_usb()
        status, _, err = self.run_script('true', UNOQ_SERIAL=S)
        self.assertEqual((status, err, self.reached()), (0, '', ('arduino@' + BOARD, 'unoq-' + S)))
        self.assertEqual(self.remembered(), {S: '%s\n%s\n' % (BOARD, S)})
        self.assertEqual(self.calls('adb'), [['-s', S, 'shell', 'ip -4 -o addr show wlan0']])

    def test_a_serial_adb_does_not_name_is_not_written_down(self):
        for says in ('unknown', '', 'two words', 'error: more than one device/emulator', S + '\n' + T, 'unknown\n' + S):
            with self.subTest(says=says):
                self.board_on_usb(says_serial=says)
                self.assertEqual(self.run_script('true')[0], 0)
                self.assertEqual(self.remembered(), {'default': BOARD + '\n'})

    def test_it_replaces_what_was_remembered(self):
        self.remember('default', '%s\n%s\n' % (OTHER, T))
        self.board_on_usb(address=MOVED)
        self.run_script('true')
        self.assertEqual((self.reached()[0], self.remembered()), ('arduino@' + MOVED, {'default': '%s\n%s\n' % (MOVED, S)}))

    def test_another_boards_serial_reads_nothing_and_remembers_nothing(self):
        self.board_on_usb(serial=T)
        self.refused(UNOQ_SERIAL=S)
        self.assertEqual(self.remembered(), {})

    def test_a_board_with_no_wlan0_address_falls_to_the_memory(self):
        self.board_on_usb(address='')
        self.remember('default', BOARD + '\n')
        status, _, err = self.run_script('true')
        self.assertEqual((status, self.reached()[0], self.remembered()), (0, 'arduino@' + BOARD, {'default': BOARD + '\n'}))
        self.assertIn('remembered address ' + BOARD, err)


class TheAddressRemembered(ScriptTest):
    """adb finds no board in any of these: its USB port is down, as after every suspend (#27)."""

    def test_the_entry_of_the_name_asked_for_is_used_and_announced(self):
        for unit, env in (('default', {}), (S, {'UNOQ_SERIAL': S})):
            for text in (BOARD + '\n', '%s\n%s\n' % (BOARD, S), BOARD):  # as written before #67, since, and by hand
                with self.subTest(unit=unit, text=text):
                    for stale in (self.d / 'ssh-calls', self.memory):  # of the subtest before this one
                        shutil.rmtree(str(stale)) if stale.is_dir() else stale.exists() and stale.unlink()
                    self.remember(unit, text)
                    status, _, err = self.run_script('true', **env)
                    self.assertEqual((status, self.reached()), (0, ('arduino@' + BOARD, 'unoq-' + unit)))
                    self.assertEqual(err, 'unoq-ssh: using the remembered address %s (set UNOQ_HOST if the board has '
                                          'moved)\n' % BOARD)
                    self.assertEqual(self.remembered(), {unit: text})

    def test_it_is_used_when_there_is_no_adb_at_all(self):
        (self.bin / 'adb').unlink()
        self.remember('default', BOARD + '\n')
        self.assertEqual((self.run_script('true')[0], self.reached()[0]), (0, 'arduino@' + BOARD))

    def test_only_home_is_needed_to_find_it(self):
        (self.d / 'home' / '.cache' / 'edge-efficiency-lab').mkdir(parents=True)
        (self.d / 'home' / '.cache' / 'edge-efficiency-lab' / 'unoq-host-default').write_text(BOARD + '\n')
        env = {k: v for k, v in self.env.items() if k != 'XDG_CACHE_HOME'}
        p = subprocess.run(['/bin/sh', str(SCRIPT), 'true'], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        self.assertEqual((p.returncode, self.reached()[0]), (0, 'arduino@' + BOARD))


class ASerialWithNothingRememberedUnderIt(ScriptTest):
    """Issue #67: the address was remembered without UNOQ_SERIAL, and cycle.py --serial asks under the serial."""

    def test_the_address_remembered_without_a_serial_is_used_and_the_script_says_so(self):
        self.remember('default', BOARD + '\n')  # as the script wrote it before it kept the serial
        status, out, err = self.run_script('true', UNOQ_SERIAL=S)
        self.assertEqual((status, out), (0, ''), err)
        self.assertEqual(self.reached(), ('arduino@' + BOARD, 'unoq-' + S))  # the key stays under the name asked for
        self.assertEqual(len(err.splitlines()), 1, err)
        for said in ('UNOQ_SERIAL=' + S, BOARD, 'without UNOQ_SERIAL', 'does not say which board', 'UNOQ_HOST'):
            self.assertIn(said, err)
        self.assertEqual(self.remembered(), {'default': BOARD + '\n'})  # only a read over adb is ever written down

    def test_one_that_records_this_serial_is_used_and_said_to_be_this_boards(self):
        self.remember('default', '%s\n%s\n' % (BOARD, S))
        status, _, err = self.run_script('true', UNOQ_SERIAL=S)
        self.assertEqual((status, self.reached()), (0, ('arduino@' + BOARD, 'unoq-' + S)), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        for said in ('UNOQ_SERIAL=' + S, BOARD, 'without UNOQ_SERIAL', 'read from this board', 'UNOQ_HOST'):
            self.assertIn(said, err)
        self.assertNotIn('does not say', err)

    def test_one_that_records_another_serial_is_not_used_and_the_refusal_names_it(self):
        self.remember('default', '%s\n%s\n' % (OTHER, T))
        err = self.refused(UNOQ_SERIAL=S)
        for said in (T, S, 'remembered without UNOQ_SERIAL', 'not used', str(self.memory / ('unoq-host-' + S))):
            self.assertIn(said, err)

    def test_the_serials_own_entry_comes_first_and_says_nothing_of_the_other(self):
        self.remember('default', OTHER + '\n')
        self.remember(S, BOARD + '\n')
        status, _, err = self.run_script('true', UNOQ_SERIAL=S)
        self.assertEqual((status, self.reached()[0]), (0, 'arduino@' + BOARD))
        self.assertNotIn('without UNOQ_SERIAL', err)

    def test_an_entry_under_another_serial_is_never_used(self):
        self.remember(T, OTHER + '\n')
        self.assertNotIn(T, self.refused(UNOQ_SERIAL=S))  # nor offered: the operator has said which board

    def test_a_read_over_adb_still_comes_before_any_memory(self):
        self.remember('default', OTHER + '\n')
        self.board_on_usb(address=MOVED)
        status, _, err = self.run_script('true', UNOQ_SERIAL=S)
        self.assertEqual((status, err, self.reached()[0]), (0, '', 'arduino@' + MOVED))
        self.assertEqual(self.remembered(), {'default': OTHER + '\n', S: '%s\n%s\n' % (MOVED, S)})


class NoAddress(ScriptTest):
    def test_the_refusal_names_the_variable_to_set_and_where_it_looked(self):
        for env, unit in (({}, 'default'), ({'UNOQ_SERIAL': S}, S)):
            err = self.refused(**env)
            self.assertIn(str(self.memory / ('unoq-host-' + unit)), err)
            self.assertIn('USB', err)
            self.assertNotIn('UNOQ_SERIAL to', err)

    def test_an_empty_entry_is_no_address_and_is_not_offered_as_one(self):
        self.remember('default', '\n')
        self.assertNotIn('UNOQ_SERIAL to', self.refused())  # `default` is not a serial, and it holds nothing
        self.refused(UNOQ_SERIAL=S)
        self.remember(T, '')
        self.remember(S, BOARD + '\n')
        err = self.refused()
        self.assertIn('set UNOQ_SERIAL to %s to use it' % S, err)
        self.assertNotIn(T, err)
        self.assertEqual(self.calls('ssh'), [])  # reading the entries to name them reached for none of them

    def test_without_a_serial_it_names_the_serials_that_have_an_address(self):
        self.remember(T, OTHER + '\n')
        self.remember(S, BOARD + '\n')
        err = self.refused()
        self.assertIn('UNOQ_SERIAL to %s or %s' % (S, T), err)
        self.assertEqual(self.calls('ssh'), [])  # named, not chosen: which board is meant is the operator's to say


class CycleThroughTheScript(ScriptTest):
    """cycle.py as a child process through the real script: the run of 2026-11-17 that was refused, on stand-ins."""

    def cycle(self, *extra, **env):
        out, remote = self.d / 'run', self.d / 'board' / 'eel-trials'
        p = subprocess.run([sys.executable, str(CYCLE), 's2idle', '--control', 'ssh', '--cycles', '2', '--out', str(out),
                            '--trial-py', '/x/trial.py', '--password-env', 'UNOQ_SUDO', '--remote-dir', str(remote),
                            '--settle-s', '0', '--poll-s', '0.1', *extra],
                           env={**self.env, 'UNOQ_SUDO': PASSWORD, 'COPYFILE_DISABLE': '1', **env},
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=120)
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1, p.stdout + p.stderr)
        return p.returncode, json.loads(lines[0]), p.stderr

    def test_a_serial_and_an_address_remembered_without_one_is_a_run_and_says_where_the_address_came_from(self):
        self.remember('default', BOARD + '\n')
        status, summary, err = self.cycle('--serial', S)
        self.assertEqual((status, summary.get('error'), summary.get('cycles_passed')), (0, None, 2), err)
        self.assertEqual((summary['serial'], summary['host'], summary['control']), (S, BOARD, 'ssh'))
        calls = self.calls('ssh')
        self.assertEqual({c['destination'] for c in calls}, {'arduino@' + BOARD})
        self.assertEqual({o for c in calls for o in c['options'] if o.startswith('HostKeyAlias=')},
                         {'HostKeyAlias=unoq-' + S})
        # The script's one line about the address it fell back to reaches the operator, once, and not through stdout.
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn('without UNOQ_SERIAL', err)
        self.assertIn('unoq-ssh:', err)
        self.assertEqual(len(self.calls('adb')), 1)  # the lookup ran once; later commands were held to its answer
        self.assertNotIn('correct horse', err + json.dumps(summary) + json.dumps(calls))

    def test_a_run_that_finds_no_address_is_refused_and_the_refusal_names_the_variable(self):
        self.remember('default', '%s\n%s\n' % (OTHER, T))
        status, refusal, err = self.cycle('--serial', S)
        self.assertEqual((status, refusal['error'], err), (2, 'ssh-unavailable', ''))
        self.assertTrue(refusal['detail'].startswith('exit status 2: unoq-ssh: no address for the board. Set UNOQ_HOST'),
                        refusal)
        self.assertIn(T, refusal['detail'])
        self.assertEqual(self.calls('ssh'), [])
        self.assertFalse((self.d / 'run').exists())

    def test_what_the_ssh_client_itself_says_on_that_command_comes_through_with_it(self):
        # The script ends by exec'ing ssh, so one stderr carries both; cycle.py passes on all of it, from the lookup only.
        self.remember('default', BOARD + '\n')
        status, summary, err = self.cycle('--serial', S, EEL_STAND_IN_SSH_WARNS='1')
        self.assertEqual((status, summary['cycles_passed']), (0, 2), err)
        lines = err.splitlines()
        self.assertEqual(len(lines), 2, err)
        self.assertTrue(lines[0].startswith('unoq-ssh: nothing is remembered') and lines[1].startswith('Warning: '), err)

    def test_a_lookup_that_says_nothing_leaves_stderr_empty(self):
        status, summary, err = self.cycle('--serial', S, UNOQ_HOST=BOARD)
        self.assertEqual((status, summary['cycles_passed'], summary['host'], err), (0, 2, BOARD, ''))


if __name__ == '__main__':
    unittest.main()
