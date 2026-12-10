#!/usr/bin/env python3
"""Bench host steps for the UNO Q, each as one JSON verdict (issue #115).

    bench.py venv [--path DIR] [--check]
    bench.py preflight|postflight [--via ssh|adb] [--serial S] [--tools-dir D]
    bench.py deploy [--via ssh|adb] [--serial S] [--tools-dir D] [--ref REF] [--check]
    bench.py sudo [--via ssh|adb] [--serial S] [--password-env NAME] -- COMMAND [ARG...]
    bench.py rec --log FILE -- SHELL COMMAND

Each prints exactly one JSON object on stdout, as tools/smoke.py does (D26):
exit 0 when `ok`, 1 when the step ran and something did not match, 2 for a
structured refusal (`{"ok": false, "error": ...}`), argument errors included.

venv        builds the pinned venv from requirements.txt beside this file under
            one fixed path, ${XDG_CACHE_HOME:-~/.cache}/edge-efficiency-lab/venv
            unless --path is given, and checks `pip freeze` against every pin.
            --check builds nothing. A requirement that is not `name==version` is
            refused before anything runs.
preflight   reads the board's state against its defaults, the probes sessions
postflight  ran by hand before and after a trial: /sys/power/mem_sleep selects
            `deep`; the router UART ttyHS1's power/wakeup is `disabled`; the
            Bridge sketch answers `eel_state` (bridge_rpc.py in --tools-dir)
            with its layout, the Bridge variant and the arm `idle`; and no
            trial.py is running. Both run the same probes; the verdict's
            `phase` says which was asked for. The defaults are those recorded in
            docs/VALIDATION.md and issue #76 for image 20251127-441.
deploy      copies every targets/uno-q/target/*.py as it is at --ref (default
            origin/mainline, never the working tree) into --tools-dir on the
            board, then reads each copy's SHA-256 back with sha256sum and
            compares it with the blob at --ref. --check copies nothing.
sudo        runs one command on the board as `sudo -k -S -p '' -- COMMAND`,
            each word quoted once with shlex.quote for the board's one shell,
            the password read from the environment variable --password-env
            names (default UNOQ_SUDO) and sent only on the command's stdin.
            -k makes sudo read it every time, so it never falls through to
            the command's stdin from a cached credential.
rec         runs a shell command on this host under /bin/sh and appends
            `=== <UTC time> $ <command>`, its output (stdout and stderr) and
            `--- exit N` to --log, the step-log form of
            trials/bridge-reboot-2026-11-18/steps/. The output is also copied
            to stderr, so stdout holds only the verdict.

The password: sudo refuses with `no-password` when the variable is unset or
empty, and both sudo and rec refuse a command whose text holds it. It is never
in an argv, a file this writes, or a verdict: output that holds it is written
with `[UNOQ_SUDO]` in its place and the verdict says so (`password_redacted`;
for sudo that also makes `ok` false). tools/scan_trials.py checks committed
records for it when $UNOQ_SUDO is set.

The board is reached by host/unoq-ssh.sh (--via ssh, the default: the USB
port is lost after a suspend, #27) or `adb [-s SERIAL] shell` (--via adb).
--serial is the board's adb serial, and is passed to unoq-ssh.sh as
$UNOQ_SERIAL. A transport that fails is `board-unreachable`.

preflight, postflight and deploy ran on the board over SSH on 2026-12-10
(issue #153). sudo, rec, venv and the adb path have run against fakes only
(targets/uno-q/tests/test_bench.py). Runs on Python 3.9.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
REQUIREMENTS = os.path.join(HERE, 'requirements.txt')
SSH = os.path.join(HERE, 'unoq-ssh.sh')
TARGET_DIR = 'targets/uno-q/target'
TOOLS_DIR = '/home/arduino/eel-trials/repo'
DEFAULT_REF = 'origin/mainline'
PASSWORD_ENV = 'UNOQ_SUDO'
REDACTED = '[UNOQ_SUDO]'
TIMEOUT_S = 60

# The board's state as it boots, image 20251127-441 (docs/VALIDATION.md, issue #76).
MEM_SLEEP = 'deep'
UART_TTY = 'ttyHS1'
UART_WAKEUP = 'disabled'
LAYOUT, VARIANT_BRIDGE, ARM_IDLE = 0x5EED0003, 2, 0  # target/bridge_rpc.py: eel_state's words 0, 1 and 5

REQUIREMENT = re.compile(r'^([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.+!-]*)$')
SHA256 = re.compile(r'^([0-9a-f]{64}) [ *](.+)$')


class Refusal(Exception):
    """Carries a structured payload; main() prints it and exits 2."""

    def __init__(self, error, **detail):
        super().__init__(error)
        self.payload = dict(ok=False, error=error, **detail)


class Result:
    """What one command did. `status` is None when it did not finish or could not be run; stdout is bytes."""

    def __init__(self, status, stdout=b'', stderr='', timed_out=False):
        self.status, self.stdout, self.stderr, self.timed_out = status, stdout, stderr, timed_out


class Host:
    """Everything a step touches outside this process, so tests can stand in a fake."""

    def run(self, argv, stdin=None, timeout=TIMEOUT_S, env=None):
        """`stdin` is bytes or None (then the child gets none: adb and ssh would read ours)."""
        try:
            p = subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                               env=dict(os.environ, **env) if env else None)
        except subprocess.TimeoutExpired:
            return Result(None, timed_out=True)
        except OSError as e:
            return Result(None, stderr='%s: %s' % (type(e).__name__, e))
        return Result(p.returncode, p.stdout, p.stderr.decode('utf-8', 'replace'))

    def utcnow(self):
        return datetime.datetime.now(datetime.timezone.utc)


class Board:
    """One shell command on the board per call, through unoq-ssh.sh or adb."""

    def __init__(self, host, via='ssh', serial=None):
        self.host, self.via, self.serial = host, via, serial

    def argv(self, text):
        if self.via == 'ssh':
            return [SSH, text]
        return ['adb'] + (['-s', self.serial] if self.serial else []) + ['shell', text]

    def shell(self, text, stdin=None, timeout=TIMEOUT_S):
        env = {'UNOQ_SERIAL': self.serial} if self.via == 'ssh' and self.serial else None
        r = self.host.run(self.argv(text), stdin=stdin, timeout=timeout, env=env)
        if r.status is None:
            raise Refusal('board-unreachable', via=self.via, timed_out=r.timed_out, detail=r.stderr.strip()[-500:])
        return r


# --- venv -------------------------------------------------------------------------------------------------------

def default_venv():
    cache = os.environ.get('XDG_CACHE_HOME') or os.path.join(os.path.expanduser('~'), '.cache')
    return os.path.join(cache, 'edge-efficiency-lab', 'venv')


def read_pins(path=REQUIREMENTS):
    """{normalized name: version} from `name==version` lines; anything else is refused."""
    pins = {}
    with open(path) as fh:
        for number, raw in enumerate(fh, 1):
            line = raw.split('#', 1)[0].strip()
            if not line:
                continue
            m = REQUIREMENT.match(line)
            if not m:
                raise Refusal('unpinned', file=path, line=number, detail='not name==version: %r' % line)
            pins[normalize(m.group(1))] = m.group(2)
    if not pins:
        raise Refusal('no-pins', file=path)
    return pins


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def venv(host, path, check_only=False, requirements=REQUIREMENTS, python=sys.executable):
    pins = read_pins(requirements)
    vpython = os.path.join(path, 'bin', 'python')
    created = False
    if not check_only:
        if not os.path.exists(vpython):
            r = host.run([python, '-m', 'venv', path], timeout=300)
            if r.status != 0:
                raise Refusal('venv-failed', path=path, detail=r.stderr.strip()[-500:])
            created = True
        r = host.run([vpython, '-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', requirements],
                     timeout=600)
        if r.status != 0:
            raise Refusal('pip-install-failed', path=path, detail=r.stderr.strip()[-500:])
    if not os.path.exists(vpython):
        raise Refusal('no-venv', path=path)
    r = host.run([vpython, '-m', 'pip', 'freeze', '--disable-pip-version-check'])
    if r.status != 0:
        raise Refusal('pip-freeze-failed', path=path, detail=r.stderr.strip()[-500:])
    installed = {}
    for line in r.stdout.decode('utf-8', 'replace').splitlines():
        name, sep, version = line.strip().partition('==')
        if sep:
            installed[normalize(name)] = version
    mismatched = {n: {'pinned': v, 'installed': installed.get(n)} for n, v in sorted(pins.items())
                  if installed.get(n) != v}
    return {'ok': not mismatched, 'step': 'venv', 'path': path, 'python': vpython, 'created': created,
            'pinned': pins, 'mismatched': mismatched}


# --- preflight and postflight -------------------------------------------------------------------------------------

def probe_script(tools_dir, sys_root='/sys'):
    """One shell script printing each probe's output after a `@@name` line. `[t]rial` keeps pgrep from matching
    the shell that runs this script, whose own command line holds the pattern."""
    q = shlex.quote
    return '; '.join([
        'echo @@mem_sleep', 'cat %s 2>&1' % q(sys_root + '/power/mem_sleep'),
        'echo @@uart_wakeup', 'cat %s 2>&1' % q('%s/class/tty/%s/power/wakeup' % (sys_root, UART_TTY)),
        'echo @@trials', "pgrep -af '[t]rial[.]py'",
        'echo @@eel_state', 'python3 %s eel_state 2>&1' % q(tools_dir.rstrip('/') + '/bridge_rpc.py'),
        'echo @@end',
    ])


def sections(text):
    out, name = {}, None
    for line in text.splitlines():
        if line.startswith('@@'):
            name = line[2:]
            out[name] = []
        elif name is not None:
            out[name].append(line)
    return out


def selected(mem_sleep):
    m = re.search(r'\[([^\]]+)\]', mem_sleep)
    return m.group(1) if m else None


def check_eel_state(lines):
    """The last line is bridge_rpc.py's one JSON reply to eel_state."""
    try:
        r = json.loads(lines[-1])
    except (IndexError, ValueError):
        return {'ok': False, 'found': lines[-3:], 'detail': 'no JSON from bridge_rpc.py'}
    v = r.get('result') if isinstance(r, dict) else None
    if not (isinstance(r, dict) and r.get('ok')):
        return {'ok': False, 'found': r.get('failure') if isinstance(r, dict) else r,
                'detail': r.get('detail') if isinstance(r, dict) else None}
    if not (isinstance(v, list) and len(v) == 6 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)):
        return {'ok': False, 'found': v, 'detail': 'eel_state is not six integers'}
    problems = []
    if v[0] != LAYOUT:
        problems.append('layout 0x%08x, expected 0x%08x' % (v[0] & 0xFFFFFFFF, LAYOUT))
    if v[1] != VARIANT_BRIDGE:
        problems.append('variant %d, expected %d (the Bridge sketch)' % (v[1], VARIANT_BRIDGE))
    if v[5] != ARM_IDLE:
        problems.append('arm state %d, expected %d (idle)' % (v[5], ARM_IDLE))
    return {'ok': not problems, 'found': v, 'detail': '; '.join(problems) or None}


def flight(board, phase, tools_dir=TOOLS_DIR, sys_root='/sys'):
    r = board.shell(probe_script(tools_dir, sys_root))
    got = sections(r.stdout.decode('utf-8', 'replace'))
    if 'end' not in got:
        raise Refusal('board-unreachable', via=board.via, status=r.status, detail=r.stderr.strip()[-500:])
    mem = ' '.join(got['mem_sleep']).strip()
    wake = ' '.join(got['uart_wakeup']).strip()
    trials = [line for line in got['trials'] if line.strip()]
    checks = {
        'mem_sleep': {'ok': selected(mem) == MEM_SLEEP, 'found': mem, 'expected': MEM_SLEEP},
        'uart_wakeup': {'ok': wake == UART_WAKEUP, 'found': wake, 'expected': UART_WAKEUP, 'tty': UART_TTY},
        'eel_state': check_eel_state(got['eel_state']),
        'no_trial_running': {'ok': not trials, 'found': trials},
    }
    return {'ok': all(c['ok'] for c in checks.values()), 'step': phase, 'via': board.via,
            'failed': sorted(n for n, c in checks.items() if not c['ok']), 'checks': checks}


# --- deploy -------------------------------------------------------------------------------------------------------

def git(host, repo, *args):
    r = host.run(['git', '-C', repo] + list(args))
    if r.status != 0:
        raise Refusal('git-failed', command='git ' + ' '.join(args), detail=r.stderr.strip()[-500:])
    return r.stdout


def files_at(host, repo, ref):
    """{name: bytes} for every target/*.py at `ref`, and the commit it names."""
    commit = git(host, repo, 'rev-parse', '--verify', '--quiet', ref + '^{commit}').decode().strip()
    names = [n for n in git(host, repo, 'ls-tree', '--name-only', commit, TARGET_DIR + '/').decode().splitlines()
             if n.endswith('.py')]
    if not names:
        raise Refusal('nothing-to-deploy', ref=ref, commit=commit, dir=TARGET_DIR)
    return commit, {os.path.basename(n): git(host, repo, 'show', '%s:%s' % (commit, n)) for n in names}


def deploy(board, repo=ROOT, ref=DEFAULT_REF, tools_dir=TOOLS_DIR, check_only=False):
    commit, files = files_at(board.host, repo, ref)
    d = tools_dir.rstrip('/')
    q = shlex.quote
    copied = []
    if not check_only:
        for name, data in sorted(files.items()):
            part = '%s/.%s.part' % (d, name)
            r = board.shell('mkdir -p %s && cat > %s && mv -f %s %s' % (q(d), q(part), q(part), q(d + '/' + name)),
                            stdin=data)
            if r.status != 0:
                raise Refusal('copy-failed', file=name, status=r.status, detail=r.stderr.strip()[-500:])
            copied.append(name)
    # Nothing there yet (no directory, no *.py) is an empty listing; any other failure is a refusal, not a mismatch.
    r = board.shell('[ -d %s ] || exit 0; cd %s || exit 1; set -- *.py; [ -e "$1" ] || exit 0; sha256sum -- "$@"'
                    % (q(d), q(d)))
    if r.status != 0:
        raise Refusal('hash-failed', tools_dir=d, status=r.status, copied=copied, detail=r.stderr.strip()[-500:])
    remote = {}
    for line in r.stdout.decode('utf-8', 'replace').splitlines():
        m = SHA256.match(line.strip())
        if m:
            remote[m.group(2)] = m.group(1)
    rows = []
    for name, data in sorted(files.items()):
        want = hashlib.sha256(data).hexdigest()
        rows.append({'file': name, 'sha256': want, 'board_sha256': remote.get(name), 'match': remote.get(name) == want})
    extra = sorted(set(remote) - set(files))
    return {'ok': all(row['match'] for row in rows), 'step': 'deploy', 'via': board.via, 'ref': ref,
            'commit': commit, 'tools_dir': d, 'copied': copied,
            'mismatched': [row['file'] for row in rows if not row['match']], 'files': rows,
            'extra_on_board': extra}


# --- sudo ---------------------------------------------------------------------------------------------------------

def password(env_name):
    pw = os.environ.get(env_name) or ''
    if '\n' in pw:
        raise Refusal('password-has-newline', password_env=env_name)
    return pw


def redact(text, pw):
    return (text.replace(pw, REDACTED), True) if pw and pw in text else (text, False)


def sudo(board, command, env_name=PASSWORD_ENV):
    pw = password(env_name)
    if not pw:
        raise Refusal('no-password', password_env=env_name, detail='set %s to the board account\'s password' % env_name)
    if not command:
        raise Refusal('no-command')
    if any(pw in word for word in command) or pw in ' '.join(command):  # a password with a space spans words
        raise Refusal('password-in-command', password_env=env_name)
    text = "sudo -k -S -p '' -- " + ' '.join(shlex.quote(w) for w in command)
    r = board.shell(text, stdin=(pw + '\n').encode('utf-8'))
    out, a = redact(r.stdout.decode('utf-8', 'replace'), pw)
    err, b = redact(r.stderr, pw)
    return {'ok': r.status == 0 and not (a or b), 'step': 'sudo', 'via': board.via, 'command': command,
            'status': r.status, 'stdout': out, 'stderr': err, 'password_redacted': a or b}


# --- rec ----------------------------------------------------------------------------------------------------------

def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%S.') + '%03dZ' % (t.microsecond // 1000)


def rec(host, log, command, echo=None, env_name=PASSWORD_ENV):
    """Run `command` under /bin/sh, appending its step log to `log`. `echo` gets each output line as well."""
    pw = password(env_name)
    if not command.strip():
        raise Refusal('no-command')
    if pw and pw in command:
        raise Refusal('password-in-command', password_env=env_name)
    os.makedirs(os.path.dirname(os.path.abspath(log)), exist_ok=True)
    started = stamp(host.utcnow())
    redacted = False
    with open(log, 'a', encoding='utf-8') as fh:
        fh.write('=== %s $ %s\n' % (started, command))
        fh.flush()
        try:
            p = subprocess.Popen(['/bin/sh', '-c', command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
        except OSError as e:
            fh.write('--- not run: %s\n' % type(e).__name__)
            raise Refusal('not-run', log=log, detail='%s: %s' % (type(e).__name__, e))
        for raw in iter(p.stdout.readline, b''):
            line, hit = redact(raw.decode('utf-8', 'replace'), pw)
            redacted = redacted or hit
            fh.write(line)
            fh.flush()
            if echo:
                echo(line)
        p.stdout.close()
        status = p.wait()
        fh.write('--- exit %d\n' % status)
    return {'ok': status == 0, 'step': 'rec', 'log': log, 'started': started, 'command': command,
            'status': status, 'password_redacted': redacted}


# --- command line -------------------------------------------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal('usage', detail=message)


def parse(argv):
    p = Parser(prog='bench.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = p.add_subparsers(dest='step')

    def board_args(s):
        s.add_argument('--via', choices=('ssh', 'adb'), default='ssh')
        s.add_argument('--serial', help="the board's adb serial; for ssh, passed to unoq-ssh.sh as UNOQ_SERIAL")
        return s

    s = sub.add_parser('venv')
    s.add_argument('--path', default=None, help='default ${XDG_CACHE_HOME:-~/.cache}/edge-efficiency-lab/venv')
    s.add_argument('--check', action='store_true', help='build nothing; check what is installed')
    for phase in ('preflight', 'postflight'):
        board_args(sub.add_parser(phase)).add_argument('--tools-dir', default=TOOLS_DIR)
    s = board_args(sub.add_parser('deploy'))
    s.add_argument('--tools-dir', default=TOOLS_DIR)
    s.add_argument('--ref', default=DEFAULT_REF)
    s.add_argument('--check', action='store_true', help='copy nothing; compare what is on the board')
    s = board_args(sub.add_parser('sudo'))
    s.add_argument('--password-env', default=PASSWORD_ENV, help='NAME of the variable; never the password')
    s.add_argument('command', nargs=argparse.REMAINDER)
    s = sub.add_parser('rec')
    s.add_argument('--log', required=True)
    s.add_argument('command', nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if not a.step:
        raise Refusal('usage', detail='name a step: venv, preflight, postflight, deploy, sudo or rec')
    if getattr(a, 'command', None) and a.command[0] == '--':
        a.command = a.command[1:]
    return a


def run(a, host):
    if a.step == 'venv':
        return venv(host, a.path or default_venv(), a.check)
    if a.step == 'rec':
        return rec(host, a.log, ' '.join(a.command), echo=lambda line: (sys.stderr.write(line), sys.stderr.flush()))
    board = Board(host, a.via, a.serial)
    if a.step in ('preflight', 'postflight'):
        return flight(board, a.step, a.tools_dir)
    if a.step == 'deploy':
        return deploy(board, ROOT, a.ref, a.tools_dir, a.check)
    return sudo(board, a.command, a.password_env)


def main(argv=None, host=None):
    try:
        result = run(parse(sys.argv[1:] if argv is None else argv), host or Host())
    except Refusal as r:
        print(json.dumps(r.payload), flush=True)
        return 2
    print(json.dumps(result), flush=True)
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
