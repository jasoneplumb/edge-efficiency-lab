The Adafruit Feather RP2040 meets MicroPython and the bench's INA228 modules, 2026-12-03 about 05:08 to 05:12 UTC by
the bench host's clock (issue #125, the bench half). The account is in docs/VALIDATION.md.

The board came to the bench host in BOOTSEL (`RP2 Boot`, USB serial E0C912952D54; INFO_UF2.TXT: UF2 Bootloader
v2.0, Model: Raspberry Pi RP2, Board-ID: RPI-RP2). MicroPython ADAFRUIT_FEATHER_RP2040-20260824-v1.29.0.uf2, the
newest stable build on https://micropython.org/download/ADAFRUIT_FEATHER_RP2040/ that day, SHA-256
ce7c1d541b9b050c3c1171846f62a7925bf75cec41a07cda7cc817a67578d642, its UF2 header family 0xe48bff56 (RP2040), was
copied to the RPI-RP2 drive. The board came back as USB 239A:80F2 "Board in FS mode", serial 47543634370b5e1c.
Both INA228 modules were on the Feather's STEMMA QT connector. Nothing was wired to the UNO Q; firmware/pico2/main.py
was not copied to the board and has not run.

  identity.json         mpident.py over the raw REPL: os.uname().machine and sys.implementation._machine both
                        'Adafruit Feather RP2040 with RP2040'; release '1.29.0';
                        version 'v1.29.0 on 2026-08-24 (GNU 16.1.0 MinSizeRel)'.
  i2c-scan.json         I2C(1), SDA GP2, SCL GP3, 400 kHz: devices at 0x40 and 0x41; each read MANUFACTURER_ID
                        (0x3E) 0x5449 and DEVICE_ID (0x3F) 0x2281. Reads only; nothing was written to either.
  mpident.py            the script that read them, as run: the port found by USB serial number.
