#!/usr/bin/env python3
"""Find and read the wake sketch's probe block through the UNO Q's debug port, as JSON.

    sudo python3 mcuprobe.py locate        # scan SRAM, about a minute; prints the block's address
    sudo python3 mcuprobe.py read 0x2003a1c0

Both wake sketches (`firmware/uno_q_wake`, `firmware/uno_q_wake_bridge`) keep
a block of six 32-bit words in RAM (SPEC REQ-026):

    [0] 0xEE1C0DE5  [1] layout 0x5EED0003  [2] variant: 1 the independent sketch, 2 the Bridge one
    [3] millis() at the last loop pass  [4] loop passes  [5] wake pulses started

The board reaches the STM32's SWD through its own OpenOCD (the `linuxgpiod`
adapter in `/opt/openocd`), which reads memory without halting the core. The
sketch is loaded at an address that changes from one upload to the next, so
the block is found by scanning SRAM (`0x20000000`, `0xC0000` bytes; about 54 s
on 2026-11-16) and may be read again at that address within the same boot of
the microcontroller. A scan can find a copy that is not the running one; a
candidate counts only if its tick word advances between two reads.

Each read is one OpenOCD run of separate word reads, milliseconds apart. The
tick word is read first and last, so the other words were read between those
two values of it. A read is good when the magic, layout and variant are as
above and the second tick is not below the first and no more than
`MAX_BRACKET_MS` past it. There is no reset counter: a reset is inferred only
from the clock (D39).

This reads the microcontroller's memory, not its pins, and says nothing about
the wake pulse or about power. Exit status 0 when the answer is good, 1 when
it is not; the reason is in `failure`.
"""
import argparse
import json
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OPENOCD = ('/opt/openocd/bin/openocd -d1 -s /opt/openocd/share/openocd/scripts -s /opt/openocd '
           '-f /opt/openocd/openocd_gpiod.cfg')
SRAM_BASE, SRAM_SIZE = 0x20000000, 0xC0000
MAGIC, LAYOUT = 0xEE1C0DE5, 0x5EED0003
VARIANTS = {1: 'uno_q_wake', 2: 'uno_q_wake_bridge'}
WORDS = 6
TICK = 3
MAX_BRACKET_MS = 1000
SCAN_TIMEOUT_S, READ_TIMEOUT_S = 240, 30


class ProbeFailure(Exception):
    def __init__(self, failure, detail):
        super().__init__('%s: %s' % (failure, detail))
        self.failure, self.detail = failure, detail


def boottime_ns():
    """Linux's CLOCK_BOOTTIME, which counts suspended time. Linux only."""
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def run_command(argv, timeout):
    """(exit status, stdout and stderr together). OpenOCD's `echo` goes to stderr."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, 'timed out after %s s' % timeout
    except OSError as e:
        return None, '%s: %s' % (type(e).__name__, e)
    return p.returncode, p.stdout.decode('utf-8', 'replace')


def _tail(text, n=400):
    text = (text or '').strip()
    return text[-n:]


class DebugProbe:
    """The probe block through OpenOCD. `run` and `clock` are what the tests stand in for."""

    def __init__(self, openocd=OPENOCD, run=None, clock=None):
        self.openocd = shlex.split(openocd) if isinstance(openocd, str) else list(openocd)
        self.run, self.clock = run or run_command, clock or boottime_ns

    def _openocd(self, commands, timeout):
        status, output = self.run(self.openocd + ['-c', commands], timeout)
        if status != 0:
            raise ProbeFailure('openocd-failed', 'exit %s: %s' % (status, _tail(output)))
        return output

    def scan(self):
        """Every 4-byte-aligned address in SRAM where the magic and layout words lie next to each other."""
        with tempfile.TemporaryDirectory(prefix='eel-probe-') as d:
            dump = Path(d) / 'sram.bin'
            self._openocd('init; targets stm32u5.ap0; dump_image %s 0x%08x 0x%x; shutdown'
                          % (dump, SRAM_BASE, SRAM_SIZE), SCAN_TIMEOUT_S)
            try:
                data = dump.read_bytes()
            except OSError as e:
                raise ProbeFailure('openocd-failed', 'no dump: %s' % e)
        if len(data) != SRAM_SIZE:
            raise ProbeFailure('openocd-failed', 'dump of %d bytes, expected %d' % (len(data), SRAM_SIZE))
        pattern = MAGIC.to_bytes(4, 'little') + LAYOUT.to_bytes(4, 'little')
        hits, i = [], data.find(pattern)
        while i != -1:
            if i % 4 == 0:
                hits.append(SRAM_BASE + i)
            i = data.find(pattern, i + 1)
        return hits

    def read(self, addr):
        """One reading: never raises; `ok` false with `failure` and `detail` when it is not good."""
        order = [TICK] + [w for w in range(WORDS) if w != TICK] + [TICK]
        cmd = 'init; echo "PROBE %s"; shutdown' % ' '.join('[mrw 0x%08x]' % (addr + 4 * w) for w in order)
        t0 = self.clock()
        try:
            output = self._openocd(cmd, READ_TIMEOUT_S)
            values = _parse(output, len(order))
        except ProbeFailure as e:
            t1 = self.clock()
            return {'source': 'debug', 'addr': '0x%08x' % addr, 'ok': False, 'failure': e.failure,
                    'detail': e.detail, 'boottime_ns': [t0, t1]}
        t1 = self.clock()
        words = dict(zip(order[1:-1], values[1:-1]))
        first, last = values[0], values[-1]
        reading = {'source': 'debug', 'addr': '0x%08x' % addr, 'ok': False, 'failure': None, 'detail': None,
                   'boottime_ns': [t0, t1], 'millis': [first, last], 'loops': words[4], 'fired': words[5],
                   'variant': words[2]}
        failure = check_words(words[0], words[1], words[2], first, last)
        if failure:
            reading.update(failure=failure[0], detail=failure[1])
        else:
            reading['ok'] = True
        return reading

    def locate(self):
        """The one live block's address. Raises ProbeFailure when there is none, or more than one."""
        candidates = self.scan()
        live, seen = [], []
        for addr in candidates:
            a, b = self.read(addr), self.read(addr)
            seen.append({'addr': '0x%08x' % addr, 'first': a, 'second': b})
            if a['ok'] and b['ok'] and b['millis'][0] > a['millis'][1]:
                live.append(addr)
        if len(live) == 1:
            return live[0]
        if not live:
            raise ProbeFailure('probe-not-found', 'no live block among %d candidate(s): %s'
                               % (len(candidates), json.dumps(seen)))
        raise ProbeFailure('probe-ambiguous', 'live blocks at %s' % ', '.join('0x%08x' % a for a in live))


def _parse(output, n):
    for line in (output or '').splitlines():
        line = line.strip()
        if line.startswith('PROBE '):
            fields = line.split()[1:]
            if len(fields) != n:
                raise ProbeFailure('no-reading', 'expected %d words: %r' % (n, line))
            try:
                return [int(f, 0) for f in fields]
            except ValueError:
                raise ProbeFailure('no-reading', 'not a number in %r' % line)
    raise ProbeFailure('no-reading', 'no PROBE line: %s' % _tail(output))


def check_words(magic, layout, variant, first, last):
    """None when the words make a good reading, else (failure, detail)."""
    if magic != MAGIC:
        return 'magic-mismatch', 'word 0 is 0x%08x' % magic
    if layout != LAYOUT:
        return 'layout-mismatch', 'word 1 is 0x%08x, expected 0x%08x' % (layout, LAYOUT)
    if variant not in VARIANTS:
        return 'variant-unknown', 'word 2 is %d' % variant
    if last < first:
        return 'bracket-backwards', 'tick read %d, then %d: reset or not the tick word' % (first, last)
    if last - first > MAX_BRACKET_MS:
        return 'bracket-too-wide', 'tick read %d, then %d: more than %d ms apart' % (first, last, MAX_BRACKET_MS)
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    p.add_argument('--openocd', default=OPENOCD, help='OpenOCD command line (default: the board\'s own)')
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('scan', help='list the candidate addresses')
    sub.add_parser('locate', help='scan, and keep the one candidate whose clock advances')
    r = sub.add_parser('read', help='read the block at ADDR')
    r.add_argument('addr', type=lambda s: int(s, 0))
    a = p.parse_args(argv)
    probe = DebugProbe(a.openocd)
    if a.action == 'read':
        out = probe.read(a.addr)
    else:
        try:
            if a.action == 'scan':
                out = {'ok': True, 'failure': None, 'candidates': ['0x%08x' % x for x in probe.scan()]}
            else:
                out = {'ok': True, 'failure': None, 'addr': '0x%08x' % probe.locate()}
        except ProbeFailure as e:
            out = {'ok': False, 'failure': e.failure, 'detail': e.detail}
    print(json.dumps(out), flush=True)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
