"""cbus.py set <mask-of-asserted-lines 0..15> | release | pulse <n> <ms>: drive the BugHopper's CBUS open-drain outputs.
CBUSn high turns its MOSFET on and pulls the target's line low. Scratch tool (#77)."""
import usb.core, sys, time
d = usb.core.find(idVendor=0x0403, serial_number='DP040T7C')
def bitmode(mask, mode): d.ctrl_transfer(0x40, 0x0B, (mode << 8) | mask, 1, None, timeout=1000)
def drive(asserted): bitmode(0xF0 | (asserted & 0x0F), 0x20)   # all four outputs; low nibble = level
def read(): return bytes(d.ctrl_transfer(0xC0, 0x0C, 0, 1, 1, timeout=1000))[0]
c = sys.argv[1]
if c == 'set': drive(int(sys.argv[2], 0)); print('pins', hex(read()))
elif c == 'release': drive(0); print('pins', hex(read()))
elif c == 'pulse':
    n, ms = int(sys.argv[2]), int(sys.argv[3]); drive(0); time.sleep(0.2); drive(1 << n); t = time.time(); time.sleep(ms / 1000); drive(0); print('pulsed CBUS%d %.0f ms' % (n, (time.time() - t) * 1000), 'pins', hex(read()))
