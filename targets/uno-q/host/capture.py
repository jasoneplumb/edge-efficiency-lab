#!/usr/bin/env python3
"""Continuous recorder; commands from operator stdin. No SSH during sleep.

The last record of a trace is the host's `capture_end`, whose `reason` is
`quit`, `stdin_closed` or `interrupted` (exit 0), or `recorder_lost` or
`internal_error` (exit 1, with the exception in `detail`). A trace that does
not end with one was cut short.
"""
import argparse, json, signal, threading, sys, time
import serial

def main():
    p=argparse.ArgumentParser(); p.add_argument('--port',required=True); p.add_argument('--out',required=True); a=p.parse_args()
    with serial.Serial(a.port,115200,timeout=.2) as s, open(a.out,'x',buffering=1) as f:
        stop=threading.Event(); why=[]; w=threading.Lock(); closed=[]
        def end(reason,e=None):  # the first reason given is the one recorded
            why.append((reason,e if e is None else '%s: %s'%(type(e).__name__,e))); stop.set()
        def guarded(body):  # a thread that dies for any reason ends the capture, and says why
            def run():
                try: body()
                except serial.SerialException as e: end('recorder_lost',e)
                except Exception as e: end('internal_error',e)
            return threading.Thread(target=run,daemon=True)
        def reader():
            buf=b''
            while not stop.is_set():
                b=s.read(4096)
                buf+=b
                while b'\n' in buf:
                    line,buf=buf.split(b'\n',1)
                    if not line.strip(): continue
                    try: r=json.loads(line); assert isinstance(r,dict)
                    except (ValueError,AssertionError):
                        r={'type':'parse_error','raw':line.decode(errors='replace')}
                    r['host_monotonic_ns']=time.monotonic_ns()
                    with w:  # nothing is written after capture_end, even by a reader that outlived the join below
                        if closed: return
                        f.write(json.dumps(r)+'\n')
                    if r.get('type')!='sample' and (r.get('name')!='heartbeat'):
                        print(json.dumps(r),flush=True)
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
        stop.set(); t.join(timeout=2)
        r={'type':'capture_end','reason':why[0][0],'detail':why[0][1],'host_monotonic_ns':time.monotonic_ns()}
        try:
            with w: closed.append(1); f.write(json.dumps(r)+'\n')
        finally: print(json.dumps(r),flush=True)
    return 0 if r['reason'] in ('quit','stdin_closed','interrupted') else 1
if __name__=='__main__': sys.exit(main())
