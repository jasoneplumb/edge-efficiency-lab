#!/usr/bin/env python3
"""rpc.py METHOD [INT...]: one MessagePack-RPC request to the Arduino router's Unix socket; prints one JSON line.

A scratch client for issue #57 with a hand-written MessagePack subset (the board has no msgpack module):
requests are [0, msgid, method, [ints]]; replies are [1, msgid, error, result].
"""
import json, socket, struct, sys, time
SOCK = '/var/run/arduino-router.sock'

def enc_int(n):
    if 0 <= n < 128: return bytes([n])
    return b'\xce' + struct.pack('>I', n)

def enc(method, params, msgid=1):
    m = method.encode(); assert len(m) < 32 and len(params) < 16
    return bytes([0x94, 0x00]) + enc_int(msgid) + bytes([0xa0 | len(m)]) + m + bytes([0x90 | len(params)]) + b''.join(enc_int(p) for p in params)

def dec(b, i=0):
    t = b[i]
    if t < 0x80: return t, i + 1
    if 0x90 <= t <= 0x9f:
        out = []; i += 1
        for _ in range(t & 15):
            v, i = dec(b, i); out.append(v)
        return out, i
    if 0xa0 <= t <= 0xbf:
        n = t & 31; return b[i+1:i+1+n].decode(errors='replace'), i + 1 + n
    if t == 0xc0: return None, i + 1
    if t == 0xc2: return False, i + 1
    if t == 0xc3: return True, i + 1
    if t == 0xcc: return b[i+1], i + 2
    if t == 0xcd: return struct.unpack('>H', b[i+1:i+3])[0], i + 3
    if t == 0xce: return struct.unpack('>I', b[i+1:i+5])[0], i + 5
    if t == 0xd0: return struct.unpack('>b', b[i+1:i+2])[0], i + 2
    if t == 0xd9: n = b[i+1]; return b[i+2:i+2+n].decode(errors='replace'), i + 2 + n
    if t == 0xdc:
        n = struct.unpack('>H', b[i+1:i+3])[0]; out = []; i += 3
        for _ in range(n):
            v, i = dec(b, i); out.append(v)
        return out, i
    if t >= 0xe0: return t - 256, i + 1
    raise ValueError('unsupported msgpack type 0x%02x' % t)

def call(method, params, timeout=5.0):
    t0 = time.monotonic()
    out = {'method': method, 'params': params, 'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)}
    try:
        s = socket.socket(socket.AF_UNIX); s.settimeout(timeout); s.connect(SOCK); s.sendall(enc(method, params))
        buf = b''
        while True:
            chunk = s.recv(4096)
            if not chunk: raise ConnectionError('closed')
            buf += chunk
            try: reply, _ = dec(buf); break
            except (IndexError, struct.error): continue
        out.update(ok=reply[2] is None, error=reply[2], result=reply[3], raw=buf.hex())
    except Exception as e:
        out.update(ok=False, error='%s: %s' % (type(e).__name__, e), result=None)
    out['elapsed_ms'] = round((time.monotonic() - t0) * 1000, 1)
    return out

if __name__ == '__main__':
    print(json.dumps(call(sys.argv[1], [int(x) for x in sys.argv[2:]])))
