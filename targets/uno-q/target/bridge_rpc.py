#!/usr/bin/env python3
"""One MessagePack-RPC call to the Arduino router on the UNO Q, as one JSON line.

    python3 bridge_rpc.py eel_state
    python3 bridge_rpc.py eel_arm 20000
    python3 bridge_rpc.py eel_arm_burst 20000 1

The router (`arduino-router`) listens on a Unix socket and relays calls to the
STM32 over the Bridge UART. A request is `[0, msgid, method, [params]]` and a
reply `[1, msgid, error, result]`; an unknown method is answered with an
error such as `[2, "method X not available"]` (measured on 2026-11-16, issue
#57). The board's image has no `msgpack` module, so this file carries the
subset of MessagePack it needs: nil, booleans, integers, floats, strings,
binary, arrays and maps.

A call that does not get a well-formed reply says why in `failure` and never
raises: `connect` (the socket could not be reached), `timeout`, `closed` (the
connection ended or broke before a byte came back), `truncated` (it ended or
broke part-way through the reply), `malformed`, `mismatched-id`, or `remote-error` (the
router or the sketch answered with an error). `ok` is true only for a reply
whose error is nil. Exit status 0 when `ok`, 1 otherwise.

`state()` and `arm()` speak to `firmware/uno_q_wake_bridge`, the Bridge
variant of the wake sketch. `arm()` with a burst calls `eel_arm_burst`, which
sends that many notifications when the countdown fires, in place of the
sketch's 20 (issue #98); a sketch uploaded before it answers that the method
is not available, and the arm fails. They are not the independent sketch, which has no
RPC (SPEC REQ-011). A sketch that depends on the Bridge may behave
differently while Linux is asleep.

The router keeps the methods a sketch registers in memory, per connection, so
a router that starts again has none until the sketch registers them again
(issue #78). `unregistered()` names the two answers a board gives while that
is still to come: no router socket yet, and the router's `method ... not
available`.
"""
import argparse
import json
import socket
import struct
import sys
import time

SOCK = '/var/run/arduino-router.sock'
TIMEOUT_S = 5.0
MAX_REPLY = 65536

# The probe block both sketches keep (SPEC REQ-026). eel_state returns words 1 to 5 of it and the arm state.
LAYOUT = 0x5EED0003
VARIANT_BRIDGE = 2
ARM_STATES = {0: 'idle', 1: 'counting', 2: 'firing'}
ARM_CODES = {1: 'armed', 0: 'busy', -1: 'out-of-range'}
ARM_BURST_CODES = {**ARM_CODES, -2: 'burst-out-of-range'}  # eel_arm_burst's; eel_arm never answers -2
ARM_MIN_MS, ARM_MAX_MS = 1000, 120000
BURST = 20                 # the notifications eel_arm and the D4 line send when the countdown fires
BURST_MIN, BURST_MAX = 1, 20
METHOD_NOT_AVAILABLE = 2  # the router's ErrCodeMethodNotAvailable (arduino-router v0.5.3, msgpackrouter/errors.go)


class Truncated(ValueError):
    """The bytes end inside a value: more may be on the way."""


class Malformed(ValueError):
    """The bytes are not MessagePack this decoder accepts."""


def packb(obj):
    """The MessagePack encoding of None, a bool, an int, a str or a list of those."""
    if obj is None:
        return b'\xc0'
    if obj is True:
        return b'\xc3'
    if obj is False:
        return b'\xc2'
    if isinstance(obj, int):
        if 0 <= obj < 0x80:
            return bytes([obj])
        if -32 <= obj < 0:
            return struct.pack('>b', obj)
        for lo, hi, code, fmt in ((0, 0xFF, 0xcc, '>B'), (0, 0xFFFF, 0xcd, '>H'), (0, 0xFFFFFFFF, 0xce, '>I'),
                                  (0, 0xFFFFFFFFFFFFFFFF, 0xcf, '>Q'), (-0x80, 0x7F, 0xd0, '>b'),
                                  (-0x8000, 0x7FFF, 0xd1, '>h'), (-0x80000000, 0x7FFFFFFF, 0xd2, '>i'),
                                  (-0x8000000000000000, 0x7FFFFFFFFFFFFFFF, 0xd3, '>q')):
            if lo <= obj <= hi:
                return bytes([code]) + struct.pack(fmt, obj)
        raise ValueError('integer out of range: %d' % obj)
    if isinstance(obj, str):
        b = obj.encode('utf-8')
        if len(b) < 32:
            return bytes([0xa0 | len(b)]) + b
        if len(b) <= 0xFF:
            return b'\xd9' + bytes([len(b)]) + b
        if len(b) <= 0xFFFF:
            return b'\xda' + struct.pack('>H', len(b)) + b
        raise ValueError('string too long')
    if isinstance(obj, (list, tuple)):
        if len(obj) < 16:
            head = bytes([0x90 | len(obj)])
        elif len(obj) <= 0xFFFF:
            head = b'\xdc' + struct.pack('>H', len(obj))
        else:
            raise ValueError('array too long')
        return head + b''.join(packb(x) for x in obj)
    raise TypeError('cannot encode %s' % type(obj).__name__)


def _take(buf, i, n):
    if i + n > len(buf):
        raise Truncated('needs %d bytes at offset %d, has %d' % (n, i, len(buf) - i))
    return buf[i:i + n], i + n


def _fixed(buf, i, fmt):
    raw, j = _take(buf, i, struct.calcsize(fmt))
    return struct.unpack(fmt, raw)[0], j


def _text(raw):
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as e:
        raise Malformed('string is not UTF-8: %s' % e)


_FIXED = {0xca: '>f', 0xcb: '>d', 0xcc: '>B', 0xcd: '>H', 0xce: '>I', 0xcf: '>Q',
          0xd0: '>b', 0xd1: '>h', 0xd2: '>i', 0xd3: '>q'}
_LENGTHS = {0xc4: '>B', 0xc5: '>H', 0xc6: '>I', 0xd9: '>B', 0xda: '>H', 0xdb: '>I',
            0xdc: '>H', 0xdd: '>I', 0xde: '>H', 0xdf: '>I'}


def unpack_one(buf, i=0, depth=0):
    """(value, next offset) for the one value at `buf[i:]`. Raises Truncated or Malformed."""
    if depth > 32:
        raise Malformed('nested deeper than 32')
    t, i = _fixed(buf, i, '>B')
    if t <= 0x7f:
        return t, i
    if t >= 0xe0:
        return t - 0x100, i
    if t == 0xc0:
        return None, i
    if t in (0xc2, 0xc3):
        return t == 0xc3, i
    if t in _FIXED:
        return _fixed(buf, i, _FIXED[t])
    if 0xa0 <= t <= 0xbf:
        raw, i = _take(buf, i, t & 0x1f)
        return _text(raw), i
    if 0x90 <= t <= 0x9f or 0x80 <= t <= 0x8f:
        n, kind = t & 0x0f, 'array' if t >= 0x90 else 'map'
    elif t in _LENGTHS:
        n, i = _fixed(buf, i, _LENGTHS[t])
        if t in (0xc4, 0xc5, 0xc6):
            return _take(buf, i, n)
        if t in (0xd9, 0xda, 0xdb):
            raw, i = _take(buf, i, n)
            return _text(raw), i
        kind = 'array' if t in (0xdc, 0xdd) else 'map'
    else:
        raise Malformed('unsupported type byte 0x%02x at offset %d' % (t, i - 1))
    if n > len(buf):  # every element is at least one byte: a count this large cannot be honest
        raise Truncated('%s of %d elements in %d bytes' % (kind, n, len(buf)))
    out = [] if kind == 'array' else {}
    for _ in range(n):
        v, i = unpack_one(buf, i, depth + 1)
        if kind == 'array':
            out.append(v)
            continue
        w, i = unpack_one(buf, i, depth + 1)
        try:
            out[v] = w
        except TypeError:
            raise Malformed('map key of type %s' % type(v).__name__)
    return out, i


def _connect(path, timeout):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
    except BaseException:
        s.close()
        raise
    return s


def call(method, params=(), sock=SOCK, timeout=TIMEOUT_S, msgid=1):
    """One request on a connection of its own; a dict that says what came back, never an exception."""
    params = list(params)
    out = {'method': method, 'params': params, 'ok': False, 'failure': None, 'detail': None,
           'remote_error': None, 'result': None}
    t0 = time.monotonic()
    deadline = t0 + timeout

    def fail(failure, detail):
        out.update(failure=failure, detail=detail)

    try:
        s = _connect(sock, timeout)
    except OSError as e:
        fail('connect', '%s: %s' % (type(e).__name__, e))
    else:
        with s:
            buf = b''
            try:
                s.sendall(packb([0, msgid, method, params]))
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise socket.timeout()
                    s.settimeout(left)
                    chunk = s.recv(4096)
                    if not chunk:
                        fail('truncated' if buf else 'closed',
                             'connection closed after %d bytes: %s' % (len(buf), buf.hex()))
                        break
                    buf += chunk
                    try:
                        reply, _ = unpack_one(buf)
                    except Truncated:
                        if len(buf) > MAX_REPLY:
                            fail('malformed', 'no complete reply in %d bytes' % len(buf))
                            break
                        continue
                    _judge_reply(out, reply, msgid, buf)
                    break
            except socket.timeout:
                fail('timeout', 'no complete reply in %.1f s; %d bytes: %s' % (timeout, len(buf), buf.hex()))
            except Malformed as e:
                fail('malformed', '%s; bytes: %s' % (e, buf.hex()))
            except OSError as e:  # the connection was made and then broke: as if closed, with the reason
                fail('truncated' if buf else 'closed',
                     '%s after %d bytes: %s' % (type(e).__name__, len(buf), e))
    out['elapsed_ms'] = round((time.monotonic() - t0) * 1000, 1)
    return out


def _judge_reply(out, reply, msgid, raw):
    out['raw'] = raw.hex()
    if not (isinstance(reply, list) and len(reply) == 4 and reply[0] == 1):
        out.update(failure='malformed', detail='not a reply [1, msgid, error, result]: %r' % (reply,))
    elif reply[1] != msgid:
        out.update(failure='mismatched-id', detail='reply to %r, asked %r' % (reply[1], msgid))
    elif reply[2] is not None:
        out.update(failure='remote-error', remote_error=reply[2], detail=str(reply[2]))
    else:
        out.update(ok=True, result=reply[3])


def boottime_ns():
    """Linux's CLOCK_BOOTTIME, which counts suspended time. Linux only."""
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def state(sock=SOCK, timeout=TIMEOUT_S, clock=boottime_ns):
    """A reading of the Bridge sketch's probe block over RPC, in the shape `mcuprobe.read` gives.

    The sketch answers in its loop thread, between passes (`Bridge.provide_safe`), so the
    values are one snapshot and `millis` is one value twice: no bracketing is needed.
    """
    t0 = clock()
    r = call('eel_state', (), sock, timeout)
    t1 = clock()
    reading = {'source': 'rpc', 'ok': False, 'failure': r['failure'], 'detail': r['detail'],
               'remote_error': r['remote_error'], 'boottime_ns': [t0, t1], 'rpc_ms': r['elapsed_ms']}
    if not r['ok']:
        return reading
    v = r['result']
    if not (isinstance(v, list) and len(v) == 6 and all(_is_int(x) for x in v)):
        reading.update(failure='malformed', detail='eel_state is not six integers: %r' % (v,))
    elif v[0] != LAYOUT:
        reading.update(failure='layout-mismatch', detail='layout 0x%08x, expected 0x%08x' % (v[0] & 0xFFFFFFFF, LAYOUT))
    elif v[1] != VARIANT_BRIDGE:
        reading.update(failure='variant-unknown', detail='variant %d over RPC, expected %d' % (v[1], VARIANT_BRIDGE))
    elif v[5] not in ARM_STATES:
        reading.update(failure='malformed', detail='arm state %d' % v[5])
    else:
        reading.update(ok=True, failure=None, detail=None, variant=v[1], millis=[v[2], v[2]], loops=v[3],
                       fired=v[4], arm_state=ARM_STATES[v[5]])
    return reading


def unregistered(reading):
    """Whether a failed call is what a sketch that has not registered its methods yet gets: True for no router
    socket (`connect`, the router not started) and for the router's own `method ... not available`, an error whose
    code is METHOD_NOT_AVAILABLE. Anything else, a sketch that answers wrongly included, is False (issue #78).
    """
    if reading.get('ok'):
        return False
    if reading.get('failure') == 'connect':
        return True
    e = reading.get('remote_error')
    return reading.get('failure') == 'remote-error' and isinstance(e, list) and e[:1] == [METHOD_NOT_AVAILABLE]


def arm(delay_ms, sock=SOCK, timeout=TIMEOUT_S, burst=None):
    """Ask the Bridge sketch to start its one-shot countdown. One at a time: a second is refused as `busy`.

    With `burst`, `eel_arm_burst` is called and the countdown sends that many notifications when it fires;
    without, `eel_arm`, which sends BURST. `burst` in the result is the count asked for either way.
    """
    method, params, codes = (('eel_arm', [delay_ms], ARM_CODES) if burst is None
                             else ('eel_arm_burst', [delay_ms, burst], ARM_BURST_CODES))
    r = call(method, params, sock, timeout)
    out = {'method': method, 'delay_ms': delay_ms, 'burst': BURST if burst is None else burst, 'armed': False,
           'code': None, 'meaning': None, 'failure': r['failure'], 'detail': r['detail']}
    if r['ok']:
        code = r['result']
        if _is_int(code) and code in codes:
            out.update(code=code, meaning=codes[code], armed=code == 1)
        else:
            out.update(failure='malformed', detail='%s returned %r' % (method, code))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    p.add_argument('method')
    p.add_argument('params', nargs='*', type=int, help='integer parameters')
    p.add_argument('--sock', default=SOCK, help='router socket (default %s)' % SOCK)
    p.add_argument('--timeout-s', type=float, default=TIMEOUT_S)
    a = p.parse_args(argv)
    r = call(a.method, a.params, a.sock, a.timeout_s)
    print(json.dumps(r), flush=True)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
