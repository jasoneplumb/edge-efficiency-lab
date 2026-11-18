import usb.core, usb.util, sys
d = usb.core.find(idVendor=0x0403, serial_number='DP040T7C')
if d is None: print('not found'); sys.exit(1)
print('found', hex(d.idVendor), hex(d.idProduct), d.product, d.serial_number)
# FTDI SIO_READ_EEPROM: bmRequestType 0xC0, bRequest 0x90, wIndex = word address
words = []
for i in range(0x40):
    r = d.ctrl_transfer(0xC0, 0x90, 0, i, 2, timeout=1000)
    words.append(bytes(r))
ee = b''.join(words)
print('eeprom', ee[:0x30].hex())
names = {0:'TRISTATE',1:'RXLED',2:'TXLED',3:'TXRXLED',4:'PWREN',5:'SLEEP',6:'DRIVE_0',7:'DRIVE_1',8:'IOMODE',9:'TXDEN',10:'CLK24',11:'CLK12',12:'CLK6',13:'BCD_CHARGER',14:'BCD_CHARGER#',15:'I2C_TXE',16:'I2C_RXF',17:'VBUS_SENSE',18:'BITBANG_WR',19:'BITBANG_RD',20:'TIMESTAMP',21:'KEEP_AWAKE#'}
for i in range(4): print('CBUS%d function: %s (0x%02x)' % (i, names.get(ee[0x1A+i], '?'), ee[0x1A+i]))
