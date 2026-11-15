#!/usr/bin/env python3
"""Continuous recorder; commands from operator stdin. No SSH during sleep."""
import argparse, json, threading, sys, time
import serial

def main():
    p=argparse.ArgumentParser(); p.add_argument('--port',required=True); p.add_argument('--out',required=True); a=p.parse_args()
    with serial.Serial(a.port,115200,timeout=.2) as s, open(a.out,'x',buffering=1) as f:
        stop=threading.Event()
        def reader():
            buf=b''
            while not stop.is_set():
                try: b=s.read(4096)
                except serial.SerialException as e: print(e,file=sys.stderr); stop.set(); break
                buf+=b
                while b'\n' in buf:
                    line,buf=buf.split(b'\n',1)
                    if not line.strip(): continue
                    try: r=json.loads(line); assert isinstance(r,dict)
                    except (ValueError,AssertionError):
                        r={'type':'parse_error','raw':line.decode(errors='replace')}
                    r['host_monotonic_ns']=time.monotonic_ns(); f.write(json.dumps(r)+'\n')
                    if r.get('type')!='sample' and (r.get('name')!='heartbeat'):
                        print(json.dumps(r),flush=True)
        t=threading.Thread(target=reader,daemon=True); t.start()
        print('Commands: MARK label | ARM_PICO 20000 | ARM_MCU | quit',file=sys.stderr)
        try:
            for line in sys.stdin:
                cmd=line.strip()
                if stop.is_set() or cmd=='quit': break
                if cmd: s.write((cmd+'\n').encode()); s.flush()
        except KeyboardInterrupt: pass
        finally: stop.set(); t.join(timeout=2)
if __name__=='__main__': main()
