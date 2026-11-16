#!/usr/bin/env python3
"""Continuous recorder; commands from operator stdin. No SSH during sleep.

The last record of a trace is the host's `capture_end`, whose `reason` is
`quit`, `stdin_closed` or `interrupted` (exit 0), or `recorder_lost` or
`internal_error` (exit 1, with the exception in `detail`). A trace that does
not end with one was cut short.

When the operator ends the capture, the port is read until a read that began
after the ending comes back empty, or for DRAIN_S, whichever is first, so a
record the recorder had already sent is kept. A lost recorder is not drained:
nothing more is read. On every ending, the bytes received after the last
newline are written as one `parse_error` marked `cut` before `capture_end`.

A capture that cannot begin is refused: one JSON object with an `error` field
on stdout, exit 2, no trace written and no `capture_end` (issue #24). `error`
is `port-unavailable`, `trace-exists` or `trace-unwritable`.
"""
import argparse, json, signal, threading, sys, time
import serial

OPERATOR=('quit','stdin_closed','interrupted')
DRAIN_S=1.0  # a recorder that streams samples is never quiet, so this is what ends the drain; a candidate, not measured

def refuse(error,e,**why):  # nothing was captured and nothing written
    print(json.dumps({'error':error,**why,'detail':'%s: %s'%(type(e).__name__,e)}),flush=True); return 2

def main():
    p=argparse.ArgumentParser(); p.add_argument('--port',required=True); p.add_argument('--out',required=True); a=p.parse_args()
    try: s=serial.Serial(a.port,115200,timeout=.2)
    except serial.SerialException as e: return refuse('port-unavailable',e,port=a.port)
    try: f=open(a.out,'x',buffering=1)
    except OSError as e:
        s.close(); return refuse('trace-exists' if isinstance(e,FileExistsError) else 'trace-unwritable',e,out=a.out)
    with s, f:
        stop=threading.Event(); why=[]; w=threading.Lock(); closed=[]
        def end(reason,e=None):  # the first reason given is the one recorded
            why.append((reason,e if e is None else '%s: %s'%(type(e).__name__,e))); stop.set()
        def guarded(body):  # a thread that dies for any reason ends the capture, and says why
            def run():
                try: body()
                except serial.SerialException as e: end('recorder_lost',e)
                except Exception as e: end('internal_error',e)
            return threading.Thread(target=run,daemon=True)
        def put(line,whole=True):  # False once capture_end is written
            try: r=json.loads(line); assert whole and isinstance(r,dict)
            except (ValueError,AssertionError,RecursionError):  # RecursionError: a deeply nested line on Python 3.9 and 3.11; 3.12+ raises ValueError (issue #42)
                r={'type':'parse_error','raw':line.decode(errors='replace')}
                if not whole: r['cut']=True  # the ending cut it: before an operator's capture_end the analyzer does not count it (issue #39)
            r['host_monotonic_ns']=time.monotonic_ns()
            with w:  # nothing is written after capture_end, even by a reader that outlived the join below
                if closed: return False
                f.write(json.dumps(r)+'\n')
            if r.get('type')!='sample' and (r.get('name')!='heartbeat'):
                print(json.dumps(r),flush=True)
            return True
        def cut(buf):  # No newline came: the host cannot tell a whole record from the first part of a longer one.
            if buf.strip(): put(buf,whole=False)
        def reader():
            buf=b=b''; until=None  # until: set once the operator has ended the capture, and when its drain gives up
            while True:
                if until and (not b or time.monotonic()>=until): break
                if stop.is_set():
                    if why[0][0] not in OPERATOR: break  # not drained: nothing more is read, and what was is kept
                    until=until or time.monotonic()+DRAIN_S
                try: b=s.read(4096)
                except Exception: cut(buf); raise  # the port's last bytes, written before the failure ends the capture
                buf+=b
                while b'\n' in buf:
                    line,buf=buf.split(b'\n',1)
                    if line.strip() and not put(line): return
            cut(buf)
        def commands():
            # Unbuffered: a daemon thread blocked in a buffered read holds a lock the interpreter needs at exit.
            for raw in iter(sys.stdin.buffer.raw.readline,b''):
                cmd=raw.decode(errors='replace').strip()
                if stop.is_set(): return
                if cmd=='quit': return end('quit')
                if cmd: s.write((cmd+'\n').encode()); s.flush()
            end('stdin_closed')
        # Ctrl-C is a reason, not a KeyboardInterrupt, so one that arrives while the capture is ending cannot cost the
        # trace its last record. The handler only appends: setting an Event from a handler can deadlock the waiting thread.
        signal.signal(signal.SIGINT,lambda *_: why.append(('interrupted',None)))
        t=guarded(reader); t.start()
        print('Commands: MARK label | ARM_PICO 20000 | ARM_MCU | quit',file=sys.stderr)
        # The main thread waits on `stop`, not on stdin, so a lost recorder ends the capture without a keypress.
        guarded(commands).start()
        while not why: stop.wait(.2)
        stop.set(); t.join(timeout=DRAIN_S+1)  # the drain, and a read that began just before it gave up
        r={'type':'capture_end','reason':why[0][0],'detail':why[0][1],'host_monotonic_ns':time.monotonic_ns()}
        try:
            with w: closed.append(1); f.write(json.dumps(r)+'\n')
        finally: print(json.dumps(r),flush=True)
    return 0 if r['reason'] in OPERATOR else 1
if __name__=='__main__': sys.exit(main())
