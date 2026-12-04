"""The bench host's sleep, for the host tools that keep time or read a port through it (#100, #146).

time.monotonic() on macOS is mach_absolute_time(), which by Apple's
documentation does not advance while the host sleeps (upstream, not measured
here); on Linux it is CLOCK_MONOTONIC, which does not count a suspend either.
A tool that keeps its times by it cannot see a sleep in them. Two things are
offered here, and each tool says what it does with them:

hold() takes an idle-sleep assertion, `caffeinate -i -w PID`, on macOS: it
ends with the process it names, however that process ends. It does not hold
off a sleep the operator asks for or a closed lid, and none is taken on any
other system.

Watch holds time.monotonic() against the wall clock, which counts the sleep.
When they part by more than HOST_SLEPT_S since the last reset, the host slept
or its wall clock was set, and the tool cannot tell which.

host/cycle.py and host/capture.py load this file from beside them, as
host/concmd.py loads console.py.
"""
import os
import shutil
import subprocess
import sys
import time

HOST_SLEPT_S = 5.0  # wall clock less monotonic, since a reset, that is a sleep: a candidate, not measured


def hold(pid=None):
    """Take an idle-sleep assertion for process `pid` (this one by default), on macOS.

    Returns (the caffeinate process while it holds the assertion, else None; what was done, a dict with `held`,
    `by` and `detail`) for the tool's record. One not held is the tool's to report, not a failure here.
    """
    if sys.platform != 'darwin':
        return None, {'held': False, 'by': None, 'detail': 'not macOS: no sleep assertion is taken'}
    tool = shutil.which('caffeinate')
    if not tool:
        return None, {'held': False, 'by': None, 'detail': 'caffeinate is not on PATH'}
    argv = [tool, '-i', '-w', str(os.getpid() if pid is None else pid)]  # -w: it ends with that process
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError as e:
        return None, {'held': False, 'by': None, 'detail': '%s: %s' % (type(e).__name__, e)}
    if proc.poll() is not None:
        return None, {'held': False, 'by': ' '.join(argv), 'detail': 'caffeinate exited at once, status %s' % proc.returncode}
    return proc, {'held': True, 'by': ' '.join(argv), 'detail': None}


def release(proc):
    """End an assertion hold() took. None, for one not taken, does nothing."""
    if proc is None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


class Watch:
    """The monotonic clock held against the wall clock, from a reset: whether the host slept in between.

    `now` and `wall` are read at each call, so a stand-in clock can be given; by default time.monotonic() and
    time.time(). Only their differences are used.
    """

    def __init__(self, now=None, wall=None):
        self._now = now or (lambda: time.monotonic())
        self._wall = wall or (lambda: time.time())
        self.reset()

    def reset(self):
        self._mono0, self._wall0 = self._now(), self._wall()

    def parted(self):
        """Seconds the wall clock moved more than the monotonic clock since the reset; negative if it moved less."""
        return (self._wall() - self._wall0) - (self._now() - self._mono0)

    def slept(self):
        """The parting when it exceeds HOST_SLEPT_S either way, else None."""
        parted = self.parted()
        return parted if abs(parted) > HOST_SLEPT_S else None
