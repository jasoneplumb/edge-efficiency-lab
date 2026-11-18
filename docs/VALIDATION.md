# Validation report: 2026-11-15

Inception, and the import of the first experiment the same day (issue #1). This records what was checked, how, and what was not.

- Power, voltage, current or energy measurement: **NOT PERFORMED**. No fixture has been built.
- Suspend, wake or microcontroller continuity on a UNO Q: **NOT PERFORMED**. No board has been tested.
- The UNO Q Power Lab archive, revision 0.1 (2026-11-14), states of itself: "No physical tests were performed in creating this package. The code is a first-pass implementation". It also states that the STM32 firmware build and upload and the Pico firmware's execution have not been tested on hardware, and that it includes no power or wake measurements. Importing it changes none of that.

## The import, `targets/uno-q/`

`uno-q-power-lab.zip`, 10 files, 42438 bytes unpacked. Python 3.15.2 on macOS.

- Archive SHA-256 before unpacking: `e246a32bec5be157dbd0904a567fdcca042b219fcf9a79a41c41abcc8a6d27ae`, **MATCHES** the value in issue #1.
- Byte identity: the SHA-256 of each of the 10 blobs in the import commit equals that of the corresponding archive file: **PASS**. `targets/uno-q/PROCEDURE.md` is compared with the archive's `README.md`; the other nine keep their paths. All ten are mode 100644, as in the archive.
- The archive was unpacked to a new scratch directory outside the repository and every file was read before anything in it was run. Python ran against it with `-I`.
- `npx markdownlint-cli2` with `targets/uno-q/PROCEDURE.md` in scope: **PASS**, 18 files, 0 issues. No exclusion was added to `.markdownlint-cli2.jsonc`.

## The imported code, re-run from the repository tree

- `python3 targets/uno-q/tests/test_analysis.py`: **PASS**, 3 tests (`test_energy`, `test_gap`, `test_events`). They are synthetic and cover a constant load, one dropped sample, and wake and boot edge counts. They need no board and no pyserial.
- `host/analyze.py`, `host/capture.py`, `target/suspend.py` and `firmware/pico2/main.py` parse as Python (`ast.parse`): **PASS**, 4 of 4. For the MicroPython file this checks syntax only; it imports `machine` and cannot run on a host.
- `host/capture.py` and `target/suspend.py`: **NOT RUN**. One needs a serial port, the other a Linux target and root.
- `firmware/uno_q_wake/uno_q_wake.ino`: **NOT COMPILED**. No Arduino core for the UNO Q was used.
- `firmware/pico2/main.py`: **NOT RUN** on a Pico 2.
- Register constants: the procedure's `ADC_CONFIG = 0x3B40` and the firmware's `(3 << 12) | (5 << 9) | (5 << 6)` are the same number. Both are checked against the INA228 datasheet below (issue #6).
- Defect, reproduced again from the tree: one `parse_error` record anywhere in a trace makes `valid_energy` false for every window. 301 clean synthetic samples, window 1 s to 2 s, gave `valid_energy = True`, `error_records = 0`; the same samples plus one such record gave `valid_energy = False`, `error_records = 1` (issue #3). Not fixed here; fixed later the same day, under "The analyzer's placement of parse errors" below.
- Defect, found by reading and **not reproduced**: after a serial failure the recorder stops writing but keeps waiting for operator input (issue #4). Not fixed here. (Reproduced and fixed later the same day; see "The recorder's lost serial port" below.)
- The wiring CSV against the SVG and the procedure, and the facts the procedure cites about the UNO Q, the INA228, the Linux device tree and the Arduino tooling: read and recorded under "Cited facts against their sources" below (issue #6). The SVG and CSV are still as received.
- The procedure's eight external links: all returned HTTP 200 on 2026-11-15. Six were read; the two that were only fetched are named below.

## Cited facts against their sources (issue #6)

Read on 2026-11-15. Nothing here is a measurement: every row is what a published document says, which makes it a **candidate** for this bench, not a fact about the board on it. "CONFIRMED" below means only that the source, as fetched, says what the procedure says it does. No file under `targets/uno-q/` was changed.

Each source was fetched with `curl` to a new scratch directory outside the repository. PDFs were read with `pdftotext -layout` (poppler) and, for drawings, by rendering the page with `pdftoppm` and reading the image. A net or pin read from a rendered drawing is marked *(drawing)*: it was read by eye from the image, not extracted as text, and is the least certain kind of reading here.

### Sources as fetched

| # | Source | Revision the document states | SHA-256 of the bytes fetched |
| --- | --- | --- | --- |
| S1 | Arduino, "UNO Q Power Specifications", <https://docs.arduino.cc/tutorials/uno-q/power-specification/> | No revision on the page. Its page data gives the last source commit as 2026-09-25T13:16:24+02:00 | `1d92570573fb3e847591da9bedcbe607b5a2e49c15b43e7345c5d5266ae3ad85` (page data JSON) |
| S2 | Arduino, UNO Q full pinout, <https://docs.arduino.cc/resources/pinouts/ABX00162-full-pinout.pdf> | "SKU code: ABX00162-ABX00173", "Last update: 17 Feb, 2026", 4 pages | `c4cd57bf718939eb2659b7e4ce5523c070c2a9f85c06009ad56964286fc81153` |
| S3 | Arduino, UNO Q schematics, <https://docs.arduino.cc/resources/schematics/ABX00162-schematics.pdf> | 49 pages; "Version:" is blank on every sheet. PDF title `IMOLA_DVTC_WNC_BB_20250930`, PDF modification date 2026-11-03. **Two schematic sets in one file**, see below | `73cd3df385fb97083a5b652fa566e4adcdd0da9d85c59af386e94168725a8fb3` |
| S4 | TI, INA228 datasheet, <https://www.ti.com/lit/ds/symlink/ina228.pdf> | "SLYS021A – JANUARY 2021 – REVISED MAY 2022", 48 pages | `a138d39eeee04f8388426fed204c2f4012e75d36e95b60b0751ef003cd277447` |
| S5 | Linux, `arch/arm64/boot/dts/qcom/qrb2210-arduino-imola.dts` at commit `146cc263e457ff6055fe7829e4f4f4b0b5d5dd86`, from linux.googlesource.com (the URL in the procedure, with `?format=TEXT`) | The commit hash is the revision. 565 lines, "Copyright (c) 2025, Arduino SRL" | `8fbb9b17821efade3dabc79465b5dbc21c20b2a9b04b79d50c874b5a9b3ebcca` (base64 as served) |
| S6 | Arduino forum topic 1447600 (the URL in the procedure, with `.json`) | Created 2026-06-08, 8 posts; post 3 is by a user titled "Arduino Team", dated 2026-06-11, unedited | `29a7dc56b5cfbe926411d626575f647558a10718327219c0d3af71176700cf3e` |
| S7 | `arduino/ArduinoCore-zephyr`, `boards.txt`, `platform.txt`, `README.md`, `loader/main.c` and the UNO Q variant overlay, from raw.githubusercontent.com | Commit `0e2f265190d9fc4166a467215129e1ea29e3f1dd`, the head of `main` when read (committed 2026-11-03). **Not cited by the procedure**; read because the procedure names no source for its tooling facts | `066f80cafbea6fc2bf389bd1b7ef8a566f721f5b800649dfdca18a8e48bda00a` (`boards.txt`) |
| S8 | Raspberry Pi, "Raspberry Pi Pico Pinout, for Raspberry Pi Pico 1 and Raspberry Pi Pico 2", <https://datasheets.raspberrypi.com/pico/Pico-2-Pinout.pdf> | No revision; PDF created 2024-08-08. **Not cited by the procedure**; read for the CSV's physical pin numbers | `096c585ec87c0fe1473ffb110fdccd39ca5ca508f08bf26f842d99fdbc365c45` |

Fetched but **not read**: <https://docs.kernel.org/admin-guide/pm/sleep-states.html> and <https://micropython.org/download/RPI_PICO2/> (procedure references 7 and 8). Both returned HTTP 200. Issue #6 lists no fact to check against either.

The schematic file S3 holds two complete sets, both with "ID: ABX00162" in the title block:

- **Set A**: PDF pages 1 to 24, numbered "Sheet 2 of 25" to "Sheet 25 of 25", dated 30/09/2025. Its "IO" sheet is PDF page 20, the page the procedure cites.
- **Set B**: PDF pages 25 to 48, numbered "Sheet 1 of 24" to "Sheet 24 of 24", dated 01/10/2025. Its "IO" sheet is PDF page 44.

The file does not say which set describes which board. The two sets agree on everything read here except the net on the 5 V header pin, below.

### Arduino UNO Q

| Fact in the procedure | What the source says | Result |
| --- | --- | --- |
| The JANALOG 5 V pin is a power input | S1, "Input Power" table: "5 V Pin \| 5 V \| ≥ 3 A \| JANALOG", and: "A regulated external 5 V DC source can also be used to supply power to the board via the 5 V pin on the JANALOG header." | CONFIRMED by S1. **S2 disagrees in its labelling**: the same header pin is drawn "+5V" with the "OUT" tag, which its legend defines as "Power Output"; only "VIN" carries "IN" ("+7-24 VDC") |
| "USB-C VBUS and the 5 V pin are connected power paths" | S1: "JANALOG (A3) provides PWR_3P3V (3.3 V) and also carries 5V_USB_VBUS (5 V) as a power pin", and "5V_USB_VBUS (5 V) on these headers is a pass-through 5 V bus from the input path and the VBUS back-drive switch." S3 *(drawing)*: connector JUSB1's four VBUS pins are on net `5V_USB_VBUS` in both sets. JANALOG1 pin 5 is on **`5V_SYS` in set A** (PDF page 20) and on **`5V_USB_VBUS` in set B** (PDF page 44). On both "DC / DC" sheets (PDF pages 22 and 46), D2801 (SX34) runs from `5V_USB_VBUS` to `5V_SYS`, D2803 (SX34) from `5V_BUCK_OUT` to `5V_SYS`, and Q2801 (PJA3413) sits between `5V_SYS` and `USB_VBUS_IN` | **CANDIDATE, sources disagree.** Connected in both sets, but not in the same way: in set B the pin is the USB-C VBUS net itself, upstream of a Schottky diode; in set A it is the system bus downstream of that diode. Which the board on the bench is has to be measured (#18) |
| JCTL is a 1.8 V domain with a 2.1 V absolute maximum | S1, "Pin-Level Power Tolerances" table: "Processor I/O - JMEDIA, JMISC, JCTL \| 1.8 V \| 2.1 V", and: "Use only 1.8 V logic on these pins, with an absolute maximum of 2.1 V at the pin." S2: "WARNING JCTL pins are 1.8V logic only" | CONFIRMED |
| VOL_DOWN on JCTL is GPIO36 | S2, JCTL block: "VOL_DOWN" beside "GPIO_36" (and "VOL_UP" beside "GPIO_96"). S3 *(drawing)*, "QRB2210 - GPIO" sheet (PDF page 9): `VOLUME_DOWN_N` through R1321 (0 Ω) to `VOLUME_DOWN_R` at ball AD2, "GPIO_36"; `VOLUME_UP_N` at ball AH30, "GPIO_96" | CONFIRMED |
| Which physical JCTL pin VOL_DOWN is, in mating orientation | S3 *(drawing)*, both IO sheets: JCTL1 is "M 2.54 2x5", part "P302V-2X5-ST2-RT". Pin 1 GND, **pin 3 `VOLUME_DOWN_N`**, pin 5 `VOLUME_UP_N`, pin 7 GND, pin 9 `VREG_L15A_1P8V`; pin 2 `FORCED_USB_BOOT_N`, pin 4 `SOC_UART_TX_SE4`, pin 6 `SOC_UART_RX_SE4`, pin 8 `PM_RESIN_N`, pin 10 `VBUS_POWER_SWITCH_DISABLE_N`. S2 draws the same ten signals in the same adjacency (VOL_DOWN opposite SOC_SE4_TX, between VOL_UP and a GND) but prints no pin numbers for JCTL | **CANDIDATE: schematic pin 3.** Neither document marks pin 1 on the physical header in a way this reading could tie to the board. **OPEN for the operator**: identify the pin on the board in mating orientation with a DMM (ground on pins 1 and 7, 1.8 V on pin 9 with the board awake) before anything is connected. Not done here and cannot be |
| D2, D3, D4, D5 are PB3, PB0, PA12, PA11 | S2: "D2 \| PB3", "~D3 \| PB0", "D4 \| PA12", "~D5 \| PA11". S3 *(drawing)*, JDIGITAL1: pin 3 `MCU_JTAG_SWO_PB3`, pin 4 `MCU_PB0`, pin 5 `MCU_PA12`, pin 6 `MCU_PA11`. S7, variant overlay `digital-pin-gpios`: "D2 - PB3", "D3 - PB0", "D4 - PA12", "D5 - PA11" | CONFIRMED by three sources |
| D2 to D5 are 3.3 V | S1: "Maker I/O - JDIGITAL, JANALOG \| 3.3 V \| 3.6 V" and "MCU banks (JDIGITAL, JANALOG, QWIIC, JSPI) operate at 3.3 V". S2: "WARNING All MCU GPIOs are 3.3 V logic and 5 V tolerant, except A0 and A1 (not 5 V tolerant)." | CONFIRMED |

Found while reading, not asked for by the procedure, and all **candidates**:

- **A link from the wake line to the PMIC's reset input.** S3 *(drawing)*, "PM4125 - HK" sheet, both sets (PDF pages 3 and 27): `VOLUME_DOWN_N` connects through R708 (0 Ω) to the PM4125 `RESIN_N` pin (N9), annotated "Used for generating a stage 2 and/or stage 3 reset"; the same pin goes to `PM_RESIN_N`, JCTL pin 8. R708 is drawn with a red stroke through it in both sets. The file has no legend for that mark; the usual meaning is "not fitted", and that is an assumption. The IO sheet of set A carries the note "RESIN_N not defind" (sic) over JCTL. If R708 were fitted, pulling VOL_DOWN low would also assert the PMIC's reset input. To be ruled out on the board before Q1 is connected (#18).
- **The pad's bias.** S5 configures `gpio36` and `gpio96` with `bias-pull-up` and `output-disable`. No pull-up on `VOLUME_DOWN_N` was found on the three S3 sheets read (GPIO, HK, IO), where the net has only an ESD diode (D26001) and a test point; a text search of all 49 pages finds the net name on those three sheets of each set only, and its off-sheet references name no others. So the procedure's "the board's own input bias should hold it high" rests, as far as these sources go, on the pad's internal pull-up as the kernel configures it. Whether that bias holds in suspend is exactly what the procedure says is unverified.
- **Neighbours of the wake pin.** By S2 and S3 the pins beside and opposite VOL_DOWN are a ground, VOL_UP (the other wake-capable key) and the SoC's debug UART TX. The procedure's warning names "power/reset/USB boot pins"; those are on the same ten-pin header (pins 9, 8, 2 and 10) but not adjacent to pin 3.
- **The microcontroller is reset when Linux reboots or shuts down, per Arduino.** S6, post 3 ("Arduino Team"): "Is the MCU reset when the MPU reboots?" "Yes."; on shutdown: "Yes, in that it will reset the STM32U585."; on whether the MCU clock or power is affected by Linux suspend: "Not that I am aware of." This agrees with the procedure's "Do not assume a Linux shutdown preserves MCU execution" and leaves the suspend question to measurement (#12).
- **Supply limits.** S1's "Recommended Operating Conditions" give the USB-C input `VBUS_USBC` as 4.5 V minimum, 5.0 V typical, 5.5 V maximum. It gives no separate figure for the 5 V header pin. The procedure's 4.75 V at the board is its own "conservative test criterion", not a figure from S1.

### Linux device tree

S5, at commit `146cc263`, quoted in full for the node (the source's tabs are shown as spaces):

```dts
gpio-keys {
    compatible = "gpio-keys";
    label = "gpio-keys";
    pinctrl-0 = <&key_volp_n>, <&key_vold_n>;
    pinctrl-names = "default";

    key-volume-up {
        label = "Volume Up";
        linux,code = <KEY_VOLUMEUP>;
        gpios = <&tlmm 96 GPIO_ACTIVE_LOW>;
        debounce-interval = <15>;
        linux,can-disable;
        wakeup-source;
    };

    key-volume-down {
        label = "Volume Down";
        linux,code = <KEY_VOLUMEDOWN>;
        gpios = <&tlmm 36 GPIO_ACTIVE_LOW>;
        debounce-interval = <15>;
        linux,can-disable;
        wakeup-source;
    };
};
```

- GPIO36 and GPIO96 are declared active-low `gpio-keys` with `wakeup-source`: **CONFIRMED** for this commit.
- Also there: `debounce-interval = <15>` (milliseconds in the gpio-keys binding; the binding was not read here), against which the procedure's 200 ms pulse is long, and `linux,can-disable`.
- Whether the image installed on the board matches is **NOT READ here**. It is measured on the board (#10).

### TI INA228, SLYS021A

All from S4. The procedure cites tables 7-5, 7-6, 7-9, 7-10 and 7-16; the two identity registers are in tables 7-23 and 7-24, which it does not cite.

| Fact | What SLYS021A says | Result |
| --- | --- | --- |
| `CONFIG = 0x0010` selects ±40.96 mV | Table 7-5, bit 4 ADCRANGE: "Shunt full scale range selection across IN+ and IN–. 0h = ±163.84 mV 1h = ± 40.96 mV". `0x0010` sets bit 4 and nothing else; bits 3-0 are "Reserved. Always reads 0", so the firmware's read-back comparison with `0x0010` is consistent | CONFIRMED |
| `ADC_CONFIG = 0x3B40` is triggered bus and shunt, 1052 µs each, no averaging | Table 7-6. `0x3B40` is MODE (15-12) = 3h, "Triggered shunt voltage and bus voltage, single shot"; VBUSCT (11-9) = 5h, "1052 µs"; VSHCT (8-6) = 5h, "1052 µs"; VTCT (5-3) = 0h, "50 µs", which applies to the temperature conversion mode 3h does not make; AVG (2-0) = 0h, "1" | CONFIRMED |
| Shunt LSB 78.125 nV in that range | Table 7-9, VSHUNT bits 23-4: "Two's complement value. Conversion factor: 312.5 nV/LSB when ADCRANGE = 0, 78.125 nV/LSB when ADCRANGE = 1"; bits 3-0 reserved | CONFIRMED, and with it the firmware's `>> 4` and 20-bit sign extension |
| Bus LSB 195.3125 µV | Table 7-10, VBUS bits 23-4: "Bus voltage output. Two's complement value, however always positive. Conversion factor: 195.3125 µV/LSB" | CONFIRMED |
| Conversion-ready is bit 1 of `DIAG_ALRT` (0x0B) | Table 7-3: "Bh DIAG_ALRT". Table 7-16, bit 1 CNVRF: "This bit is set to 1 if the conversion is completed." | CONFIRMED |
| Manufacturer ID `0x5449` | Table 7-3: "3Eh MANUFACTURER_ID". Table 7-23, bits 15-0 MANFID, reset "5449h": "Reads back TI in ASCII." | CONFIRMED |
| Device ID `0x228` | Table 7-3: "3Fh DEVICE_ID". Table 7-24: bits 15-4 DIEID, reset "228h"; bits 3-0 REV_ID, reset "1h". The firmware compares `>> 4` with `0x228`, which ignores REV_ID | CONFIRMED |

Read alongside, because the firmware depends on them:

- The firmware reads `DIAG_ALRT` before each trigger "to clear stale conversion-ready indication". Section 7.3.4 of S4, "High-Precision Delta-Sigma ADC": "The Conversion Ready flag (CNVRF) clears under these conditions: Writing to the ADC_CONFIG register (except for selecting shutdown mode); or Reading the DIAG_ALRT Register". Consistent. Table 7-16 words it more narrowly ("When ALATCH =1 this bit is cleared by reading this register or starting a new triggered conversion"); the firmware leaves ALATCH at its reset value of 0, and either reading makes the trigger write clear the flag.
- The same paragraph: "In triggered mode, the accumulation registers (ENERGY and CHARGE) are invalid, as the device does not keep track of elapsed time." Consistent with the procedure's statement that on-chip energy accumulation is not used.
- `wr(0x00, 0x8000)` is RST, table 7-5 bit 15: "generates a system reset that is the same as power-on reset". `wr(0x01, 0x0000)` is MODE 0h, "Shutdown".
- Address `0x40`: table 7-2, A1 = GND and A0 = GND give "1000000". It is the default only if the module straps both to ground.
- Supply: "VS Operating supply range 2.7 5.5 V", so 3.3 V logic power from the Pico is inside the range.
- Arithmetic only, from the figures above: 2^19 × 78.125 nV = 40.96 mV, so the firmware's saturation threshold of 524000 codes is 40.94 mV, just inside full scale; 3 A in 10 mΩ is 30 mV, inside ±40.96 mV; 3 A in 100 mΩ is 300 mV, outside both ranges.

### Arduino tooling

The procedure names no source for these. S7 is the core's own repository, read at the commit above; S6 is a forum post by a user titled "Arduino Team".

| Fact | What the source says | Result |
| --- | --- | --- |
| The FQBN `arduino:zephyr:unoq` | S7 `boards.txt`: the board ID is `unoq` ("unoq.name=Arduino UNO Q"). S7 `README.md`: "Arduino App Lab expects a hardcoded FQBN (`arduino:zephyr:unoq` for the UNO Q)" and an example "arduino-cli burn-bootloader -b arduino:zephyr:unoq -P jlink". S6: "arduino-cli compile --board-options wait_linux_boot:no --fqbn arduino:zephyr:unoq --upload" | CONFIRMED as the published name. The package index that defines the `arduino:zephyr` part for an installed core was **not read** |
| The board option `wait_linux_boot:no` | S7 `boards.txt`: "menu.wait_linux_boot=Startup mode"; "unoq.menu.wait_linux_boot.yes=Wait for Linux", "unoq.menu.wait_linux_boot.no=Immediate", "unoq.menu.wait_linux_boot.no.build.boot_mode=immediate", "unoq.menu.wait_linux_boot.app=Wait for App" | CONFIRMED |
| Immediate startup starts the sketch without Linux | S6: "Immediate (machine ID no): The sketch execution proceeds immediately on power on." S7 `platform.txt`: "build.zsk_args.startup-mode-immediate=-immediate", passed to `zephyr-sketch-tool`. S7 `loader/main.c`: the block that waits on the `mpu_booted` GPIO ("Start the bootanimation while waiting for the MPU to boot") runs only `if ((!sketch_valid) \|\| !(sketch_hdr->flags & SKETCH_FLAG_IMMEDIATE))` | CONFIRMED in the source at that commit. **CANDIDATE for the board**: the core release installed, and whether the heartbeat starts before Linux has booted, are measured in #9. The default is `build.boot_mode=wait` |

### The wiring: CSV, SVG and procedure, row by row

`hardware/connections.csv` has 18 rows and is named as authoritative. Each was compared with `hardware/wiring.svg` (its text labels and the endpoints of its drawn paths), with section 3 of the procedure, and with the pin numbers in the two firmware files. Pico physical pin numbers were compared with S8.

| # | CSV row | SVG | Procedure | Firmware, S8 | Result |
| ---: | --- | --- | --- | --- | --- |
| 1 | 5 V supply positive → INA228 IN+ | power path, supply box to INA228 | 3.A.2 | n/a | AGREE |
| 2 | INA228 IN− → UNO Q JANALOG 5V | power path to "JANALOG 5 V input" | 3.A.2 | n/a | AGREE |
| 3 | Supply negative → UNO Q GND | ground path, supply box to UNO Q box | 3.A.2 | n/a | AGREE |
| 4 | Pico 3V3 OUT (physical 36) → INA228 VCC | "3V3(OUT), GND"; one line labelled "3.3 V + I²C + GND" | 3.A.4 | S8: pin 36 is "3V3(OUT)" | AGREE |
| 5 | Pico GND (physical 38 or 3) → INA228 GND and UNO GND | ground paths from the INA228, Pico and wake-circuit boxes to the common line | section 1, 3.A.4 | S8: pins 38 and 3 are "GND" | AGREE |
| 6 | Pico GP4 (physical 6) → INA228 SDA | "GP4 SDA / GP5 SCL" | 3.A.4 | `sda=Pin(4)` on `I2C(0)`; S8: pin 6 is GP4, "I2C0 SDA" | AGREE |
| 7 | Pico GP5 (physical 7) → INA228 SCL | as row 6 | 3.A.4 | `scl=Pin(5)`; S8: pin 7 is GP5, "I2C0 SCL" | AGREE |
| 8 | Pico GP14 (physical 19) → Q2 gate, 100 kΩ pulldown | "GP14 → Q2 gate"; "Q2 gate ← GP14 + 100 kΩ to GND" | 3.B, Q2 | `arm = Pin(14, ...)`; S8: pin 19 is GP14 | AGREE |
| 9 | Q2 drain → UNO Q D4 | path from "Q2 drain → UNO D4" to "D4: active-low arm input" | 3.B, Q2 | sketch `ARM=4`, `INPUT_PULLUP` | AGREE |
| 10 | Q2 source → common GND | "Q2 source → GND" | 3.B, Q2 | n/a | AGREE |
| 11 | Pico GP15 (physical 20) → selector A | "GP15 → selector A"; "Selector: A = GP15; B = D2" | 3.B, "A=GP15" | `external = Pin(15, ...)`; S8: pin 20 is GP15 | AGREE |
| 12 | UNO Q D2 → selector B | path from "D2: MCU wake output" to the selector line | 3.B, "B=UNO D2" | sketch `WAKE=2` | AGREE |
| 13 | Selector COM → Q1 gate, 100 kΩ pulldown | "COM → Q1 gate + 100 kΩ to GND" | 3.B, Q1 | n/a | AGREE |
| 14 | Q1 drain → UNO Q JCTL VOL_DOWN GPIO36 | path from "Q1 drain → JCTL VOL_DOWN" to "JCTL VOL_DOWN / GPIO36" | 3.B, Q1 | n/a | AGREE |
| 15 | Q1 source → common GND | "Q1 source → GND" | 3.B, Q1 | n/a | AGREE |
| 16 | UNO Q D3 → 4.7 kΩ → Pico GP16 (physical 21), 100 kΩ pulldown | path from "D3: heartbeat output" to "GP16 ← D3 heartbeat" | 3.B | sketch `HEART=3`; `'heartbeat': Pin(16, Pin.IN)`; S8: pin 21 is GP16 | AGREE |
| 17 | Selector COM → 4.7 kΩ → Pico GP17 (physical 22), 100 kΩ pulldown | path from the "COM → Q1 gate" line to "GP17 ← Q1 gate" | 3.B | `'wake': Pin(17, Pin.IN)`; S8: pin 22 is GP17 | AGREE (COM and the Q1 gate are one node) |
| 18 | UNO Q D5 → 4.7 kΩ → Pico GP18 (physical 24), 100 kΩ pulldown | path from "D5: boot marker output" to "GP18 ← D5 boot" | 3.B | sketch `BOOT=5`; `'boot': Pin(18, Pin.IN)`; S8: pin 24 is GP18 | AGREE |

No row of the CSV contradicts the SVG, the procedure or the firmware. The parts list's five 100 kΩ and three 4.7 kΩ resistors match rows 8, 13, 16, 17 and 18. What the comparison did find:

- **A connection with no row (#19).** The procedure (3.A.2: "Ensure the module's VBUS input senses the load-side voltage (IN−), using its documented connection") and the SVG ("VBUS sense → load side") both name the INA228's bus-sense connection. The CSV has it only as a note on row 2 ("verify VBUS sense at load"), not as a From/To row. On a module that brings VBUS out as its own pin, a build from the CSV alone leaves it unconnected.
- Resistors appear only in the Notes column or inside a To cell, never as endpoints. Every one is accounted for, so this is a matter of form.
- The CSV names "UNO Q GND" and "UNO Q JANALOG 5V" without pin numbers. By S3 *(drawing)*, JANALOG1 is pin 1 `MCU_BOOT0`, 2 `PWR_3P3V`, 3 `MCU_NRST`, 4 `PWR_3P3V`, 5 the 5 V pin, 6 and 7 GND, 8 `DC_IN`, 9 to 14 analog; S2 draws the same order (BOOT, IOREF, RESET, +3V3, +5V, GND, GND, VIN, A0 to A5). The 5 V pin sits between a 3.3 V pin and a ground, two positions from the 7 to 24 V input. Candidate, to be confirmed with a DMM.
- The procedure cites "connector sheet, PDF page 20". That is set A's IO sheet. Set B's is PDF page 44, and the two differ on the 5 V pin's net.

### Open after this check

- **Bench, operator, DMM**: the physical JCTL pin for VOL_DOWN in mating orientation. Candidate: schematic pin 3. Not done. It is a gate in #7; #18 uses the candidate pin numbers and does not settle them.
- **Bench (#18)**: which net the JANALOG 5 V pin is on, and that VOL_DOWN is not tied to the PMIC reset input.
- **Wiring list (#19)**: the bus-sense connection has no row.
- **Not read**: the Arduino package index for the installed core; the gpio-keys binding; the STM32U585 datasheet (nothing here says what else PB3, PB0, PA12 and PA11 are connected to on the board beyond the net names quoted); procedure references 7 and 8.
- **Measured elsewhere**: the installed image's device tree (#10), the startup mode on the board (#9), every voltage and bias named above (#7).

## This repository

- `npx markdownlint-cli2` and `make -C tools test`: **PASS** locally before the inception commit, and again with the import in the tree. The second runs the smoke harness inherited from benchseed against recorded ESP32 captures. It says nothing about this lab's measurements.
- The `ci` job now also runs `python3 targets/uno-q/tests/test_analysis.py`. Its result on a hosted runner is the pull request's check, not something recorded here.
- No type-checker is configured. The repository holds Python, C and shell with no static type check in CI.
- Not covered: any firmware build, in CI or locally, for this repository.

## Removing the inherited ESP32 bench (issue #2)

`app/`, `bridge/` and `boards/` removed, 27 files; `tools/` kept (D26). Python 3 on macOS.

- `make -C tools test` before the removal: **PASS**. After it, with no other change: **PASS**, the same six checks. The host tests read no board profile; each capture's expected board name is passed with `--board`.
- `python3 tools/smoke.py` (bench mode, default profile) after the removal and before any edit: exit 2 with `{"error": "FileNotFoundError", ...}`. After the edit to `load_profile`: exit 2 with `{"error": "profile-not-found", ...}`. `make -C tools test` now asserts that refusal as a seventh check: **PASS**.
- No existing check in `tools/Makefile` was changed or removed, and no file under `tools/testdata/` was touched.
- `npx markdownlint-cli2`: **PASS**, 8 files, 0 issues. `python3 targets/uno-q/tests/test_analysis.py`: **PASS**, 3 tests.
- References to the removed paths were searched for in the workflows, `.gitignore`, `.markdownlint-cli2.jsonc`, the review prompt and the documents. Those that remain are in `docs/DECISIONS.md` D1 to D25 (history, kept verbatim), in the docstrings and messages of `tools/smoke.py` and `tools/bench.py` (the harness as received, with a note at the top of each), and where this change names what it removed.
- **NOT PERFORMED**: bench mode against a board. It has no profile to load here, and no ESP32 board was attached.
- `c57e56c` resolves in `jasoneplumb/benchseed` to commit `c57e56c43fced584715f080984946edacf70586d` (GitHub API, 2026-11-15). It is the commit D24 records this repository as created from. Not checked: that its tree holds every removed file byte for byte.

## Tests for the rules that refuse (issue #5)

81 tests in four files under `targets/uno-q/tests/`, run by `python3 -m unittest discover -s targets/uno-q/tests`: **PASS** on Python 3.15.2, 3.12.14, 3.11.15 and 3.9.6 on macOS. The `ci` job runs the same command; its result on a hosted runner is the pull request's check.

Every input is synthetic or a fake. **Nothing here is a measurement, and none of it ran on a board, a Pico 2, a serial port or a Linux target.** A pass shows what the three scripts do with the records and files they are given. It does not show that the recorder emits those records or that the UNO Q's kernel behaves as the fake does.

| File | Tests | What stands in for the hardware |
| --- | ---: | --- |
| `test_analysis.py` | 3 | Synthetic records. As received from the archive, unchanged |
| `test_window_rules.py` | 39 | Synthetic records |
| `test_capture_trace.py` | 12 | A stand-in `serial` module installed before `host/capture.py` is loaded, a fake port that hands the reader thread fixed bytes, and a fake stdin. pyserial is not imported |
| `test_suspend.py` | 27 | A temporary directory as `/sys/power`, a `Path` subclass that routes writes to a fake kernel and serves the boot ID, and a fake `time` module. `os.geteuid` and `os.sync` are replaced. Nothing is suspended, and no real time is slept |

What each rule was shown to do:

- **Saturated sample**: `valid_energy` false, and both intervals touching it are left out of the integral. One outside the window has no effect.
- **Sequence number**: a skipped, a repeated and a backward number each make `valid_energy` false with timestamps evenly spaced and coverage at or above 98%, so the sequence rule is the one that fires.
- **Interval length**: 25000 µs is integrated and 25001 µs is not; a 30 ms interval makes `valid_energy` false in a window long enough that coverage alone passes. A repeated and a backward timestamp are refused.
- **Coverage threshold**: samples 1/64 s apart, which is exact in binary floating point. 98 of 100 steps covered gives a fraction equal to 0.98 and is valid; 97 of 100 is not; the 98-step case with the window one microsecond longer is not. In each, `gap_intervals` and `error_records` are 0, so coverage alone decides. Missing samples at the start count the same as at the end.
- **`acq_error` and `start` records**: inside the window, including exactly on either bound, each makes `valid_energy` false; one microsecond outside either bound, neither does. Where a `parse_error` falls is issue #3's and is not tested here.
- **`max_heartbeat_gap_s`**: the whole window when there is no edge, the stretch from the window start to the first edge, the stretch from the last edge to the end, the longest gap between edges, and edges outside the window ignored.
- **`wake_to_end_s`**: `None` with zero and with two rising edges, a value with exactly one. A falling edge is not a wake.
- **Marker lookup**: a missing mark and a duplicated mark are each refused with `ValueError`, through the function and through `analyze.py`'s command line on a trace file. A record of another type with the same name is not a mark.
- **`capture.py`**: text that is not JSON, a truncated record, two records run together, JSON that is not an object, and bytes that are not UTF-8 each become one `parse_error` record carrying the raw line and a host timestamp and no `t_us`; the records either side are kept. A line split across reads is one record. An existing trace file, empty or not, is refused with `FileExistsError` and is byte-identical afterwards. What the recorder does when the port fails is issue #4's and is not tested here.
- **`suspend.py`**: the bracketed entry of `mem_sleep` is read as the selection and every name as an offer. A state that is not offered, a missing or empty `mem_sleep`, and a `state` file without `mem` are each refused before anything is written. A selection the fake kernel does not honour is refused with no write to `state`, so no other state is entered. `estimated_suspended_s` is the boot-time clock's advance less the monotonic clock's: 12.5 for a 12.5 s fake suspend, 0 for one that returns at once and for `idle`. A changed boot ID gives `same_boot` false.

Proving the tests can fail (D5): 35 single-line mutations of `analyze.py`, `capture.py` and `suspend.py` were applied one at a time (for example `>=.98` to `>.98`, `dt<=.025` to `dt<.025`, dropping the sequence check, `open(..., 'x')` to `'w'`, dropping the monotonic term from the suspended-time arithmetic, matching the mode as a substring of `mem_sleep`). The suite failed on each: 35 of 35. The mutation script was run by hand and is not in the repository or in CI.

The one change to an imported file: `host/analyze.py`'s marker lookup was a function nested in `main()` and is now the module-level `mark(records, name)`, so a test can call it. Same condition, same message. `capture.py` and `suspend.py` are unchanged; they are loaded by path and their module globals are replaced for the duration of each test.

Not covered, and found by reading:

- The three refusals above are uncaught exceptions or `SystemExit` messages, not structured JSON (#24). The tests assert them as they are. (Structured since, and the tests changed with them; see "Structured refusals" below.)
- A `command_error` record does not affect `valid_energy`. REQ-008 says "no error record lies in it" without naming the types, and the analyzer counts `acq_error`, `parse_error` and `start` only. No test here takes a side.
- `suspend.py` when the write to `state` itself fails (the kernel refusing the suspend): no fake for it and no test. As written the script would exit on the `OSError` without printing an "after" record.
- A final line with no newline when the recorder stops is not written. Not tested; it borders on #4.
- `firmware/pico2/main.py` and the sketch: still not run by anything.

## The analyzer's placement of parse errors (issue #3)

`targets/uno-q/host/analyze.py` changed, and seven tests added in a new file, `targets/uno-q/tests/test_parse_error_placement.py`. `test_analysis.py` is still as received. Python 3 on macOS. Everything here is synthetic: no trace from a recorder exists, and no `parse_error` written by `host/capture.py` has been seen.

- Before the fix, with the new tests in place: `test_parse_error_outside_window` and `test_parse_error_across_a_recorder_restart` **FAILED** (`error_records` 1, expected 0, in a window the parse error is not near), which is the defect. The other five passed against the old analyzer, which counted a parse error in every window; they hold the fix to still counting where it should.
- After the fix: `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 88 tests in five files, the 81 of issue #5 and these seven. No existing test was changed.
- The issue's case, re-run: 301 clean synthetic samples at 100 Hz, window 1 s to 2 s, plus one `{"type": "parse_error"}` record appended, now gives `valid_energy = True`, `error_records = 0`.
- The rule: a record of type `acq_error`, `parse_error` or `start` that carries `t_us` is counted when that time is in the window, as before. One without `t_us` is bracketed by the nearest timed records before and after it in file order and counted when that bracket overlaps the window, ends included. With no timed record on one side, the bracket is open on that side.
- Covered by the tests: a parse error before, after and far from the window (not counted); inside it (counted); in the sample interval that ends at the window's start or begins at its end (counted); first or last in the file (counted in the window at that end of the trace); three together (counted three times); `start` and `acq_error` records with `t_us` (counted by `t_us`, wherever they sit in the file).
- If the timed record after a parse error is earlier than the one before it, the recorder's clock restarted between them. The lost line is then counted in any window that reaches the earlier bracket end or starts before the later one. One test covers this. A trace with a restart in it has two clocks and its marks are ambiguous for other reasons; nothing here resolves that.
- `host_monotonic_ns` is not used. `capture.py` writes records from one thread in arrival order, so file order is the host's order.
- **NOT PERFORMED**: any run against a recorded trace. `host/capture.py` was not run.
- `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- The fix adds `errors(records, start, end)` to `host/analyze.py` and replaces the one line in `report` that counted error records. Nothing else in the file is changed.

## The recorder's lost serial port (issue #4)

`targets/uno-q/host/capture.py` changed; the first change to an imported file. Python 3.15.2 on macOS. No Pico 2 and no UNO Q was attached at any point.

- **Reproduced before the fix.** `targets/uno-q/tests/test_capture.py` runs `capture.py` as a child process with its stdin held open and silent, against `tests/fake_serial/serial.py`, a stand-in for pyserial whose reads fail on request. Against the imported file: after a read raised `SerialException`, and likewise after a read raised `RuntimeError`, the process was still running 20 s later and was killed. 5 tests: 4 failures and 1 error.
- **After the fix**: **PASS**, 7 tests, 15 consecutive runs. A failed read, a read that raises something that is not a serial error, and a failed command write each end the capture with exit status 1 and one final `capture_end` record, in the trace and on stdout. `quit`, a closed stdin and SIGINT each end it with exit status 0 and a `capture_end` record naming which.
- **Found in review of the fix, reproduced, fixed.** The first version caught `KeyboardInterrupt` only while waiting. Three SIGINTs 50 ms apart killed it during its own ending (exit by signal 2, no `capture_end`): 1 failure in 7 tests. SIGINT is now handled by a signal handler that records the reason, and no `KeyboardInterrupt` is raised; the same test passes.
- **Real pyserial, by hand, not in CI.** pyserial 3.5 in a scratch virtual environment, with a pseudo-terminal as the port. One `start` line was written to the pseudo-terminal, then both of the test's descriptors on it were closed. The imported `capture.py` printed pyserial's error and was still running 15 s later. The changed one exited with status 1 within 0.02 s, with stdin a pipe and with stdin a second pseudo-terminal; its trace ended with `"reason": "recorder_lost"` and `"detail": "SerialException: device reports readiness to read but returned no data (device disconnected or multiple access on port?)"`.
- **Found in the second review, fixed, NOT TESTED.** The reader thread is joined for at most 2 s. One still blocked in a read after that could have written a record after `capture_end`. The trace is now written under a lock, and the reader writes nothing once `capture_end` is in. No test makes a read outlast the join and then deliver data in the instant before the process exits; the gate is checked by reading only. A reader that outlives the join is not reported in the record.
- **With the tests of issues #5 and #3, merged meanwhile.** `python3 -m unittest discover -s targets/uno-q/tests` runs 95 tests in six files: **PASS** on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `tests/test_capture_trace.py` calls `capture.main()` in-process and had to follow the change: its stand-in stdin now offers `buffer.raw.readline`, and its helper checks the final `capture_end` record (`stdin_closed`, status 0) and hands back the records before it. None of its 12 assertions about REQ-005 changed.
- **NOT PERFORMED**: unplugging a Pico 2. What pyserial raises when a USB CDC device disappears, on any operating system, is a **candidate** here: a closed pseudo-terminal is not a pulled cable. An exception that is not a `SerialException` would be recorded as `internal_error`, not `recorder_lost`; either way the capture ends and exits 1.
- **NOT PERFORMED**: any run on Linux or Windows outside CI's Linux runner, which runs the fake-port tests only. On Windows the SIGINT test is skipped, and reading commands from a console there is untested.
- **Seen and not changed**: on `quit` or a closed stdin, `capture.py` stops reading the port at once and does not drain it. A record the recorder sent just before is lost; the tests wait for the `mark` to be shown before ending the capture for that reason (#23).
- **Not changed**: `host/analyze.py` does not read `capture_end`. It neither refuses a trace that lacks one nor a trace whose capture ended in failure (#22). (Read since; see "The analyzer and the capture's ending" below.)

From the project root:

```sh
npx markdownlint-cli2
make -C tools test
python3 -m unittest discover -s targets/uno-q/tests
python3 -c 'import ast,sys; [ast.parse(open(p, encoding="utf-8").read(), p) for p in sys.argv[1:]]' \
  targets/uno-q/host/analyze.py targets/uno-q/host/capture.py \
  targets/uno-q/target/suspend.py targets/uno-q/firmware/pico2/main.py
```

The byte-identity check needs the archive: compare `shasum -a 256` of each unpacked file with `git cat-file blob <import-commit>:targets/uno-q/<path> | shasum -a 256`.

## First suspend trials on the board, without the fixture (issues #10, #27, #28, #29)

2026-11-16 UTC. One Arduino UNO Q, soc serial `2707241677`, 4 GB variant, Debian 13.2, kernel `6.16.7-g0dd6551ae96b`, core `arduino:zephyr` 0.52.0, powered and controlled from a Mac over its USB-C port with adb. **No fixture was attached**: no INA228, no Pico 2, nothing on the headers. So there is **no power figure, no observed wake pulse and no microcontroller observation** in anything below, and none of it meets AC-003, which needs all three. Each trial armed a 20 s RTC alarm and ran `targets/uno-q/target/suspend.py`. The compact record of each trial (the script's output, the step log, the suspend counters and an excerpt of the kernel log) is in `targets/uno-q/trials/<name>/`; the full journals are on the bench host only.

Before the first trial the board's default configuration was captured (issue #15), and one change was made to it: the `arduino` account had no password and a forced change, and its password was set so that `sudo` would work.

| Trial | State asked for | Outcome | Same boot | Suspended (est.) | `success` / `fail` after |
| --- | --- | --- | --- | --- | --- |
| `0017Z` | s2idle | kernel log shows entry and exit about 19 s apart; **no record**, it was written to `/tmp` and lost | not recorded | not recorded | not recorded |
| `0031Z` | s2idle | resumed | yes | 18.2 s | 1 / 0 |
| `0034Z` | s2idle | resumed | yes | 18.1 s | 1 / 0 |
| `0424Z` | s2idle | resumed | yes | 17.7 s | 1 / 0 |
| `0427Z` | deep | **refused**, `OSError 22` | n/a | none | 0 / 2 |
| `044015Z` | deep | **refused**, `OSError 22` | n/a | none | 0 / 2 |
| `044258Z` | deep | **refused**, `OSError 22` | n/a | none | 0 / 2 |
| `044539Z` | deep | **refused**, `OSError 22` | n/a | none | 0 / 2 |
| `044810Z` | s2idle, through `trial.py` | resumed, verdict `pass` | yes | 19.9 s | 1 / 0 |
| `045130Z` | s2idle, through `trial.py` | resumed, verdict `pass` | yes | 20.3 s | 1 / 0 |

- **s2idle with an RTC wake: MEASURED, 5 of 5 with a record.** The wakeup-source table shows one event on the RTC after the `0031Z` trial. Not measured: a wake from GPIO36, and whether s2idle lowers the board's power at all.
- **deep: MEASURED as not enterable on this image, 4 of 4.** `/sys/power/mem_sleep` reads `s2idle [deep]`, so deep is offered and is the default. Writing `mem` with deep selected returns `EINVAL`; `last_failed_errno` is `-22` and no per-step failure counter moves. The kernel log reaches `Disabling non-boot CPUs`, then at once `Enabling non-boot CPUs` and `PM: suspend exit`. Each attempt shows two `PM: suspend entry (deep)` lines and leaves `fail` at 2. **Not established**: the cause, and what issues the second attempt. The boot log's `psci: [Firmware Bug]: failed to set PC mode: -3` is a candidate, not a finding.
- **The USB device port is lost on every attempt, 10 of 10, including the refused deep ones.** After each attempt the host no longer sees the board on USB. In the nine trials with a step log, `/sys/class/udc/4e00000.usb/state` reads `not attached` and stays so. Tried from the board and observed for 20 to 30 s each, none restoring it: waiting, rebinding the gadget, restarting `adbd`, and rebinding the `dwc3` platform driver. A reboot restores it. In the first three trials the board had to be power-cycled by hand, because the wrapper of the time was killed when it restarted `adbd` (it ran inside `adbd`'s cgroup) before it reached its own reboot step.
- **Read from the live image, not from upstream:** `gpio-keys` has `key-volume-down` on GPIO 36, active-low, with `wakeup-source`, and its `power/wakeup` attribute is `enabled` as shipped. Whether a pulse there wakes the board is **not measured**.
- **`targets/uno-q/target/trial.py`: RUN TWICE on the board** (`044810Z`, and `045130Z` after a cleanup of the file): verdict `pass` both times, 19.9 s and 20.3 s suspended. Both ran before the review fixes that added the `wrapper_completed` and `sleep_selection_restored` checks and the wrapper's own error handling; **those paths have run only against the fake**. In each, all six checks then present were true, the USB state recorded as `not attached`, the board rebooted by the wrapper and back on adb with `mem_sleep` at its default. Its 15 tests run against a fake `/sys` in CI; `python3 -m unittest discover -s targets/uno-q/tests` runs 113 tests: **PASS**, Python 3.15.2 on macOS.
- **Not covered**: a refused suspend through `trial.py` on the board (the four deep refusals used the earlier shell wrapper); more than one unit, image or power source; anything with the board powered from the 5 V header as the procedure requires.

## The review prompt's exclusion of trial records (issue #33)

Checked 2026-11-15 with git 2.50.1, against the change that added the records (`2992c21` and its parent, 47 files).

- **The pathspec the issue proposed, `':!targets/*/trials'`: RUN, excludes nothing.** With it the diff still lists 45 files, the same 45 as without it; the two missing are the `*.ndjson` traces the prompt already excluded. Git matches a wildcard pathspec against the whole path, so a pattern that ends at the directory matches no file in it.
- **The pathspec used, `':!targets/*/trials/*'`: RUN.** The diff lists 8 files, none under `targets/uno-q/trials/`: the six documents, `target/trial.py` and `tests/test_trial.py`.
- **NOT TESTED: the review itself.** A pull request that changes the review workflow cannot run its own `review` check, so no review has run with this prompt. Whether the reviewer keeps to the instruction, and whether a review of a change that adds records now finishes inside its turn limit, is not shown.
- **Not established: the cause of the exhausted review.** One of three runs on that change ended at 41 turns against a limit of 40. The records are the likely reason and nothing here shows it. The turn limit is unchanged.

## The analyzer and the capture's ending (issue #22)

`targets/uno-q/host/analyze.py` changed, and 20 tests added in a new file, `targets/uno-q/tests/test_capture_end.py`. Python 3.15.2 on macOS. **No board and no Pico 2 was attached, and no trace from a recorder exists.** Every trace here is a list of synthetic records. The only `capture_end` records not written by the tests themselves are those `host/capture.py` wrote against `tests/fake_serial/serial.py`, which is not pyserial.

- **Reproduced before the fix**, through the command line, on two synthetic traces of 201 samples at 100 Hz with marks at 1 s and 2 s, the second mark being the last timed record. One had no `capture_end`; the other ended with `"reason": "recorder_lost"`. Both gave `"valid_energy": true` and no field about the ending.
- **After the fix**, the same two files: `"valid_energy": false`, `"capture_lost_in_window": true`, and `"capture_end": null` and `"recorder_lost"` respectively.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 133 tests in eight files. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **The rule** (REQ-018, D29). The trace's last record says how the capture ended; if it is not a `capture_end`, the trace is truncated and the reason is null. `quit`, `stdin_closed` and `interrupted` cost no window anything. Any other reason, an unknown one included, and a truncated trace, is a loss placed after the last record with `t_us` in file order. A window that ends at that time or later is not valid. One that ends before it is judged on its own records, as before.
- **Covered by the tests**: each of the five reasons reported as written; a missing record reported as null; a `capture_end` that is not the last record; a missing, null, unknown and non-string reason; a `reason` on a record of another type. For each operator reason, a window that runs to the trace's last record is valid. For each failed reason and for a truncated trace: a window with one sample after its end is valid; one that ends on the last timed record is not; one the trace stops 10 ms short of is not, with coverage at 99%, no gap and no error record, so this rule alone decides. The last timed record may be a mark or an event; a `parse_error` after it does not move the loss; with a restarted clock the last record in the file decides, not the largest time. Another defect in a window before the loss is still reported. The command line applies the rule; `report()` on a bare list, as the archive's tests call it, does not and adds no field.
- **The record the recorder writes**: three tests run `host/capture.py` as a child process against the fake serial module in its `drop`, `crash` and `ok` modes and hand the `capture_end` it wrote to the analyzer: `recorder_lost`, `internal_error` and `quit` are read as such.
- **Proving the tests can fail** (D5): 15 single-line mutations of the new code, one at a time (for example `lo<=end` to `lo<end`, dropping each operator reason, dropping `not lost` from the verdict, taking the first `capture_end` in the file or the largest `t_us` in place of the last). The suite failed on 14. The fifteenth, dropping the check that the last record's type is `capture_end`, survived; a test was added and it now fails on that one too. The mutation script was run by hand and is not in the repository or in CI.
- **One existing test changed.** `test_window_rules.py`'s `test_command_line_reports_the_window_between_two_marks` ran the command line on a trace whose last record was its end mark, with no `capture_end`, and asserted `valid_energy`. By the new rule that trace is truncated at the window's end. The test now appends a `capture_end` with reason `quit`. `test_analysis.py` is still as received.
- **The assumption under the rule, NOT MEASURED.** That a window ending before the last timed record lost nothing to the ending rests on the recorder emitting records in time order, so that a trace is a prefix of the stream. `firmware/pico2/main.py` has not run on a Pico 2. A record held back and emitted late would be missing from a window this rule passes; the coverage and sequence rules would see a missing sample, and nothing would see a missing event.
- **Not covered: a trace cut in the middle of a line.** A synthetic trace whose last line was `{"type": "sam` was refused with a `json.decoder.JSONDecodeError` traceback, before and after this change. It is a truncated trace and is refused, but not by a structured verdict (#24). (It is `trace-malformed` since; see "Structured refusals" below.)
- **Not covered: a failed `capture_end` that is not the last record**, as in two traces joined by hand. Only the last record is read. `capture.py` refuses to write to an existing file, so it does not produce one.
- **Not changed**: on `quit` or a closed stdin the port is not drained (#23). The analyzer treats those endings as costing nothing; a record lost that way before a window's end mark would have to be a sample, which the sequence rule catches, or an event, which nothing catches.
- The fix adds `ending(records, end)` to `host/analyze.py` and a `whole` argument to `report`, which `main()` sets. Nothing else in the file is changed.

## The snapshot and restore script (issue #15, the tooling half)

2026-11-16 UTC. `targets/uno-q/target/snapshot.py` and `targets/uno-q/tests/test_snapshot.py`, both new. **The script has run against the fake only.** It was not copied to a UNO Q, no adb command was run, and no board was attached while it was written or tested. Nothing below is a statement about what the board's `/sys` holds or what its kernel does with a write.

- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 166 tests in nine files, the 133 before and these 33. Python 3.15.2, 3.14, 3.12, 3.11 and 3.9.6 on macOS.
- **What stands in for the board**: a temporary directory as `/sys`, `/proc` and `/etc`, holding made-up values (serial numbers, an os-release, a kernel version line, three `power/wakeup` attributes, one link back up the tree). The fake moves the brackets when a state name is written to `mem_sleep`, and replaces a wakeup attribute's value when it is written. The device tree source is a fixed string: `dtc` is not run by any test.
- **Snapshot, shown on the fake**: the file holds the unit, image, `/sys/power`, the three wakeup attributes and the device tree, and nothing is written to the tree. A `power/` directory with no `wakeup`, a `wakeup_count` file, a `wakeup/` directory, a file named `wakeup` outside `power/`, and a symbolic link back to `/sys/devices` are each left out. An existing output file is refused and is unchanged afterwards. A tree with no SoC serial number is refused and no file is written. Each of fourteen things that cannot be read is named alone in `missing`, the result is `ok: false` with exit status 1, and the file is still written.
- **Restore, shown on the fake**: three changed settings are put back, each row carrying what was recorded, found, written and read afterwards, and a setting that already matches is not written. Refused with no write: a different SoC serial, a different device-tree serial, a different os-release, a different `/proc/version`, each alone; any of those the board no longer reports; an image the snapshot does not name; a missing, malformed or wrong-schema file; a file naming a path that is not a `power/wakeup` attribute under `devices/`; and a run without root that is not a dry run. A selection no longer offered is not written and nothing is selected in its place. A write that raises, a write the fake accepts and ignores, an attribute that is gone and a value the snapshot does not hold each leave `ok` false with the reason in the row, and the other settings are still put back. A changed kernel command line is reported and does not refuse (D30).
- **Proving the tests can fail (D5)**: single-line mutations of `snapshot.py`, applied one at a time (for example opening the output with `'wb'`, dropping each refusal, comparing one identity field fewer, writing during a dry run, taking the written value as the value read afterwards, following links in the walk). The mutation script was run by hand and is not in the repository or in CI. Three runs:
  - First run: 44 mutations, 40 caught, 4 survived. Two of the survivors were the two halves of one doubled check (an `exists()` test ahead of the exclusive open): either alone still refused. The `exists()` test was removed from the script and its mutation with it, leaving 43. The other two survivors (a file named `wakeup` outside `power/`; comparing the whole `mem_sleep` line where the selection is meant) each got a new assertion.
  - Second run: the 43 remaining mutations, 43 caught.
  - Third run, after the review fix below, which added one mutation: 44 mutations, 44 caught.
- **Found in review, fixed**: a file under `suspend_stats` that exists and cannot be read was recorded as null without being named in `missing`. Each such file is now named, as each wakeup attribute already was, with a test case and the mutation counted in the third run above.
- **Run by hand on the macOS host, which has no `/sys`**: `snapshot` exits 2 with `"refused": "unit-unreadable"`, and `restore` from a missing file exits 2 with `"refused": "snapshot-unreadable"`. No traceback, and no file written.
- `npx markdownlint-cli2` and `make -C tools test`: **PASS**.

**NOT PERFORMED**, and open in #15 for the operator:

- Taking a snapshot of the unit with the script. The snapshot of 2026-11-15 was taken by hand over adb and is on the bench host; the script did not write it and has not been compared with it.
- A restore on the board: change the settings, restore, compare with `--dry-run`.
- Writing the saved STM32 flash image back, and confirming the reflash procedure for the stock Linux image.

**Candidates in the script, none checked on the board:**

- That `/sys/devices/soc0/serial_number` and the device tree's `serial-number` are where the unit's two serials are read. The issue's record names "soc0 serial" and "device-tree serial"; the paths are the kernel's usual ones.
- That `dtc` is installed on the image. If it is not, the snapshot records why and names `device_tree.dts` in `missing`.
- Where the boot firmware version is reported. The script reads `/chosen/u-boot,version` in the device tree and `/sys/class/dmi/id/bios_version`; a board with neither has `boot_firmware` in `missing`. Whether the UNO Q has either is not known here.
- Where the image version is recorded, beyond `/etc/os-release`. `--also PATH` records any text file once its path is known.
- That a wakeup attribute's path is the same from one boot to the next, and that the kernel accepts `enabled` and `disabled` written to each of the 18 the unit has.
- The board revision. The script records the device tree's `model` and `compatible` and the files under `soc0`; whether any of them states the board revision is not known here.

**Not in a snapshot, and not put back by a restore**: the STM32's flash and startup mode, the eMMC image, user data, the `arduino` account's password (changed on 2026-11-15, with the command to undo it in #15), and anything that needs a reboot or a reflash to change. The gate in #15 (no upload, no `/sys` write and no trial on a unit with no snapshot on file) is a rule for the operator: nothing in `trial.py` or `suspend.py` checks for a snapshot.

## The snapshot and restore script, run on the board (issue #15)

2026-11-16 06:06 UTC, unit `2707241677`, same image as the trials above, over adb as root. The script is the merged `targets/uno-q/target/snapshot.py`, unmodified. The snapshot file and the three reports are on the bench host under `~/edge-efficiency-lab-backup/2707241677/`, not in the repository: the snapshot is 110 KB and names the unit.

- `snapshot`: **PASS**. `ok` true, `missing` empty, exit 0. The file's SHA-256 as the script reported it is `6c5a8fa8957b0caea6a7f7d00e0fe644dd602ea5f03f50042e662e28d4c28e89`.
- `restore --dry-run` with nothing changed: **PASS**, `ok` true, exit 0.
- Two settings then changed by hand: `mem_sleep` to `s2idle`, and `/sys/devices/platform/gpio-keys/power/wakeup` to `disabled`. `restore --dry-run`: `ok` false, exit 1. **The comparison can fail.**
- `restore`: **PASS**, exit 0. It wrote `deep` and `enabled`, and read back `s2idle [deep]` and `enabled`; `cat` of both files agreed. A further dry-run: exit 0.
- **Shown by this**: the script reads this image's `/sys` completely, and puts back the two runtime settings the experiment changes, on one unit, once.
- **Not shown**: a refusal on the board (wrong unit, wrong image; those have run against the fake only); a restore after a reboot, where both settings return to their defaults by themselves; and everything the script's docstring lists as outside a snapshot. Writing the STM32 flash image back and reflashing the Linux image are still **NOT PERFORMED** (issue #15).

## The recorder's undrained port (issue #23)

2026-11-16 UTC. `targets/uno-q/host/capture.py` changed. Python 3.15.2 on macOS. **No Pico 2 and no UNO Q was attached at any point**: everything below is against fakes, or against a pseudo-terminal where it says so.

- **Reproduced before the fix, with fakes only.** Six new tests against the file as it was after #4: 4 failures and 2 errors. `MARK a` and `quit` written to the child's stdin in one write, and `MARK a` followed at once by a closed stdin, each left a trace of `start` and `capture_end` with no `mark` (`tests/test_capture.py`, against `tests/fake_serial/serial.py`). A last chunk with no newline was dropped, whether or not it was a whole record (`tests/test_capture_trace.py`). The two errors were tests that set `DRAIN_S`, which did not exist.
- **After the fix**: **PASS**, 27 tests in the two capture files, 15 consecutive runs. The mark sent just before `quit` or a closed stdin is in the trace and on stdout, before `capture_end`. A last line with no newline is one `parse_error` carrying the bytes, with a host timestamp and no `t_us`, including a line that would have parsed. Trailing whitespace with no newline is not a record.
- **The bound, against a fake port that is never quiet** (every read returns the end of one sample and the start of the next): with `DRAIN_S` set to 0.05 s the capture ends in under 1.5 s, the samples in the trace are consecutive from the first, and the last record before `capture_end` is a `parse_error` holding the cut sample's first bytes. With `DRAIN_S` set to 5 s and a port that goes quiet, the capture ends in under 2.5 s: the quiet read ends the drain, not the bound.
- **A lost recorder is not drained**: with the same streaming fake, a failing command write and `DRAIN_S` at 1 s, the capture ends `recorder_lost` in under 0.9 s and the trace ends on a whole sample, with no `parse_error`. The bytes that fake had sent after its last newline are dropped (#36).
- **Proving the tests can fail (D5)**: seven single-line mutations of the changed `capture.py`, one at a time: no quiet rule, no bound, draining every ending, no drain, the remainder dropped, the remainder parsed as a record, and a whitespace remainder written. The suite failed on each: 7 of 7. This is a hand run, not a CI step.
- **Real pyserial, by hand, not in CI.** pyserial 3.5 in a scratch virtual environment, a pseudo-terminal as the port, and a thread on its other side standing in for the recorder: it answers `MARK` with a `mark` and, in one mode, writes a sample line every 10 ms. `MARK a` and `quit` were written to stdin together, three runs per mode per file.

  | `capture.py` | Port | `mark` in trace | `quit` to exit | `parse_error` |
  | --- | --- | --- | --- | --- |
  | before the fix | quiet | 3 of 3 | 0.12 to 0.13 s | 0 |
  | before the fix | streaming | 3 of 3 | 0.10 to 0.12 s | 0 |
  | after | quiet | 3 of 3 | 0.34 to 0.35 s | 0 |
  | after | streaming | 3 of 3 | 1.11 to 1.12 s | 0 |

  **The loss was not reproduced with pyserial**: 6 of 6 runs of the file before the fix kept the mark. A pyserial read under way when the ending comes returns what arrives during it, which the fake's idle read does not. So the fake shows the loss is possible when a read returns just before the answer arrives, and this table does not show how often a real port does that. What the table does show is the cost of the fix: about 0.2 s more on a quiet port and about 1 s more on a streaming one. The streaming runs cut no line; the stand-in writes whole lines, and that says nothing about a Pico's USB packets.
- **With everything else, including the tests of issues #22 and #15, merged meanwhile, and the two added in review**: `python3 -m unittest discover -s targets/uno-q/tests` runs 176 tests in nine files: **PASS** on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **`DRAIN_S`, one second, is a candidate.** It rests on reading `firmware/pico2/main.py`, which polls its input on every pass of its loop. The time a Pico 2 takes to answer a command is not measured (#8).
- **NOT PERFORMED**: any run with a Pico 2. Not established: whether a real capture's last read is cut mid-line at the bound, and so how often a trace will end with a `parse_error` before its `capture_end`. What such a record costs a window is in the review finding below.
- **NOT PERFORMED**: an ending by Ctrl-C with a command sent in the same instant. A signal that arrives before the command has been read leaves the command unsent, so the SIGINT tests still wait for the mark to be shown first.
- **Found in review, confirmed, NOT FIXED** (#39). The cut line's `parse_error` has no `t_us`, and the analyzer places it after the trace's last timed record, ends included. Run through `report` on synthetic traces of samples at 100 Hz, window 1 s to 2 s, ending `quit`: with the samples ending at 2 s and the cut line straight after, `error_records` is 1 and `valid_energy` false; with the samples running on to 3 s before the cut line, as a drained streaming recorder leaves them, `error_records` is 0 and `valid_energy` true. Both are tests now (`CutLastLine` in `tests/test_capture_end.py`). So the earlier statement in this entry holds only where timed records follow the window's end. **Not established**: how often a real capture has none. Before this change the cut bytes were dropped and such a window passed.
- **Seen and not changed**: on a lost recorder the bytes received after the last newline are dropped (#36).

## The cut line and the window that ends on the last timed record (issue #39)

2026-11-16 UTC. `targets/uno-q/host/analyze.py` and `targets/uno-q/host/capture.py` changed. Python 3.15.2 on macOS. **No Pico 2 and no UNO Q was attached at any point**: everything below is synthetic records, or `capture.py` against the fake serial modules.

- **Reproduced before the fix, synthetic records only.** The test of #38 that held the defect: 201 samples at 100 Hz to 2 s, the cut line's `parse_error`, `capture_end` `quit`, window 1 s to 2 s, gave `error_records` 1 and `valid_energy` false. With the new tests in place and the two scripts unchanged, the suite gave 3 failures and 11 errors. The failures: the cut line `capture.py` wrote carried no `cut`, in each capture test file, and the window built on that record was refused. The errors were the verdict's missing `capture_cut_line`.
- **After the fix**: **PASS**. The same trace gives `error_records` 0, `capture_cut_line` true, `valid_energy` true, for each of the three operator endings, and with the end mark itself as the last timed record. The streaming shape, samples running on to 3 s before the cut line, is valid as it was.
- **The rule** (REQ-018, REQ-020, D32). `capture.py` writes `"cut": true` on the record for bytes that had no newline when an operator's ending stopped the reading, and on no other. The analyzer does not count a `parse_error` with `cut` true that is the record directly before an operator's `capture_end`, in any window, and reports `capture_cut_line`. Nothing else about a `parse_error` changes.
- **Covered by the tests, as still counting**: an unmarked `parse_error` in the same place; `cut` of false, null, 1, `"true"` and a list; an `acq_error` or `start` carrying the mark; a marked record that is not directly before the `capture_end`, including the first of two; an unmarked one before the marked one; a marked one before `recorder_lost`, `internal_error`, an unknown or null reason, and in a truncated trace, where the loss costs the window as well. A bare list of records (`whole` not set) gets no `capture_cut_line` and the record counts.
- **The record `capture.py` really writes**: a new mode of `tests/fake_serial/serial.py` answers `MARK` with the mark and then the first bytes of a sample with no newline. `MARK a` and `quit` in one write leave `start`, `mark`, a `parse_error` with `cut` true and no `t_us`, `capture_end`. The analyzer excuses that record, and counts it once its `cut` is removed, which is the record as #23 wrote it. Against the other stand-in, a whole unparseable line and a whole line that is the start of a record are not marked, and the line the bounded drain cuts is.
- **Proving the tests can fail (D5)**: thirteen single mutations, one at a time. In the analyzer: any truthy `cut`; any record type; any ending; any `capture_end`; the record two before the end; a marked record anywhere; a bare list too; never excused; reported and still counted; the field always false. In `capture.py`: every `parse_error` marked; none; only whole lines. The suite failed on each: 13 of 13. A hand run, not a CI step.
- **The whole gate**: `python3 -m unittest discover -s targets/uno-q/tests` runs 188 tests in nine files: **PASS**, three consecutive runs. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **NOT PERFORMED**: any run with a Pico 2 or with pyserial. No real trace with a cut line has been seen, so how often one occurs, and how often nothing whole follows a window's end mark, is still not established.
- **Rests on a reading, not a measurement**: that the recorder emits in time order, so bytes sent after the last whole record belong to no window that ends at or before it (D29 rests on the same). A record with the same `t_us` as the end mark, cut by the ending, would be missing from the window unnoticed, exactly as if the read had stopped before it.
- **Seen and not changed**: a trace written by `capture.py` between #38 and this change has an unmarked cut line, which still counts. None exists outside the tests. A lost recorder still writes no cut line (#36).

## The lost recorder's cut line (issue #36)

2026-11-16 UTC. `targets/uno-q/host/capture.py` changed. Python 3.15.2 on macOS. **No Pico 2 and no UNO Q was attached at any point**: everything below is against fakes, or against a pseudo-terminal where it says so.

- **Reproduced before the fix, with fakes only.** Seven tests added or changed in `tests/test_capture_trace.py`: 6 failures. A fake port whose read raises after handing over a whole `mark` and the first 20 bytes of another left a trace of `mark` and `capture_end`, with a `SerialException` (`recorder_lost`) and with a `RuntimeError` (`internal_error`) alike. The streaming fake with a failing command write, the case `test_a_lost_recorder_is_not_drained` used to assert as correct, left a trace ending on a whole sample. The seventh, a port lost between lines, passed before and after: it holds the fix to adding no record there.
- **After the fix**: **PASS**, 67 tests in the three capture files, 12 consecutive runs. The bytes received after the last newline are one `parse_error` carrying them, marked `cut`, with a host timestamp and no `t_us`, written and shown to the operator before `capture_end`: when a read raises `SerialException`, when it raises anything else, when a command write raises `SerialException`, and when the command thread dies of anything else. A line that lacks only its newline is a `parse_error` too. A port lost between lines, or after trailing whitespace, adds no record.
- **The ending is not delayed**: with `DRAIN_S` set to 5 s and a read that raises, and with `DRAIN_S` at 1 s, the streaming fake and a failing write, the capture ends in under 0.9 s. In the streaming case the trace is consecutive whole samples and then the cut one; a drain would show as a second of samples.
- **An operator's drain that fails**: a fake port that hands over part of a line a byte at a time once stdin has closed, and raises 0.2 s later. The capture ends `stdin_closed` with exit status 0 and the bytes are in a `parse_error`. Before the fix they were dropped. The 0.2 s is the test's way of letting the operator's ending be recorded first; it is timing, not a guarantee.
- **Proving the tests can fail (D5)**: six single-line mutations of the changed `capture.py`, one at a time: the bytes not written when a read raises, the reader returning as it did when another thread ends the capture, a lost recorder drained, the bytes parsed as a record, whitespace written, and the bytes kept only for a `SerialException`. The suite failed on each: 6 of 6. This is a hand run, not a CI step.
- **Real pyserial, by hand, not in CI.** pyserial 3.5 in a scratch virtual environment, a pseudo-terminal as the port. A whole `mark` line was written to it, followed in one mode by the first 22 bytes of a sample, and 0.5 s later both of the script's descriptors on it were closed. Three runs per mode per file.

  | `capture.py` | Port closed | Records before `capture_end` | Close to exit | Exit status |
  | --- | --- | --- | --- | --- |
  | before the fix | mid-line | `mark` | 0.01 to 0.02 s | 1 |
  | before the fix | between lines | `mark` | 0.01 s | 1 |
  | after | mid-line | `mark`, then `parse_error` with the 22 bytes | 0.01 to 0.02 s | 1 |
  | after | between lines | `mark` | 0.01 to 0.02 s | 1 |

  A `start` line written to the pseudo-terminal before the script had opened it is in none of the twelve traces; why was not looked into. All twelve ended `recorder_lost`, the `detail` being pyserial's "device reports readiness to read but returned no data". The bytes had been read, 0.5 s before the close, by a read that returned; the read that raised was a later one. A closed pseudo-terminal is not a pulled cable.
- **What the record costs a window**, run through `report` on synthetic traces of samples at 100 Hz ending `recorder_lost` and `internal_error`, window 1 s to 2 s, the cut line marked `cut` as `capture.py` now writes it, on the analyzer as it is after #39. Samples ending at 2 s: `valid_energy` false and `capture_lost_in_window` true with or without the cut line, and `error_records` 1 with it, 0 without. Samples running on to 3 s: `valid_energy` true and `error_records` 0 with or without it. `capture_cut_line` is false in all eight: the mark is excused only before an operator's ending. So the cut line changes no window's `valid_energy`. The eight runs were by hand; that a marked line before a failed ending counts is `test_it_is_not_excused_when_the_operator_did_not_end_the_capture` in `tests/test_capture_end.py`, added with #39.
- **Rebased onto #39 before merging**, which marks the cut line and came in while this was in review. The tests here now assert the mark on every ending. The mutations, the twelve consecutive runs, the pseudo-terminal runs and the five Python versions were all repeated after the rebase; the figures in this entry are the repeated ones.
- **The whole gate**: `python3 -m unittest discover -s targets/uno-q/tests` runs 194 tests in nine files: **PASS** on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **NOT PERFORMED**: unplugging a Pico 2. What pyserial raises then is a candidate (see issue #4's entry), and so is whether the bytes that arrived just before reach the host's buffer: if the failing read discards what it had read, they are lost inside pyserial and nothing here recovers them.
- **Not covered, by decision (D33)**: a reader thread that dies while writing a record writes no cut line, and a reader still inside a read `DRAIN_S` plus a second after the ending writes nothing.
- **Seen, fixed under #42**: on Python 3.9.6 and 3.11.15, `json.loads` of 2000 `[` characters raises `RecursionError`, which is not a `ValueError`; on 3.12.14, 3.14.8 and 3.15.2 it raises `JSONDecodeError`. `capture.py` turns only the second into a `parse_error`, so on the older two such a line ends the capture as an `internal_error`. Run through `capture.py` against the fake port on 3.9.6, 3.11.15 and 3.12.14, by hand, with a whole `mark` after the line: `internal_error` and no further record on the first two, `parse_error` then `mark` on the third. Synthetic input; no recorder output of that shape has been seen (#42).

## Structured refusals (issue #24)

2026-11-16 UTC. `targets/uno-q/host/analyze.py`, `host/capture.py` and `target/suspend.py` changed (D34). Python 3.15.2 on macOS. **No Pico 2 and no UNO Q was attached at any point**: everything below is against synthetic records and fakes, or against a pseudo-terminal where it says so. `suspend.py` as changed has not run on the board.

- **Before the change, with the tests written first.** `tests/test_window_rules.py` did not import: it asks `analyze.py` for `Refusal`, which did not exist. `tests/test_capture_trace.py`: 4 errors of 28, the three refusals raising through `main()` and the fake port left open. `tests/test_capture.py`: 2 failures of 11. `tests/test_suspend.py`: 9 failures and 1 error of 29. `tests/test_trial.py` passed, 19 of 19: its new test holds `trial.py` to reading a refusal as neither record, which it already did.
- **The scripts as they were, by hand**, from `origin/mainline` at `58ccb58`. `analyze.py` on a trace whose last line was `{"type": "sam`: exit status 1, nothing on stdout, a `json.decoder.JSONDecodeError` traceback. On a missing file: the same with `FileNotFoundError`. `suspend.py idle` as a user that is not root: exit status 1, nothing on stdout, `Run via sudo` on stderr.
- **After the change**: **PASS**, 213 tests in nine files, 19 more than before.
  - **Analyzer.** Through `main()` and through the script as a child process: a verdict is one JSON object with exit status 0, including one whose `valid_energy` is false; a refusal is one JSON object with exit status 2 and nothing on stderr. Shown for a missing mark (either end), a repeated mark, marks in the wrong order, a window holding one sample, a file that does not exist, a file that is not UTF-8, a last line cut short (the line number is reported), a line that is JSON but not an object, and a sample with no `p` (`internal-error`). Blank lines are skipped and still counted in the line number.
  - **Recorder.** An existing trace, empty or not, is `trace-exists` and is byte-identical afterwards; nothing is taken from the fake port, and the port is closed. A trace in a directory that does not exist is `trace-unwritable` and the directory is not created. A fake `Serial` that raises `SerialException` is `port-unavailable` and no trace file is created; one that raises `RuntimeError` is not caught by that name. As a child process against `tests/fake_serial/`: exit status 2, nothing on stderr, one JSON object and no `capture_end`.
  - **Target script.** Each of the three refusals is the only thing printed, with exit status 2, and names what was read: `mode-not-offered` carries `mem_sleep` and `state`, `mode-not-selected` the `mem_sleep` read back after the write. No write to `state` and no `sync` in any of them, as before. A fake kernel whose `state` write raises `OSError(22)` gives the before-record, then `suspend-failed` with the errno, exit status 1, and no after-record. As a child process, not root: exit status 2, nothing on stderr.
- **Proving the tests can fail (D5)**: 31 single-line mutations of the three scripts, one at a time: for example the status 0 or 1 where it is 2, the refusal printed to stderr, the two mark names swapped, the object check dropped, the line number off by one, the catch-all removed, the port left open, `'x'` to `'w'`, every serial-module failure taken for `port-unavailable`, each of `suspend.py`'s refusals dropped, `suspend-failed` given status 2. The suite failed on each: 31 of 31. A hand run, not a CI step.
- **Real pyserial, by hand, not in CI.** pyserial 3.5 in a scratch virtual environment, Python 3.15.2, a pseudo-terminal as the port, one run per case per file.

  | `capture.py` | Case | Exit status | stdout | stderr |
  | --- | --- | --- | --- | --- |
  | before | port `/dev/cu.nosuchport` | 1 | nothing | `SerialException` traceback |
  | after | port `/dev/cu.nosuchport` | 2 | `port-unavailable` | nothing |
  | before | trace exists | 1 | nothing | `FileExistsError` traceback |
  | after | trace exists | 2 | `trace-exists` | nothing |
  | before | trace in a missing directory | 1 | nothing | `FileNotFoundError` traceback |
  | after | trace in a missing directory | 2 | `trace-unwritable` | nothing |
  | before | a `mark`, then stdin closed | 0 | `mark`, `capture_end` | the command hint |
  | after | a `mark`, then stdin closed | 0 | `mark`, `capture_end` | the command hint |

  The existing trace was unchanged in both. The last pair is there because the port is now opened before the `with` statement that used to open it: a capture on pyserial's own `Serial` still records and ends as it did. A pseudo-terminal is not a Pico 2.
- **The whole gate**: `python3 -m unittest discover -s targets/uno-q/tests`: **PASS** on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **NOT PERFORMED**: `suspend.py` on the UNO Q. The refusals for `deep` recorded on 2026-11-16 were made by the script as it was. That the kernel's refusal reaches the changed script as an `OSError` from the write to `state` is read from those records (`OSError 22`), not measured again, and a trial through `trial.py` with the changed script has not been run. `capture.py`'s refusals against a Pico 2: what opening and then closing its port does to the recorder is not known.
- **Not covered, by decision (D34)**: a wrong command line is still argparse's usage message on stderr with exit status 2. A write to `mem_sleep` that raises in `suspend.py`, and `trial.py`'s `FileExistsError` for an existing output directory, are still tracebacks. A failure of `capture.py` once a capture has begun is a `capture_end` record, not a refusal (D27).


## A deeply nested line is a parse error on every Python (issue #42)

`targets/uno-q/host/capture.py` now catches `RecursionError` with `ValueError` when it parses a line, so a line nested too deeply for `json.loads` is a `parse_error` on Python 3.9 and 3.11 as it already was on 3.12 and later (REQ-005). Synthetic input only; no recorder output of that shape has been seen.

- **Test**: `test_a_deeply_nested_line` in `tests/test_capture_trace.py`, 2000 `[` and 2000 `{"a":`, each followed by a whole `mark`. The line is one `parse_error` with no `t_us`, the `mark` is kept, and the capture ends `stdin_closed`.
- **Mutation**: with `RecursionError` removed from the `except`, the test fails on Python 3.11.
- **The whole gate**: `python3 -m unittest discover -s targets/uno-q/tests` ran 195 tests before rebasing onto #24: **PASS** on Python 3.11, 3.12 and the system `python3` on macOS; after it, 214 tests: **PASS** on the system `python3` only.
- **NOT PERFORMED**: Python 3.9.6, 3.14.8 and 3.15.2, which are not installed on the machine this was done on; the CI job runs one Python. The fix is by the exception's type, which is the same on every version, but the test has not been seen to pass there.

## The recorder with no power sensor, and the window with no samples (issue #31, the code half)

2026-11-16 UTC. `targets/uno-q/firmware/pico2/main.py` and `targets/uno-q/host/analyze.py` changed (D36). Python 3.15.2 on macOS. **No Pico 2, no INA228 and no UNO Q was attached at any point, and the operator has no Pico 2 on the bench.** Nothing below is a measurement.

- **`firmware/pico2/main.py`: NOT RUN.** Not under MicroPython, not on a Pico 2, in either mode, by anything. That is unchanged since the import.
- **What was executed in its place**: the file's source, compiled and executed by CPython, with stand-ins for everything it takes from MicroPython (`tests/test_recorder_modes.py`). `machine.Pin` is a fake whose input levels a script of timed actions sets and whose output writes are logged. `machine.I2C` is a fake in three forms: an INA228 that answers with the register values SLYS021A gives and two made-up conversion codes, a device that answers every read with zero, and a bus on which every transfer raises `OSError(5)`. `time.ticks_us`, `ticks_diff`, `sleep_us` and `sleep_ms` are a fake clock that moves only when the script reads it or sleeps, 7 µs per read, and whose counter wraps at 2^30 half a second into every run. `select.poll` and `sys.stdin` hand over typed characters. The no-sensor mode is the committed source with its one `SENSOR = True` line changed to `SENSOR = False`, the edit an operator makes; a test holds the committed file to `True`.
- **Shown by that, about the script's logic and nothing else** (14 tests):
  - No-sensor mode: the first record is `start` with `"sensor": false`, the input levels and no shunt, period, offset or gain, whichever fake is on the bus. No `sample` and no `acq_error` in 1.5 s of fake time. The bus is never opened, no transfer is made, and GP4 and GP5 are not claimed. Edges set on GP16, GP17 and GP18 come out as `event` records in order, each within 2 ms of fake time of when it was set, through the counter's wrap. `MARK` gives a `mark`. `ARM_PICO 1000` gives its mark, GP15 high about 1000 ms later for about 200 ms, both `external_assert` events, and (the fake tying GP17 to GP15, as selector position A does) one `wake` rising edge. `ARM_MCU` gives GP14 high for about 200 ms and GP15 untouched. A second arm while one is pending, a delay out of range and an unknown word are each a `command_error`.
  - Normal mode, the file as committed: on the bus where every transfer raises, the script ends on that `OSError`; on the device that answers zero, on `RuntimeError: INA228 identity mismatch`. In both, nothing at all is printed, so there is no `start` claiming either mode and no event or mark from a recorder that carried on, and neither output pin is driven. With the fake INA228: `start` with `"sensor": true` and the constants, 95 to 101 consecutive `sample` records in a second of fake time, and the event and mark among them. The 5 V, 1 A and 5 W in those samples are the script's arithmetic on the fake's codes.
  - The records the no-sensor run emits, with a heartbeat edge set every 250 ms and one `ARM_PICO`, passed to the analyzer between two marks: `energy_measured` false, `valid_continuity` true, 9 heartbeat edges, longest gap 0.25 s, one wake edge 1.2 s before the end.
- **Not shown, and not claimable from it**: that MicroPython accepts the file (syntax was not checked against a MicroPython build; the added lines use nothing the file did not already use); what a Pico 2's I2C bus raises with no sensor on it, which the `OSError(5)` only guesses at; that the tick counter wraps at 2^30 there; any timing, including how often the loop polls its pins in either mode; USB CDC input and output; and that `Pin` and `select.poll` behave as the fakes do. The traceback a stopped recorder prints reaches the host as lines `host/capture.py` records as `parse_error`; that path was not exercised.
- **The analyzer, synthetic records only** (22 tests in `tests/test_continuity_only.py`). A hand-written no-sensor trace, 20 s window: a verdict with exit status 0, `energy_measured` false, `valid_energy` false, `samples` 0, and `null` for `energy_j_covered_only`, `mean_w_covered`, `median_w`, `min_v` and `max_i`; 81 heartbeat edges, longest gap 0.25 s, one wake edge and its time to the end. A stopped heartbeat and a boot edge are reported, and the record is still whole. A window of a sensor trace that holds no sample gets the same nulls. One sample alone is still `too-few-samples`. `valid_continuity` is false for a `parse_error` in the window, a `start` record in it, and a capture that was lost or truncated at or before the window's end; true for either outside the window, for each operator ending, with the line an operator's ending cut, and with an `acq_error`, which costs `valid_energy` alone. A window with samples reports `energy_measured` true and the same continuity rule.
- **One existing test changed.** `test_window_rules.py` asserted `too-few-samples` with `samples` 0 for an empty window; that case is removed there and is a verdict in the new file. `test_analysis.py` is still as received.
- **Proving the tests can fail (D5)**: 28 single mutations, one at a time. In `main.py`: the bus opened in no-sensor mode; a failed probe turned into no-sensor mode, two ways; the identity check always made; `start` claiming the sensor, or carrying the calibration constants, in no-sensor mode; `sensor` dropped from the normal `start`; the acquisition reached, or a zero sample emitted, in no-sensor mode; the committed constant false; events not emitted; the pulse halved. In `analyze.py`: an empty window refused; one sample not refused; an empty window valid; zero in place of null for each of the five fields; `energy_measured` always true; `valid_continuity` without the ending, without the records, counting `acq_error`, without `parse_error`, without `start`, without the cut-line exception; the record types ignored. The suite failed on each: 28 of 28. A hand run, not a CI step.
- **The whole gate**: `python3 -m unittest discover -s targets/uno-q/tests` runs 250 tests in eleven files, rebased onto #42 and #46: **PASS** on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured.
- **NOT PERFORMED**, the bench half of #31: the low-current wiring, the VOL_DOWN checks before Q1 touches JCTL (#18, #7), the sketch bring-up (#9), the `evtest` key check (#10), any trial, and the recorder's first run on a Pico 2. No trace from a recorder exists, with or without a sensor.
- **A limit of `valid_continuity`, by reading**: the recorder polls its pins, so a pulse that begins and ends between two polls leaves no record, and a no-sensor trace has no sample sequence to show a stalled loop. The poll interval is not measured (#8). The sketch's shortest features are 200 ms and 250 ms; that the interval is far shorter is expected from the source and is a candidate.

## The STM32 wake sketch, compiled and uploaded (issue #9)

2026-11-16 UTC, unit `2707241677`, on the snapshot gate of #15 (snapshot on file; the full STM32 flash read-out is `~/edge-efficiency-lab-backup/2707241677/2026-11-15T2237Z/stm32u585-flash-0x08000000.bin`, 2097152 bytes, SHA-256 `d7e482ac4c8d4a5e0fd858f0f25d223372a9f4ac2165bdf4df6ac21d798e2037`, matching that directory's `SHA256SUMS`). `targets/uno-q/firmware/uno_q_wake/uno_q_wake.ino`, unmodified.

- **Core**: `arduino:zephyr` 1.1.0, with `arduino-cli` 1.5.1 on the macOS host. The first `core install` failed on `Library 'Arduino_RouterBridge@0.4.4' not found`; it succeeded after `arduino-cli lib update-index` and `core update-index`.
- **FQBN and option that built**: `arduino:zephyr:unoq:wait_linux_boot=no` (menu "Startup mode", value "Immediate"; the board details list `yes` = Wait for Linux, `no` = Immediate, `app` = Wait for App).
- **Compile**: **PASS**, 75492 bytes of 786432 program storage, 31021 bytes of 262144 dynamic memory. `uno_q_wake.ino.elf-zsk.bin` SHA-256 `8b847e8b5d2c8eb360fd7680080bb54d0ae9a9d8f248f6faf452f2c30c3eb135`.
- **Upload**: **PASS as far as the tool reports**, exit 0, over the USB-C link with `arduino-cli upload -p /dev/cu.usbmodem27072416772 --fqbn arduino:zephyr:unoq:wait_linux_boot=no --input-dir <build dir>`. The board's own OpenOCD (SWD, linuxgpiod adapter) found an STM32U57/U58xx, TrustZone off, RDP level 0, 2048 KiB dual-bank flash, wrote the image and shut down.
- **Not observed, NOT PERFORMED**: no Pico 2 recorder and no DMM or scope were attached to the board, so none of these has been seen: D3 toggling and its measured period (needed to set `max_heartbeat_gap_s`), D5 high for the first second, one D2 pulse of 200 ms 20 s after a falling edge on D4, no arm with D4 low at boot, and the heartbeat starting before Linux has booted. An upload that exits 0 shows that the image was written, not that it runs. The bench half is tracked in #48.
- **Not shown**: restoring the stock sketch from the saved flash image, and the stock-Linux reflash procedure (#15). `docs/IMPLEMENTATION_PLAN.md` asks for both before any further change to the board; the upload was made before either was done, on the strength of the read-out above alone. The read-out has never been written back.

## The host orchestrator for trial cycles (issue #14, the orchestrator only)

2026-11-16 UTC. `targets/uno-q/host/cycle.py` and `targets/uno-q/tests/test_cycle.py`, both new (REQ-025, D37). Python 3.15.2 on macOS. **The orchestrator has run against the fake only.** No adb command was run while it was written or tested, by it, by its tests or by hand, and no board was reached: the one unit on the bench was in use by another session. Nothing below is a statement about what the UNO Q, its `sudo` or adb does.

- **What stands in for the board and for adb**: `FakeHost` in the test file, in place of the one class through which `cycle.py` runs a command, sleeps, reads the clock and reads the environment. It answers `adb devices`, `adb -s <serial> shell` and `adb -s <serial> pull`. Its board leaves the list 25 s after a start command and is back 70 s after it; its trial record is three lines with a verdict of the shape `target/trial.py` writes; its clock moves only when the run sleeps or runs a command. Those figures are made up. The fake accepts the start command only when its stdin is the password and a newline.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 296 tests in twelve files, the 250 before and these 46, on Python 3.15.2, 3.14.8, 3.12.14, 3.11.15 and 3.9.6 on macOS. `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured.
- **A completed run, on the fake**: three cycles asked for give three start commands, three `trial` lines, three directories each holding a `trial.ndjson`, `stopped` `completed`, `pass` true and exit status 0. Each line is in `cycles.ndjson` before the next start command is issued. The start command is one string that splits into `sudo -S -p '' systemd-run --collect python3 <trial.py> <mode> --out <remote>/<name> --alarm-s N --observe-s N --reboot-if-usb-lost`, with a remote directory that has a space in it quoted. Every command but `adb devices` carries `-s <serial>`, and every command has a time limit greater than zero and no longer than the trial's.
- **Each stop condition fires, on the fake, at the second of five cycles**, with two cycles attempted, one passed, no third start command and exit status 1:
  - a verdict that is not a pass: `verdict_fail`, with the failed checks named and the record kept. `pass` of null, 1, `"true"` and `"pass"` are each not a pass;
  - the board does not come back: `timed_out`, `phase` `wait_return`, `device_returned` false, `timed_out` true in the summary, given up between 120 and 123 s of a 120 s limit, and no command issued with no time left;
  - the board never leaves adb: `timed_out`, `wait_drop`. An `adb devices` that fails every time is not read as the board leaving and ends the same way;
  - the start command or the pull does not return: `timed_out`, `start` or `pull`. A board seen back only after the limit is not pulled;
  - the start command exits non-zero: `start_failed` with its output. A wrong password ends the run at the first trial this way;
  - the pull fails: `pull_failed`. A record with no verdict line, and a directory with no `trial.ndjson`: `no_verdict`;
  - Ctrl-C: a summary with `stopped` `interrupted`, the cycle under way counted as attempted.
- **The bound**: 1, 2 and 5 cycles give exactly that many start commands. A missing `--cycles`, 0, a negative number, 1001 and a word are each refused by the parser with exit status 2; so are a time limit that is infinite, not a number, negative, or not longer than the alarm plus the observation, a poll interval of 0, and a serial with a `/` or a space in it. With a clock that never moves and a board that never leaves, the run still ends, `timed_out`, in under 60 commands.
- **Settling**: 10 s by default and 45 s when asked, from the pull's return to the next start command; none after the last trial or a failed one.
- **The password**: it is in the stdin of the start command and of no other, and in no argument. It is in nothing written under the output directory and not on stdout, including when the fake's `sudo` repeats it in its error message (the record holds `[redacted]`) and when the runner itself raises with it in the message (`internal-error`). An unset or empty variable is `password-env-unset` with no command run and no directory made, and the refusal does not repeat the option's value. `--password` and `--sudo-password` are refused: found while writing the test, argparse had taken `--password X` for `--password-env X`, and abbreviations are now off.
- **Refusals**: an existing output directory is `out-exists` with no command run, not even `adb devices`, and its contents untouched; a path that cannot be made is `out-unwritable`; a failing `adb devices` is `adb-unavailable`; a serial not listed, or listed `offline` or `unauthorized`, is `device-not-found`. After the last three no output directory is left. `AB123` is not `AB12`.
- **The real `Host` class, on commands that are not adb**: a child's exit status, output and stdin; a time limit that ends a 30 s sleep; a program that does not exist; and that a command given nothing to send does not read this process's stdin. And `cycle.py` as a child process with a `PATH` that holds no adb: `password-env-unset`, `adb-unavailable` and `out-exists`, each one JSON object, exit status 2, nothing on stderr.
- **Proving the tests can fail (D5)**: 61 single mutations of `cycle.py`, one at a time: for example one cycle more than asked, no stop after a failure, any truthy `pass`, each timeout and each failure not acted on, a board that did not return taken as returned, the count of polls replaced by `while True`, no settling and half of it, the password in the command or not on stdin, no redaction, abbreviations allowed, the output directory reused, any line that starts with the serial taken as present, the command's words not quoted, the line not written or the file truncated each time, `pass` or the exit status always good. First run: 60 mutations, 55 failed the suite. Of the five that did not, three got a sharper test (a command issued after the time was up; a child that inherits stdin; the settling time, which was then made one plain wait), one was a doubled check on the output directory, which was removed, and one is equivalent (`is want` to `== want`: `None == False` is false in Python). Last run: 61 mutations, 60 failed, and the equivalent one. A hand run, not a CI step.
- **NOT PERFORMED**: any run against the UNO Q or against adb. Not shown, and candidates until one is made with an operator present: that `adb shell` hands its stdin to `sudo -S` on this image; that `adb shell` returns the remote exit status; that `adb devices` stops listing the board during a trial and lists it again as `device` after the reboot, as the hand loop of 2026-11-16 saw; that `adb pull` of a remote directory to a path that does not exist creates it with the files directly inside; and that 300 s, 10 s and 2 s are suitable defaults. The time the board takes to return has not been recorded.
- **Not provided, open in #14**: the recovery control for a board that does not return. The orchestrator reports `timed_out` and leaves the board as it is. Also open there: health assertions beyond `trial.py`'s Linux-side checks, and a control path with no password.
- **Not covered**: a trial that times out before the board leaves adb is not pulled; two runs against one board at once; and the gate of #15, which nothing here checks.

## SSH over Wi-Fi as the control path, and one trial through it (issue #27)

2026-11-16 16:30 UTC, unit `2707241677`, same image. The operator joined the board to a WPA2/WPA3 network with `nmcli`; the SSH server was then enabled. It had no host keys and refused to start until `ssh-keygen -A` was run. One public key was installed for `arduino`. These are changes to the board and are listed on issue #15.

- **One s2idle trial started over SSH, without the reboot option** (`2026-11-16T163001Z-s2idle-rtc20-wifi`, record in `targets/uno-q/trials/`): verdict `pass`, same boot ID, 19.7 s suspended. It ran the copy of `trial.py` already on the board, which predates the `wrapper_completed` and `sleep_selection_restored` checks.
- **SSH answered again after the resume: MEASURED, once.** The host's poll log is `host-poll.txt` in the trial's directory: no answer at 14 s and 25 s after the trial was started, an answer at 35 s and at each of the 11 polls over the following 71 s. The trial's own record has `same_boot` true.
- **The USB device port stayed lost**, as in every earlier trial: `not attached` at the end, and no adb.
- **What this changes**: a trial no longer needs a reboot to get its control path back, and the suspend counters survive it.
- **Not shown**: more than one trial; how long after resume the link takes to return, beyond "between 25 and 35 s after the start of a trial with a 20 s alarm"; whether it survives a longer sleep or a lease renewal; anything with the board on header power. The board has a DHCP address and answers to no mDNS name (`avahi-daemon` is inactive), so the address can change.
- `targets/uno-q/host/unoq-ssh.sh`: run by hand with an explicit address, with the remembered address, and with no address (exit 2 and a message). An explicit address is not remembered; only one read from the board over adb is, per board. The host key is recorded per board on first contact (`HostKeyAlias`), so a changed address does not need a new confirmation; that a changed key is refused was not tried. It has no automated test, and `shellcheck` was not available.

## One write per suspend request (issue #52)

2026-11-16 UTC. `targets/uno-q/target/suspend.py` changed, an imported file (D25, D38). Python 3.15.2 on macOS. **No UNO Q was attached and no command was sent to one**: a measurement run had the bench's one board. Everything below is against the fake kernel in `targets/uno-q/tests/test_suspend.py`, or against a temporary file and a pipe where it says so. **The changed script has not run on the board.**

- **The defect, as read from the board's records.** Each of the four refused `deep` trials of 2026-11-16 shows two `PM: suspend entry (deep)` lines and `fail` at 2 (above, and `targets/uno-q/trials/`). The single write from a shell that showed one entry and `fail` at 1 is reported in a comment on #28; no record of it is in this repository, so here it is a report, not a trace.
- **The cause, on the host.** `Path.write_text` opens the file buffered. Python's own `io.TextIOWrapper` over `io.BufferedWriter`, over a file object whose `write` always raises `OSError(22)`: the `with` block raised that error and the file object had received **2** writes, one at the flush and one when the buffered writer was closed. Python 3.15.2 only; the Python on the board's image was not tried.
- **The fake kernel** now counts every write it receives, refused ones included, and can refuse a write to `mem_sleep` as well as one to `state`. It is reached two ways: through `os.open`, `os.write` and `os.close`, replaced for the duration of each test, where one `os.write` is one write; and through `Path.write_text`, where the fake supplies only the unbuffered file and Python's buffered objects are left as they are. The fake's `os.open` accepts `O_WRONLY` alone and a file that exists.
- **Before the change, with the tests written first**: 3 failures of 33 in `test_suspend.py`. The fake kernel received `('state', 'mem\n')` twice and `('mem_sleep', 'deep\n')` twice, and no descriptor was opened. A fourth new test, which makes a refused `write_text` against the fake directly and expects 2 writes, passed: it is what shows the other three can fail.
- **After the change**: `python3 -m unittest discover -s targets/uno-q/tests`, 300 tests, **PASS**; `test_suspend.py` 33 of 33. A suspend the fake kernel refuses reaches it once, its `fail` counter reads 1, the script still prints `suspend-failed` after the before-record with exit status 1, and the descriptor is closed. A selection the fake kernel refuses reaches it once, and nothing is written to `state`. Accepted writes are unchanged: `mem_sleep`, then `sync`, then `state`, one each.
- **Proving the tests can fail (D5)**: 6 single mutations of the changed lines, one at a time: each of the two writes put back to `write_text`, `O_CREAT` added to the flags, the descriptor not closed, the write made twice, and the text written without encoding. The suite failed on each: 6 of 6. A hand run, not a CI step.
- **The new function by hand, off the fake**: on a temporary file it writes the text; on a path that does not exist it raises `FileNotFoundError` and creates nothing; on the write end of a pipe whose read end is closed, a write the real kernel of the host refuses, it raises (`BrokenPipeError`) and the descriptor is closed afterwards. That is macOS refusing a write to a pipe, not Linux refusing one to `/sys/power/state`.
- **NOT PERFORMED**: `suspend.py` as changed on the UNO Q. Not shown, and candidates until a refused `deep` trial is run with it: that the kernel log then shows one `PM: suspend entry (deep)` and `fail` rises by 1; that the refusal still reaches the script as `OSError 22` from the one write; and that a successful s2idle suspend behaves as it did, the write returning after resume. The copies of `suspend.py` already on the board are the script as it was.
- **Not changed**: a write to `mem_sleep` that raises is still a traceback (D34). `target/trial.py` and `target/snapshot.py` write to `/sys` with the same `write_text` (#54). The file is opened without `O_TRUNC`, which `write_text` passed; that this makes no difference to a sysfs attribute is taken from how such attributes work, not measured. A short write is not checked for.
- **The earlier records stand as recorded**: the `fail` of 2 in the four `deep` trials counts two requests, both made by the script. "What issues the second attempt", left open in the account of those trials above, is answered by the host run in this section, not by a new measurement on the board.

## The board on 2026-11-16: endurance, continuity, deep, and the flash write-back (issues #12, #13, #14, #15, #28)

Unit `2707241677`, Debian 13.2, kernel `6.16.7-g0dd6551ae96b`, powered over USB-C from a Mac, controlled over adb and over SSH on Wi-Fi. **No fixture**: no INA228, no Pico 2, nothing on the headers. Nothing below is a power figure, an observed pin, or an observed wake pulse. Records are in `targets/uno-q/trials/`, named in each item; full trial directories and journals are on the bench host.

### Endurance through `host/cycle.py` (issues #13, #14)

- **`cycle.py`'s first runs against a board**, with the merged `target/trial.py`, s2idle, a 20 s RTC alarm, a reboot after each trial to restore adb.
- **10 of 10 pass** (`cycle-2026-11-16T170318Z-s2idle-x10`): suspended 19.5 to 20.2 s, median 19.7 s; back on adb 60.0 to 62.7 s after the start of each trial.
- **100 of 100 pass** (`cycle-2026-11-16T171521Z-s2idle-x100`), two hours, unattended: suspended 19.4 to 20.5 s, median 20.0 s; back on adb 60.0 to 62.4 s. The run did not stop early and nothing timed out.
- **What a pass is here**: `trial.py`'s Linux-side verdict (the script exited zero, an after-record, the same boot ID, a positive suspended time, the success counter up by one, the failure counter unchanged). It is not AC-003 or AC-005, which need the wake pulse and an energy window. Each trial is followed by a reboot, so this is 100 suspends on 100 fresh boots, not 100 consecutive suspends on one boot. As SPEC says of 100 of 100, it is preliminary evidence, not proof of reliability.
- **Not run**: the negative controls of #13, and `cycle.py`'s stop conditions on a board (a failing or non-returning trial has run against the fake only).

### The STM32 through an s2idle suspend (issue #12, the continuity question)

- **Method.** A scratch variant of the wake sketch (`eel_continuity.ino` in `continuity-2026-11-16T191835Z`, SHA-256 of the uploaded `elf-zsk.bin` `f804876007f0a8071d3d3597ff0a81236b39a9e3753bde9a39816036d748f764`) keeps a block in RAM: two magic words, `millis()` at the last loop pass, and a loop counter. A script on the board found the block by scanning SRAM through the board's own OpenOCD and read it before and after each of five s2idle trials, **without halting or resetting the core**. Linux's `CLOCK_BOOTTIME`, which counts suspended time, was read with each.
- **Awake check**: over three intervals of about 3.1 s the microcontroller's `millis()` advanced 0.998 to 1.000 ms per Linux millisecond. This check was read from a terminal and is not in a committed file.
- **Result, 5 of 5** (`probe.txt`):

| Trial | Linux elapsed | STM32 `millis()` elapsed | Difference | Linux suspended | Loop passes per second |
| --- | --- | --- | --- | --- | --- |
| 1 | 26824 ms | 26800 ms | -24 ms | 20.04 s | 909 |
| 2 | 26983 ms | 26964 ms | -19 ms | 20.11 s | 909 |
| 3 | 26825 ms | 26835 ms | +10 ms | 19.98 s | 909 |
| 4 | 26851 ms | 26739 ms | -112 ms | 19.99 s | 909 |
| 5 | 26946 ms | 27038 ms | +92 ms | 20.15 s | 909 |

- **What this shows**: across intervals of which Linux spent about 20 s suspended, the STM32's clock advanced by the whole interval, never went backwards, and its loop ran at the same rate throughout. **In s2idle, on USB power, on this unit, the STM32 kept executing and was not reset.**
- **What it does not show**: the pins (the heartbeat on D3 was not observed); anything about `deep`, which this image cannot enter; behaviour on header power; and the STM32 waking Linux, which needs the wake wiring.
- **A flaw in the probe, kept in the record**: its fifth word, a complement of the tick word meant to expose a torn read, reads `torn` on every line. The reader takes five separate reads milliseconds apart, so the tick has always moved on. The word proves nothing either way and is ignored above (#55).
- The differences of up to 112 ms are the spread of the two reads around each trial, each taken through a bit-banged debug port; they are not a measurement of clock drift.

### `deep`, narrowed (issue #28)

- **One write is one refusal** (`2026-11-16-deep-single-write`): one `echo mem > /sys/power/state` with `deep` selected gives `write error: Invalid argument`, `fail` 0 to 1, `last_failed_errno: -22`, one new `PM: suspend entry`. The two entries per trial seen earlier were `suspend.py` writing twice (#52, since fixed).
- **The firmware reports the call as supported**: `/sys/kernel/debug/psci` read PSCIv1.0 with `SYSTEM_SUSPEND is supported`; that read was taken from a terminal and is quoted on issue #28, not in a committed file. The refusal follows `psci: CPUn killed` for CPUs 3, 2 and 1 and precedes any suspended time, with no failed device or step. **Likely, not shown**: that the firmware returns invalid-parameters to the system-suspend call.
- On that attempt the USB device port was lost (`udc: not attached` in the record).

### Writing the STM32 flash back (issue #15)

- **Before**: the `issue-9` droid's upload had replaced the stock firmware (PR #49). A full read of the flash as it then was is saved on the bench host (SHA-256 `3508bfffe439c7e986288f4af993eda5c9d620899ea2f0d048b8428829701945`); it differs from the stock image in 84 of 512 4 KB blocks, in the Zephyr core region as well as the sketch region.
- **First attempt: FAILED** (`2026-11-16-stm32-flash-writeback/writeback-stock.log`). The whole 2 MB stock image in one `flash write_image erase` after `reset; halt`, the sequence the board's own `arduino-flash.sh` uses: the erase completed, then `timeout waiting for algorithm` and `block write failed` at offset 0. The log's read-back hash matches neither image; the flash was fully erased. **The microcontroller had no firmware for about ten minutes.**
- **Second attempt: PASS.** After `reset halt`, the two regions that hold data were written separately onto the blank flash, each followed by `verify_image`: 237568 bytes at `0x08000000` and 49152 bytes at `0x080F0000`. A full re-read was byte-identical to the stock image. The trace is `2026-11-16-stm32-flash-writeback/readback-files.txt`: the sizes, modification times and SHA-256 of the image and of both read-backs as they lie on the board, and `cmp` of each read-back against the image, taken from those files three hours later. The read-back after the first attempt is all `0xFF`; the one after the second has the stock image's hash, `d7e482ac4c8d4a5e0fd858f0f25d223372a9f4ac2165bdf4df6ac21d798e2037`. Both read-back files are also on the bench host under `~/edge-efficiency-lab-backup/2707241677/2026-11-16-flash-writeback/`. **Not in a trace**: the write and verify commands of the second attempt, which were typed and whose output was in `/tmp` on the board and is gone; they are quoted on issue #15. That the core ran afterwards was read from a terminal.
- **Not established**: why the first form failed, and whether the second form works from a flash that is not already blank. It is shown once.
- **State now**: the continuity sketch above was uploaded afterwards, so the board is **not** on stock firmware as this is written.

## The Bridge: arming, continuity and a wake with no wiring (issue #57)

2026-11-16 20:50 to 21:00 UTC, unit `2707241677`, same image, USB power, no fixture. A scratch variant of the wake sketch, `eel_bridge.ino` (uploaded `elf-zsk.bin` SHA-256 `c80f0be6362651236577f8a2e8813d3c86dfd52d4811ca191ae4ffa139fca9bf`), adds four RPCs over the Arduino Bridge (`Arduino_RouterBridge` 0.4.4): `eel_millis`, `eel_loops`, `eel_fired`, and `eel_arm(delay_ms)`, which starts the one-shot countdown. When the countdown fires the sketch pulses D2 as before and sends 20 Bridge notifications 50 ms apart. A scratch client on the board, `rpc.py`, speaks MessagePack-RPC to the router's Unix socket. Sketch, client, scripts and records are in `targets/uno-q/trials/bridge-2026-11-16T205136Z/` and `bridge-2026-11-16T205559Z-repeat/`. **This is not the independent sketch**: it depends on the Bridge, and nothing here observed a pin.

- **RPC round trip, board awake** (`awake-rpc.txt`): calls answered in 6 to 8 ms; an unknown method returned a structured error.
- **Arming over RPC, board awake**: `eel_arm 3000` returned 1 and `eel_fired` read 1 four seconds later. An out-of-range delay returned 0. The D4 arm line was not involved.
- **Eight s2idle trials with a 60 s RTC alarm as the backstop**, each through `target/trial.py`, each with `eel_millis` and `eel_fired` read over RPC before and after:

| Trial | Armed over RPC | `ttyHS1` wakeup | Linux suspended | Linux elapsed | STM32 `millis()` elapsed | `eel_fired` |
| --- | --- | --- | --- | --- | --- | --- |
| A | no | disabled | 60.30 s | 67297 ms | 67229 ms | 1 to 2 |
| B | 20 s | disabled | 60.29 s | 67474 ms | 67416 ms | 2 to 3 |
| C | 20 s | **enabled** | **19.17 s** | 26457 ms | 26435 ms | 3 to 4 |
| B1 | 20 s | disabled | 59.80 s | 67009 ms | 66941 ms | 4 to 5 |
| C1 | 20 s | **enabled** | **19.21 s** | 26407 ms | 26387 ms | 5 to 6 |
| C2 | 20 s | **enabled** | **19.24 s** | 26429 ms | 26402 ms | 6 to 7 |
| C3 | 20 s | **enabled** | **19.24 s** | 26398 ms | 26375 ms | 7 to 8 |
| B2 | 20 s | disabled | 60.14 s | 67398 ms | 67342 ms | 8 to 9 |

- **The STM32 woke Linux from s2idle with no wiring: MEASURED, 4 of 4.** With the `power/wakeup` attribute of the router's UART (`ttyHS1`) set to `enabled`, Linux resumed about 19.2 s into a suspend whose RTC alarm was set for 60 s, each time. With the attribute at its default, `disabled`, and the same burst sent, Linux slept until the RTC alarm, 3 of 3 (and once more with no burst). The attribute is the only thing that differs between the B and C rows.
- **The countdown fired while Linux was asleep**: `eel_fired` rose by one across each armed trial, including the three where Linux did not wake.
- **Continuity, a second way**: `millis()` read over RPC advanced by the whole elapsed interval in all eight trials, within 70 ms, across suspends of 19 and 60 s. This agrees with the debug-port reading above and does not use the debug port.
- **The Bridge link survived every resume**: the three calls after each trial all answered.
- **Not shown**: which of the 20 notifications woke Linux, or how long after the first byte; the wakeup-source table shows no event counted against `ttyHS1` (`C.wakeup_sources.txt`), so that the UART was the wake source rests on the B and C comparison and not on the kernel's own accounting. A wake through VOL_DOWN (GPIO36), which is the path the procedure specifies. Anything on header power. Trial A's `eel_fired` rose from 1 to 2 because of a second `eel_arm` sent by mistake before the trials began: the sketch accepts a second arm while one is pending and fires it after the first, which is a defect of the scratch sketch.
- **A caution for the next reader**: enabling the attribute is a runtime change, and the script put it back to `disabled` after each run (`log.txt`). It is not in the default-configuration snapshot's restore set unless it was enabled when the snapshot was taken; `target/snapshot.py` records and restores every `power/wakeup` attribute, so a dry-run compare shows it.

## The probe, the arm and the UART wakeup as tools (issues #55, #57)

2026-11-16 UTC. New: `targets/uno-q/target/mcuprobe.py`, `target/bridge_rpc.py`, the sketch `targets/uno-q/firmware/uno_q_wake_bridge/uno_q_wake_bridge.ino` and three test files. Changed: `target/trial.py`, and `firmware/uno_q_wake/uno_q_wake.ino`, an imported file (D25), which gains the probe block and nothing else (SPEC REQ-026 to REQ-029, D39). Python 3.15.2 on macOS. **No UNO Q was attached and no command was sent to one**: no adb, no SSH, no upload, no OpenOCD. **The new scripts and options have run against fakes only, and the sketches were compiled, not run.** The operator runs them on the board after the merge. Nothing below is a measurement of the board.

- **Compile, `arduino-cli` 1.5.1, `arduino:zephyr` 1.1.0, FQBN `arduino:zephyr:unoq:wait_linux_boot=no`**: both **PASS**.
  - `uno_q_wake.ino` with the probe block: 75588 bytes of 786432 program storage, 31069 bytes of dynamic memory (75492 and 31021 without it, above). `uno_q_wake.ino.elf-zsk.bin` SHA-256 `2719a70cbafc723b51ce86f047cad3c5720e97d895d88d8e9d66e3d8f6473090`.
  - `uno_q_wake_bridge.ino`, with `Arduino_RouterBridge` 0.4.4, `Arduino_RPClite` 0.3.1 and `MsgPack` 0.4.2: 91164 bytes and 36493 bytes. `uno_q_wake_bridge.ino.elf-zsk.bin` SHA-256 `5acee8db5fb9697fc9e2d2786019f46851f34c8df2e60d5724c70ae76b139690`. The first compile failed: `push_back` of a `volatile` word into `MsgPack::arr_t`; each word is now copied first.
  - **Not shown**: that either sketch runs, keeps its block where a scan finds it, answers over the Bridge, or that `eel_state`'s array reaches Linux as a MessagePack array of six integers. That `provide_safe` calls are answered in the loop thread, and so see the block whole, is read from the library's `bridge.h`, not observed.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 369 tests in fifteen files, the 300 before and 69 new, on Python 3.15.2, 3.14 and 3.11 on macOS. On 3.9.6 the new files and every other file pass, but the run does not finish: `test_suspend.py`'s `test_the_fake_receives_a_refused_buffered_write_twice` hangs on 3.9 with `test_suspend.py` and `suspend.py` unchanged from `mainline` (#59). `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured.
- **`bridge_rpc.py`, against a fake router** (`test_bridge_rpc.py`): a Unix socket in a temporary directory that reads one request and sends what the test gives it. The three replies recorded on the board (`raw` in `bridge-2026-11-16T205136Z/`) decode as recorded. Every value round-trips through the encoder and decoder, across each integer width and the string and array lengths. Every proper prefix of a reply is reported as cut short, never as a shorter value; the scratch `rpc.py` sliced strings unchecked and would have returned a shorter one. Each failure is named: no socket (`connect`); a closed connection with no byte (`closed`) or part of a reply (`truncated`); a reply that stops coming or trickles past the deadline (`timeout`); bytes that are not MessagePack, a value that is not `[1, msgid, error, result]`, and a reply that grows without completing (`malformed`); another request's reply (`mismatched-id`); a connection that breaks after it was made, before or during the reply (`closed`, `truncated`, never `connect`); and the router's error for an unknown method (`remote-error`). `state()` refuses a reply that is not six integers, has another layout or variant, or an unknown arm state; `arm()` maps 1, 0 and -1 and refuses any other answer.
- **`mcuprobe.py`, against a fake OpenOCD** (`test_mcuprobe.py`): an SRAM image written out for `dump_image`, and `mrw` reads answered with a clock that moves 2 ms per read. The read is one OpenOCD run with the tick word first and last and no `halt` or `reset`; the scan keeps only word-aligned pairs of the two fixed words; `locate` keeps the copy whose tick moves and refuses none (`probe-not-found`) or two (`probe-ambiguous`). Each bad reading is named: `magic-mismatch`, `layout-mismatch`, `variant-unknown`, `bracket-backwards`, `bracket-too-wide`, `no-reading`, `openocd-failed` (a non-zero exit, a timeout, a dump of the wrong size). Its own `run_command` was run on real child processes: an exit status with both streams, a program that does not exist, and a timeout. The OpenOCD command lines are the scratch `probe.sh`'s; they are not run here.
- **`trial.py`'s options, against the fakes** (`test_trial_mcu.py`, on `test_trial.py`'s `FakeTarget`): with no option, the checks, the verdict's keys and the start record are as before, and nothing new is touched. With every option, 13 more checks pass, in the order: debug-port probe located and read, RPC probe read, UART attribute set, arm, RTC alarm, suspend, then after the observation the two probes again and the attribute put back. **Each new check fails in a test**: each clock check alone (600 ms ahead, 700 ms behind, backwards with a wide tolerance), a clock that restarted (both clock checks), an unreadable after-reading, a countdown that did not fire or fired twice, a Linux that slept to the backstop, a control that woke, and an attribute that could not be put back. **A probe, an arm or an attribute asked for and not had stops the trial before the alarm and the suspend**: an unreadable or unfound debug probe, an unanswered RPC probe, a second arm refused, an attribute that does not take, no router process, two router ttys, an unreadable attribute. Each fails, names its check and `stopped_before_suspend`, and leaves the attribute and `mem_sleep` as found. A failure of the wrapper itself still puts the attribute back. The parser refuses 19 bad option lines. A contract test holds the two sketches' block initializers, the variants and the arm range to the scripts' constants.
- **Proving the tests can fail (D5)**: 38 single mutations of the new code, one at a time: each check forced true or loosened, each stop before the suspend removed, the restore removed, the bracket and alignment checks removed, the tick no longer read first, `locate` taking the first live copy, each reply check removed, and the deadline check removed. First run: 36 failed the suite. The two that did not got sharper tests: two router ttys, where the attribute of the one chosen could exist, and a clock already past the deadline before the first read. Last run: 38 of 38. A hand run, not a CI step.
- **NOT PERFORMED**: any run on the UNO Q. Candidates until the operator runs them: that the board's OpenOCD reads the block with these commands; that the scan still takes about 54 s; that the 500 ms tolerance, 5 s margin and one-second bracket suit the board; that the router's tty is found as `ttyHS1` from the `arduino-router` process; and everything about the Bridge sketch on the board. A wake through VOL_DOWN remains untested. Whether the Bridge UART is a wake path stays an open decision in `SPEC.md`.
- **Limits that stay**: the probe reads the microcontroller's memory, not its pins, and says nothing about the wake pulse or about power. The debug-port probe needs the board's debug port, which the Pico-based observation does not. A sketch that depends on the Bridge can behave differently while Linux is asleep. There is no reset counter (D39): a reset is inferred from the clock alone.

## The probe, arm and UART-wakeup tools, run on the board (issue #57)

2026-11-16 22:10 to 23:07 UTC, unit `2707241677`, same image, USB power, no fixture, controlled over SSH. The sketch is `firmware/uno_q_wake_bridge` as merged in PR #60, compiled on the bench host (uploaded `elf-zsk.bin` SHA-256 `5acee8db5fb9697fc9e2d2786019f46851f34c8df2e60d5724c70ae76b139690`); `target/trial.py`, `bridge_rpc.py` and `mcuprobe.py` are the merged files, copied to the board unmodified. Nothing here observed a pin or measured power.

- **Awake** (`tools-2026-11-16T221403Z/awake-calls.txt`): `eel_state` answered with the probe block. `eel_arm 3000` returned 1; a second `eel_arm` at once returned 0; five seconds later `fired` read 1. **A second arm is refused on the board.**
- **Four trials through `trial.py`**, each s2idle with a 60 s RTC alarm and `--arm-ms 20000` (`tools-2026-11-16T221403Z`):

| Trial | Options | Verdict | Linux suspended | Checks |
| --- | --- | --- | --- | --- |
| C1 | `--probe rpc --probe debug --uart-wakeup enabled` | pass | 19.43 s | 21, all true |
| B1 | `--probe rpc --uart-wakeup disabled --expect-no-wake` | pass | 59.78 s | 17, all true |
| C2 | `--probe rpc --uart-wakeup enabled` | pass | 19.42 s | 17, all true |
| D1 | `--probe rpc --uart-wakeup enabled --expect-no-wake` | **fail**, as it must | 19.44 s | only `slept_to_backstop` false |

- **A check shown to fail on the board**: D1 asks for a control while leaving the wake enabled. Linux woke at 19.4 s and the verdict failed on `slept_to_backstop` alone, exit status 1. The other new checks have failed against the fake only.
- **Both probes in one trial** (C1): by RPC the STM32's clock advanced 101.4 ms less than Linux's over 80.2 s, which included the debug probe's scan of SRAM; by the debug port, 27.1 ms less. Both inside the 500 ms tolerance. The debug probe found the block by itself.
- **The settings were put back**: `uart_wakeup_restored` and `sleep_selection_restored` are true in all four verdicts.
- **100 of 100 consecutive STM32-initiated wakes on one boot** (`mcuwake-x100-2026-11-16T221933Z`; `cycles.ndjson` there is derived from the 100 verdict files, which are on the bench host, and the first and last are committed verbatim). The same options as C2, a 5 s pause between trials, 47 minutes, the boot ID the same at the start and the end (`log.txt`). Linux suspended 19.31 to 19.47 s, median 19.44 s. `fired` rose by exactly one in every trial, from 5 to 105. The STM32's elapsed time was 20.5 to 24.6 ms less than Linux's in every trial, median 22.6 ms, over intervals of about 23 s.
- **What that adds to the earlier 100**: those were RTC wakes, each on a fresh boot after a reboot. These are wakes caused by the microcontroller, back to back on one boot, with no reboot and no adb.
- **Not shown**: a failure of any check but `slept_to_backstop` on the board; the debug probe over many trials (it ran once); which notification wakes Linux; a wake through VOL_DOWN; header power. The steady 22 ms shortfall is not explained: it may be the two clocks' rates, or a constant in how the two reads bracket the suspend. It is a measured difference, not a measured drift.
- `host/cycle.py` could not drive this run: it cannot pass these options and assumes adb and a reboot (#61). The loop that did is `mcuwake-loop.sh` in the record, an ad hoc script.

## The suspend tests on Python 3.9 (issue #59)

2026-11-16 UTC. `targets/uno-q/tests/test_suspend.py` changed, and nothing else under `targets/`: `target/suspend.py` is as it was. macOS, on five interpreters: Python 3.9.6 (`/usr/bin/python3`), 3.11.15, 3.12.14, 3.14.8 and 3.15.2. **No UNO Q was attached and no command was sent to one**: another session had the bench's one board. Everything below is a host run against the fake kernel, or against Python's own `io` objects where it says so.

- **The hang, reproduced.** On 3.9.6, `test_suspend.Refusals.test_the_fake_receives_a_refused_buffered_write_twice` did not return in 8 s and was stopped by `faulthandler`, whose dump put it in `traceback.clear_frames`, called from `assertRaises.__exit__`, at the test's `write_text` line. On 3.11.15, 3.14.8 and 3.15.2 the same test passed in under 0.02 s.
- **The cause is the fake's, not the script's.** The fake kernel raised the one exception object it was configured with at every refused write. Python's buffered writer makes a refused write twice, at the flush and at the close (issue #52), and chains the second failure to the first; with one object for both, that object's `__context__` was itself. Off the fake, with `io.TextIOWrapper` over `io.BufferedWriter` over a raw file whose `write` raises one stored `OSError`: the caught exception was its own `__context__` on all five interpreters, and with a new `OSError` per write it was not, on all five. The writes received were 2 either way. The issue's guess, that 3.9's buffered writer retries or loops on close, is not what happens: the writer made the same two writes on every version.
- **Why only 3.9 hung**: `assertRaises.__exit__` calls `traceback.clear_frames`, where `frame.clear()` raises `RuntimeError` for a frame still executing while the `OSError` is being handled. That 3.9 never returns from that raise when the handled exception's context chain is a loop it is not part of, and that this is what CPython changed in 3.11 (bpo-25782), is **recalled, not checked, and a candidate**: the dump shows where 3.9 stopped, not why, and neither CPython's source nor its tracker was read here. 3.10 was not installed and was not run.
- **The change.** `FakeKernel.refusal` builds a new exception of the configured type and arguments for each refused write, as each failed `write(2)` gives its caller a new `OSError`. Two call sites in `FakeKernel.write`. No test's expectation changed.
- **The test written first**: `test_each_refusal_from_the_fake_is_a_new_exception` makes two direct refused writes and one refused `write_text` against the fake, for `state` and for `mem_sleep`, catches each by hand and asserts outside the handler, so that it fails and does not hang. Before the change it failed on 3.9.6 and on 3.15.2 alike, `1 != 4`: one object where four were expected. After it, it passes, and the exception out of `write_text` is neither its own context nor the configured object.
- **After the change**: `python3 -m unittest discover -s targets/uno-q/tests`, 370 tests, **PASS** on each of the five interpreters, 10.6 to 12.8 s; `test_suspend.py` 34 of 34. On 3.9.6 the test that hung now passes, with 2 writes received and `fail` at 2 as on the other versions. `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **Which Pythons the suite is run on.** The `ci` job runs `ubuntu-latest`'s `python3` and no other; a green run says nothing about 3.9. The five above are hand runs on one macOS host on this date, not a CI step, and nothing keeps them passing. `PROCEDURE.md` asks for Python 3.10 or later for the host recorder; 3.9 is below that and is run here because it is macOS's `/usr/bin/python3`.
- **NOT PERFORMED**: anything on the board, whose Python is Debian 13's and is not one of the five. Other fakes that raise a stored exception object (`test_snapshot.py`, `test_trial.py`, `test_trial_mcu.py`, `test_capture_trace.py`, `test_bridge_rpc.py`) were read by `grep` only and are not changed: they pass on 3.9.6, and none was seen to hang.

## One write per `/sys` write in `trial.py` and `snapshot.py` (issue #54)

2026-11-16 UTC. `targets/uno-q/target/trial.py` and `targets/uno-q/target/snapshot.py` changed, one `write` method in each (D41). Python 3.15.2 on macOS unless a line says otherwise. **No UNO Q was attached and no command was sent to one**: another session had the bench's one board. Everything below is against the fake `/sys` in `targets/uno-q/tests/fake_sysfs.py`, or against a temporary file and a pipe where it says so. **Neither changed script has run on the board.**

- **The defect, on the host only.** Both methods were `Path(path).write_text(text)`, the buffered write #52 removed from `suspend.py`: Python makes a refused one a second time on closing the file (the host run is in "One write per suspend request" above). **No record from the board shows either script's write being refused, or made twice.** Whether the UNO Q's kernel ever refuses the RTC alarm, the `mem_sleep` selection or a `power/wakeup` attribute these scripts write is not known.
- **The fake** (`tests/fake_sysfs.py`, new, shared by `test_trial.py`, `test_trial_mcu.py` and `test_snapshot.py`) stands under `os.open`, `os.write` and `os.close` for the fake tree and counts every write it receives, refused ones included. Its `os.open` accepts `O_WRONLY` alone and a file that exists; anything outside the tree goes to the real `os`. What a write then does (refuse, ignore, move the brackets, replace the value) is what each test's fake target did before, moved from an override of the script's `write` to the fake's side of it. **The scripts' own `write` now runs in every test that writes**; before, the fakes replaced it, so no test reached the line that was wrong.
- **Before the change, with the tests written first**: 57 failures and errors of 397 (the count included 19 tests inherited twice by a new class, since corrected). The scripts' `write_text` wrote the temporary files directly and never reached the fake: no alarm write was counted, no refusal was raised, and the new tests that count one write for a refused request failed. One new test in each of `test_trial.py` and `test_snapshot.py`, which makes a refused `write_text` through the fake directly and expects 2 writes, passed: it is what shows the counting tests can fail.
- **After the change**, rebased on #59's fix: `python3 -m unittest discover -s targets/uno-q/tests`, 379 tests, **PASS** on Python 3.9.6, 3.11, 3.14 and 3.15.2 on one macOS host; the 370 before and 9 new. The shared fake raises a new exception for each refusal (D40): written first with the configured object raised each time, it was run on 3.15.2 only, and was not tried on 3.9 in that form. `test_trial.py` 25, `test_trial_mcu.py` 27, `test_snapshot.py` 35. An RTC alarm the fake refuses reaches it once and the trial still ends in a verdict naming the error; a refused `mem_sleep` restore reaches it once; a refused restore of the UART attribute is the second write to that attribute and the last; a refused `power/wakeup` write in a restore reaches it once, is reported in its row, and the other settings are still written, one write each. Every descriptor is closed. A path that does not exist raises `FileNotFoundError` and nothing is created.
- **Proving the tests can fail (D5)**: 8 single mutations of each method, 16 in all, one at a time: the write put back to `write_text`, `O_CREAT` added, `O_TRUNC` added, the descriptor never closed, the descriptor closed only when the write succeeds, the write made twice, the write made again when refused, and the text written without encoding. The suite failed on each: 16 of 16. A hand run, not a CI step.
- **Both methods by hand, off the fake**: on a temporary file each writes the text; on a path that does not exist each raises `FileNotFoundError` and creates nothing; on the write end of a pipe whose read end is closed each raises `BrokenPipeError` and leaves no descriptor open. That is macOS refusing a write to a pipe, not Linux refusing one to `/sys`.
- `npx markdownlint-cli2` and `make -C tools test`: **PASS**.
- **NOT PERFORMED**: either script as changed on the UNO Q. Candidates until a trial and a restore are run with them: that the RTC alarm, the `mem_sleep` selection and the `power/wakeup` attributes accept one `write(2)` opened `O_WRONLY` with no `O_TRUNC`, as they accepted `write_text`; and that a trial and a restore behave as the records above show. The copies of `trial.py` and `snapshot.py` on the board, and every record under `targets/uno-q/trials/`, are from the scripts as they were.
- **Not changed**: `write_text` created a missing file and these do not; on `/sys` nothing can be created either way, which is taken from how sysfs works, not measured. A short write is not checked for. `suspend.py` and its fake kernel in `test_suspend.py` are as #52 left them, and that fake is not replaced by the shared one.

## The orchestrator over SSH, and trial options through it (issue #61)

2026-11-17 UTC. Changed: `targets/uno-q/host/cycle.py`. New: `targets/uno-q/tests/test_cycle_ssh.py`. `tests/test_cycle.py`'s fake board now also writes a `suspend.json` naming a boot (REQ-025, D42). Python 3.15.2 on macOS. **No board was reached and no `ssh`, `scp` or `adb` command was run**, by the script, by its tests or by hand: the one unit on the bench was in use by another session. `host/unoq-ssh.sh` was not run and is unchanged. **The SSH path and the pass-through of options have run against fakes only.** Nothing below is a statement about what the UNO Q, its `sshd`, its `sudo` or its `tar` does.

- **What stands in for the board**: `FakeSsh` in the test file, in place of the one class through which `cycle.py` runs a command. It accepts only `<script> <one string>` and fails the test on anything else, an adb command included. Its board stops answering 1 s after a start command (exit status 255 after 8 s, as an `ssh` that reaches nothing), answers again 22 s after it and has its verdict 26 s after it; it answers `echo "$SSH_CONNECTION"`, the start command, `cat <dir>/trial.ndjson` and `tar -C <parent> -cf - <name>`. Those figures, the addresses and the boot IDs are made up.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 427 tests in sixteen files, 48 of them new, on Python 3.15.2. The two cycle test files also pass on 3.14.8, 3.12.14, 3.11.15 and 3.9.6. `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured.
- **A completed run over SSH, on the fake**: three cycles give three start commands, three `trial` lines each on disk before the next start, and three directories each holding `trial.ndjson`, `suspend.json` and `suspend.err`. The summary has `control` `ssh`, `reboot_between_trials` false, `host` the address, `same_boot` true and one boot ID. The start command is `sudo -S -p '' systemd-run --collect python3 <trial.py> <mode> --out <dir> --alarm-s N --observe-s N` with no `--reboot-if-usb-lost`. Every command has a time limit above zero and no longer than the trial's, and no poll is given longer than the time the trial has left. Each trial reports `time_to_verdict_s`; its times to drop and to return are null.
- **The address is found once**: the first command carries no `UNOQ_HOST`, so the script's own lookup runs; every later command carries the address the board said it was reached at, or the operator's `UNOQ_HOST` when one is set. `--serial`, when given, goes to the script as `UNOQ_SERIAL` on every command.
- **Each stop condition fires over SSH, at the second of five cycles**, with no third start command and exit status 1: a verdict that is not a pass (`verdict_fail`, the failed check named, the record kept); a board that never answers again (`timed_out`, `wait_verdict`, `device_returned` false, given up between 120 and 129 s of a 120 s limit); a board that answers and never has a verdict (`wait_verdict`, `device_returned` true); a start command that fails or does not return; a copy that fails or does not return; a verdict first seen after the limit, which is not copied (`timed_out`, `pull`); Ctrl-C. A board quiet for 60 s of a 100 s limit is waited for and passes. A wrong password ends the run at the first trial. With a clock that never moves the run still ends, in under 60 commands.
- **The archive from the board is not trusted**: a member above the trial's directory, one with an absolute path, one that climbs out through `..`, and a symbolic link each end the trial `pull_failed` with nothing written outside the output directory and no link made. Bytes that are no archive, an archive of another directory and an empty archive are each refused.
- **Whether the trials shared a boot**: a boot ID that changes between two SSH trials gives `same_boot` false and both IDs, and does not stop the run; a record that names no boot gives null, unless two others already differ. Over adb, where the fake's every trial is on a new boot, the summary has `control` `adb`, `reboot_between_trials` true and `same_boot` false.
- **Options after `--`**: the options of the run of 2026-11-16 (`--probe rpc --arm-ms 20000 --uart-wakeup enabled`) reach the start command after `--observe-s` over SSH and after `--reboot-if-usb-lost` over adb, in order, and a value with a space in it as one word; the summary lists them. With no `--`, and with `--` and nothing after it, the command is the one that ran on the board on 2026-11-16 and `trial.py` is not read. `--out`, `--alarm-s`, `--observe-s` and `--reboot-if-usb-lost` are refused there, in full, abbreviated or with `=`. What `trial.py` refuses is refused by the parser with `trial.py`'s reason and nothing run: an arm without `--probe rpc`, an arm at or past the backstop of the alarm this run would set, an unknown probe, an unknown option, a second mode, `--help`. If the repository's `trial.py` cannot be read, options are refused, not sent unchecked.
- **Refusals over SSH**, each with exit status 2, no start command and no output directory left: the script exits non-zero or cannot be run (`ssh-unavailable`); it answers but not with four words, and `UNOQ_HOST` is not set (`ssh-address-unknown`). The password and the output directory are checked before the script is run at all. `--control adb` without `--serial` is the parser's.
- **The real `Host` class**: it adds to the child's environment without dropping the rest, and returns stdout as the bytes received when asked, a NUL and `0xff` included. And `cycle.py` as a child process, `--control ssh`, with `--ssh-script` naming a stand-in written by the test and a `PATH` that holds only `tar` and `cat`: two trials pass, each record is copied byte for byte, a line that is not UTF-8 included, and every command after the first carries the address. The stand-in is a Python script that makes the trial's directory on this machine; it is not `ssh` and shows nothing about one. macOS's `tar` added `._` members for extended attributes on one Python, which `cycle.py` refused; the test turns that off (`COPYFILE_DISABLE`), and whether the board's `tar` ever adds a member of its own is not known.
- **Proving the tests can fail (D5)**: 60 single mutations of the new and changed code in `cycle.py`, one at a time: for example the reboot option always or never passed, the options dropped, the address not held, the operator's address ignored, a verdict taken from any answered poll, an unanswered poll counted as answered, the poll loop unbounded, each time limit and failure not acted on, each of the archive's four checks removed, the tar read as text, the environment replaced or ignored, `same_boot` loosened three ways, the boot read from the after-record, each summary field falsified, the owned-option check removed or made exact, `trial.py`'s refusal ignored, and the check made against a fixed alarm. First run: 56 failed the suite. The four that did not got sharper tests: a poll given longer than the trial had left, a verdict seen after the limit and still copied, an empty archive taken as a record, and the first verdict of two taken for the last. Last run: 60 of 60. A hand run, not a CI step.
- **NOT PERFORMED**: any run over SSH, and any run with options, against the UNO Q. Candidates until one is made with an operator present: that `sudo -S` takes the password from an SSH session with no terminal; that `systemd-run` started that way outlives the session through a suspend; that `sshd` sets `SSH_CONNECTION` with the board's address third; that `arduino` can read a directory `trial.py` makes as root; that the board's `tar` writes `<name>/` and its files and nothing else; that an `ssh` begun as the board suspends ends inside the 30 s a single command is given; and that a 2 s poll and a 10 s settling time suit SSH (the hand loop of 2026-11-16 paused 5 s). The 100 STM32-initiated wakes of 2026-11-16 have not been repeated through `cycle.py`.
- **Not covered**: the copy is held in memory, which suits a trial's three small files and not a large directory. A boot that changes between trials is reported, not a stop condition. `trial.py` on the board may differ from the copy the options were checked against. The health assertions and the recovery control of #14 are as they were: over SSH too, a board that does not answer again ends the run `timed_out` and is left as it is.

## `cycle.py` over SSH, and suspends of ten minutes and an hour (issues #61, #13, #12)

2026-11-17 05:55 to 07:16 UTC, unit `2707241677`, image `20251210-442`, USB power, no fixture, the Bridge sketch of PR #60 still running from the day before, all on one boot. The tools are the merged `mainline` files of that morning, including the unbuffered `/sys` writes of #54. Nothing here observed a pin or measured power.

- **`host/cycle.py --control ssh`, its first run on a board** (`cycle-2026-11-17T055519Z-ssh-mcuwake-x10`): 10 of 10 pass, with `--probe rpc --arm-ms 20000 --uart-wakeup enabled` passed through to `trial.py`, no reboot between trials, and one boot ID in the summary. Linux suspended 16.40 s in the first trial and 19.34 to 19.41 s in the other nine; why the first differs is not established.
- **A refusal on the board, as designed**: the attempt before it, with `--serial` and no `UNOQ_HOST`, was refused with `ssh-unavailable` and started nothing (`refused-first-attempt.stdout.txt`). The cause is two remembered addresses for one board (#67).
- **Three longer suspends through `trial.py`** (`long-2026-11-17T060200Z`), each with `--probe rpc --clock-tolerance-ms 10000`:

| Trial | RTC alarm | Armed | Linux suspended | STM32 `millis()` short of Linux by | Rate |
| --- | --- | --- | --- | --- | --- |
| L1 | 600 s | no | 599.41 s | 590.7 ms over 605.9 s | 975 ppm |
| L2 | 660 s | 120 s, UART wakeup enabled | 119.53 s | 125.5 ms over 126.0 s | 996 ppm |
| L3 | 3600 s | no | 3599.75 s | 3521.0 ms over 3606.2 s | 976 ppm |

- **Nothing woke Linux early**: in L1 and L3 it slept to within 0.6 s of the alarm, for ten minutes and for an hour. One trial of each length; this is not a rate of spontaneous wakes.
- **The STM32 wake works two minutes into a suspend**: L2 resumed at 119.53 s against an eleven-minute backstop, and `fired` rose from 115 to 116.
- **The STM32 kept counting for an hour**: its clock advanced 3602.7 s while Linux's advanced 3606.2 s, without going backwards, across a suspend of 3599.75 s.
- **The clock shortfall is a rate, about 0.1%.** It grows with the interval: 126 ms in two minutes, 591 ms in ten, 3.5 s in an hour. The 22 ms seen in each trial of the 100-trial run the day before is the same rate (a median of 988 ppm in that run's `cycles.ndjson`) and not a constant, which that entry left open. **Not established**: which of the two clocks is off. Neither was compared with a reference.
- **A defect this exposes**: `trial.py`'s clock check allows a fixed 500 ms. At this rate a healthy trial longer than about 8.5 minutes fails it; these three passed because the tolerance was widened by hand (#66).
- **Not shown**: these lengths more than once; a wake through VOL_DOWN; header power; and the `/sys` write change of #54 in a refused write on the board, since every write here succeeded.

## A clock tolerance that grows with the interval (issue #66)

2026-11-17 UTC. Changed: `targets/uno-q/target/trial.py`, and `tests/test_trial_mcu.py` for the new argument. New: `targets/uno-q/tests/test_clock_tolerance.py`. Python 3.15.2 on macOS. **No board was reached**: no `adb`, `ssh`, `scp`, `unoq-ssh.sh`, upload or OpenOCD command was run, by the script, by its tests or by hand; the one unit on the bench was in another session's hands. **The change has run against made-up readings and against records already committed, and nothing else.** No trial has been run with the new tolerance, so no verdict on disk carries `rate_ppm`. The records under `targets/uno-q/trials/` were read and not changed.

- **What changed**: the `*_clock_advanced` check passes when the microcontroller's elapsed time differs from Linux's by no more than `--clock-tolerance-ms` plus `--clock-tolerance-ppm` of Linux's elapsed time. Defaults: 500 ms and 2000 ppm. It was 500 ms at every length. The verdict's clock figures gain `rate_ppm` (the microcontroller's elapsed time less Linux's, in ppm of Linux's; null if Linux's did not advance), `tolerance_fixed_ms` and `tolerance_rate_ppm`; `tolerance_ms` is now the bound those two gave for the interval.
- **The default rate, derived from the records** (`RecordsTest`, which reads the files and holds no figure from this document): `clock_checks` on the before and after readings in the three verdicts of `long-2026-11-17T060200Z` gives rates of -974.9, -996.2 and -976.4 ppm over 605.9 s, 126.0 s and 3606.2 s. Twice the largest, 1992.4, rounded up to the next 100 is 2000, and the test asserts the default equals that calculation. The table in the entry above gives 996 ppm for the second where this gives 996.2; from the record's own rounded figures it is 995.9, and the doubling rounds to 2000 either way.
- **Measured on one unit, a candidate for any other.** One board, serial `2707241677`, one boot, one day, USB power, three intervals. The factor of two is a choice, not a measurement: it leaves room for a rate that is not the same on another unit or at another temperature, neither of which has been tried. **Not established**: which of the two clocks is off; neither was compared with a reference. The tolerance is symmetric for that reason, and the sign of `rate_ppm` says only which clock advanced less.
- **The fixed part is not derived from these records.** It stays D39's 500 ms candidate, there for the reads and not the rate. Over RPC the records need none of it: with the fixed part set to 0, the rate alone covers all three long records and all 100 short ones (a test). Through the debug port, which no long record used, 112 ms was seen on 2026-11-16, so it is not reduced here.
- **The defect, reproduced from the records**: with the rate at 0, which is the old check, the ten-minute and one-hour records fail and the two-minute record passes (a test). With the defaults all three pass, with bounds of 1711.8, 752.0 and 7712.4 ms against differences of 590.7, 125.5 and 3521.0 ms.
- **The 100 short intervals** (`mcuwake-x100-2026-11-16T221933Z/cycles.ndjson`, 22.9 to 23.1 s each): rates of 894 to 1071 ppm, median 988, differences of 20.5 to 24.6 ms. All are inside the default bound. Over 23 s one count of `millis()` is 43 ppm, so these scatter more than the long ones and were not used for the default.
- **Both sides of the bound**: over 1000 s with 500 ms and 2000 ppm the bound is 2500 ms; a clock 2500 ms behind or ahead passes and 2501 ms fails, in each direction. Through `trial.run` on the fakes, an hour with the microcontroller 3521 ms short passes on the defaults, and 7713 ms short or ahead fails `rpc_clock_advanced` and nothing else.
- **A reset is still caught**: a clock that restarted from a long uptime goes backwards and fails both clock checks; one that had been up 10 s and restarted half way through an hour does not go backwards and fails `*_clock_advanced`, 1.8 million ms short against a bound of 7712 ms. **What is not caught, as before but wider**: a microcontroller whose uptime at the first reading plus the time to its restart is inside the bound, 7.7 s for an hour's trial where it was 0.5 s. A test holds that edge. A reset counter would close it, and D39 says why there is none.
- **Refused by the parser**: a rate below 0, at or above 1000000 ppm, or not a finite number. 0 is accepted and is the fixed tolerance alone.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 446 tests in seventeen files, 19 of them new, on Python 3.15.2. The new file and `test_trial_mcu.py` also pass on 3.14.8, 3.12.14 and 3.11.15; 3.9 was not on this machine and was not tried. `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured.
- **Proving the tests can fail (D5)**: 18 single mutations of the new code, one at a time, run against the new file: the rate ignored, the fixed part ignored, a negative interval counted, the bound one-sided either way, the bound made strict, each default changed (3000, 1900, 400), the rate's sign flipped, the rate taken of the microcontroller's time, the null removed, the option not used, not logged or not checked, 1000000 allowed, 0 refused, and the bound not recorded. 18 of 18 failed the suite on the first run. A hand run, not a CI step.
- **NOT PERFORMED**: any trial with the new tolerance on the UNO Q; the rate on a second unit, at another temperature or on another day; either clock against a reference; a long trial through the debug probe; a real reset of the STM32 during a trial.

## One remembered address for a board named by its serial (issue #67)

2026-11-17 UTC. Changed: `targets/uno-q/host/unoq-ssh.sh`, `targets/uno-q/host/cycle.py`. New: `targets/uno-q/tests/test_unoq_ssh.py`; two tests added to `tests/test_cycle_ssh.py` (D44). Python 3.15.2 on macOS 26.6.2, whose `/bin/sh` is bash in POSIX mode. **No board was reached and no `adb`, `ssh` or `scp` command was run**, by the script, by its tests or by hand: the one unit on the bench was in another session's hands. **The changed script has run against stand-ins only.** Nothing below is a statement about what the UNO Q, a real `adb` or a real `ssh` does, and the refusal of 2026-11-17 has not been retried on the board.

- **What stands in**: the script itself is run, by `/bin/sh`, with a `PATH` of one directory the test makes. It holds links to `awk`, `mkdir`, `tar` and `cat`, and two Python programs the test writes and names `adb` and `ssh`, so those two names resolve to nothing else. The stand-in `adb` answers `shell 'ip -4 -o addr show wlan0'` and `get-serialno` from a file, honours `-s`, and fails when the test has put no board on USB. The stand-in `ssh` writes down its options, destination and command and connects to nothing. The remembered addresses are under a temporary `XDG_CACHE_HOME`. The addresses, the serials and the line the stand-in prints for `ip` are made up; that line follows iproute2's one-line format and was not copied from the board.
- **The reproducing tests failed first**: against the script as it was, `test_unoq_ssh.py` had 18 failures of 23. Some of those were the old script reaching for `dirname`, which the test's `PATH` does not hold, and not the defect; the ones that are the defect are the issue's case, where the script exited 2 with only a `default` entry and `UNOQ_SERIAL` set, and the two-line entry read whole as the address.
- `python3 -m unittest discover -s targets/uno-q/tests`: **PASS**, 471 tests in eighteen files after the rebase onto #66's change, 25 of them new, on Python 3.15.2; 472 after the review's two findings were fixed, 26 new. `test_unoq_ssh.py` and `test_cycle_ssh.py` also pass on 3.12.14, 3.11.15 and 3.9.6, and `test_unoq_ssh.py` with `dash` in place of `/bin/sh`, by hand. `npx markdownlint-cli2` and `make -C tools test`: **PASS**. No type-checker is configured, and `shellcheck` was not available; `dash -n` parses the script.
- **The issue's case, on stand-ins**: with no board on USB, `UNOQ_SERIAL` set and only an address remembered without it, the script reaches that address, says on stderr in one line that nothing is remembered under the serial, which address it used and that the entry does not say which board it was read from, and writes no entry. The host key name is still `unoq-<serial>`. When the entry's second line is the serial asked for, it says the address was read from this board. When it is another serial, the script exits 2, runs no `ssh`, and names both serials.
- **The order holds**: `UNOQ_HOST` is used as given, with `adb` not asked and nothing written. A read over `adb` comes before any memory and replaces the entry of the name asked for only. The entry under the serial comes before the one without, and then says nothing of the other. An entry under a different serial is never used or offered when a serial was given.
- **What a read over adb remembers**: the address and the serial, `UNOQ_SERIAL` when set (`get-serialno` is then not asked) and otherwise the stand-in's answer to `get-serialno`. An answer of `unknown`, nothing, two words, an error sentence or two lines is not written down, and the entry is the address alone. Entries of one line, of two, and with no final newline are each read as the address they hold.
- **The refusal**: exit status 2, one line, no `ssh`, beginning `unoq-ssh: no address for the board. Set UNOQ_HOST`, naming the entry looked for. Without `UNOQ_SERIAL`, and with addresses remembered under serials, it names those serials and uses none. An empty entry is no address, and is not named as one: neither an empty `default` entry nor an empty one under a serial is offered (found in review; the first version offered `UNOQ_SERIAL=default`).
- **`cycle.py` through the real script, as a child process**: `--control ssh --serial S` with only a `default` entry and no board on USB, which is the refused attempt of 2026-11-17, runs two trials and passes on the stand-ins; every command goes to the remembered address under the key name `unoq-S`; the stand-in `adb` is asked once; and the script's one line is on `cycle.py`'s stderr, once, with stdout the one JSON object. When the `default` entry names another board the run is refused `ssh-unavailable`, exit status 2, with a `detail` that begins with the script's refusal and so with `UNOQ_HOST`, and leaves no output directory. With `UNOQ_HOST` set, stderr is empty. When the stand-in `ssh` writes a warning of its own to stderr, that line follows the script's on `cycle.py`'s stderr: the script ends by exec'ing `ssh`, so the two share a stream and `cycle.py` passes on both, unlabelled.
- **`cycle.py` against its fake runner**: what the script wrote to stderr on the first command is passed on once, is in neither the summary nor any file of the run, has the password removed and is cut at 400 characters; a silent lookup passes nothing on.
- **Proving the tests can fail (D5)**: 29 single mutations, 24 of the script and 5 of `cycle.py`, one at a time: for example the fallback removed (the defect), the fallback taken before the serial's own entry, an entry of another serial used, the mismatch not refused, each announcement silenced or reversed, the serial not written or written unchecked, `get-serialno` asked when the serial was given, `-s` dropped, `UNOQ_HOST` ignored, the exit status changed, the refusal's variable and reasons removed, the key name fixed, the note not passed on, not redacted, not cut, or printed to stdout. First run: 26 failed the suite. The three that did not got sharper tests or a stricter rule: a second line in `get-serialno`'s answer, the refusal's sentence about the other board, and serials offered to a call that had named one. Last run: 29 of 29. After review, two more of the script's refusal (any readable entry named, and the `default` entry not left out): 2 of 2. A hand run, not a CI step.
- **NOT PERFORMED**: any run of the changed script against the UNO Q, `adb` or `ssh`. Candidates until one is made: that `adb get-serialno` prints the serial alone on one line and `unknown` or an error otherwise; that it and the address read name the same board when one device is attached; that the entry on the bench, written by the script before this change, is read as its address; and what a real `ssh` writes to stderr on the first command, for example OpenSSH's notice when `accept-new` records a key, which `cycle.py` would pass on beside the script's line. The stand-in's warning is made up.
- **Not covered**: the host key. Only the address is taken from the entry kept without a serial, so a board first reached under its serial has its key recorded then, under `unoq-<serial>`, and the key recorded under `unoq-default` is not compared with it. A serial is not checked for characters that do not belong in a file name; `cycle.py` checks its own `--serial`. An entry is never copied to the serial's name, so the announcement repeats until the board is read over adb with `UNOQ_SERIAL` set.

## The clock tolerance and the remembered address, run on the board (issues #66, #67)

2026-11-17 18:27 to 18:39 UTC, unit `2707241677`, same image, same boot as the entries above, USB power, no fixture, the Bridge sketch of PR #60. The tools are the merged files of PRs #69 and #70, copied to the board unmodified. Nothing here observed a pin or measured power.

- **A ten-minute trial passes with the default tolerance** (`tol-2026-11-17T182820Z`): `trial.py s2idle --alarm-s 600 --probe rpc` with no tolerance option. Linux suspended 599.58 s. The verdict's clock record: Linux elapsed 606013.4 ms, STM32 605422.0 ms, difference -591.4 ms, `rate_ppm` -975.9, tolerance 1712.0 ms (500 ms plus 2000 ppm of the interval). All checks true. Under the fixed 500 ms it replaced, this trial would have failed.
- **The rate is the same as the day's earlier trials**: -975.9 ppm here against 975, 996 and 976 ppm in the three longer suspends above. Which clock is off is still not established.
- **`cycle.py --control ssh --serial` with no `UNOQ_HOST` runs** (`cycle-2026-11-17T182712Z-ssh-serial-x2`): 2 of 2 pass on one boot, where the same command was refused that morning. `stderr.txt` holds the script's notice that nothing was remembered under the serial and that it used the address remembered without one.
- **Seen twice now, not explained**: the first trial of a `cycle.py` run suspended for 16.4 s and the following ones for 19.3 to 19.4 s, in this run and in the ten-trial run of that morning. Both runs began after the board had been idle; whether that is the cause was not tested.
- **Not shown**: the tolerance failing on the board (a clock that parts by more than 2000 ppm, or a reset; both have run against the fake only); the address fallback refusing a mismatched board; an hour-long trial with the default tolerance.

## The BugHopper, a reflash, seven images, and a wake through VOL_DOWN (issues #77, #74, #28, #14, #11)

2026-11-17 20:57 UTC to 2026-11-18 01:40 UTC, unit `2707241677`, USB power, no power sensor and no Pico 2. An Arduino BugHopper (FT230X USB-to-UART, USB serial `DP040T7C`) was fitted to JCTL by the operator. Nothing here is a power figure. Compact records are under `targets/uno-q/trials/`; console captures and full directories are on the bench host. **The tools used are scratch scripts**, committed as records in `image-survey-2026-11-18/tools/`; none has tests.

### The serial console (#77)

- The board's console is `ttyMSM0` at 115200 with a login prompt. It carries the kernel's messages, the boot ROM's log and a shell.
- **It survives an s2idle suspend**: in one trial it went quiet at `printk: Suspending console(s)`, printed the held-back lines at resume, and answered a carriage return afterwards. A carriage return sent during the suspend did not wake Linux; `ttyMSM0`'s `power/wakeup` was `disabled`, as found. The `enabled` case was not tried. This first trial's capture is on the bench host only.
- Read from the datasheet (ABX00156, as fetched 2026-11-17): it is powered only from its own USB connector, takes the target's 1.8 V as a reference input and does not supply the target.

### The four control outputs (#77, #14, #18)

Record: `bughopper-control-lines-2026-11-18/observations.txt`. The FT230X's EEPROM has CBUS0 to CBUS3 in I/O mode; each turns on a MOSFET that pulls one JCTL line low. They were driven from the host by USB vendor requests while the serial driver stayed attached.

| Output | JCTL line, by the schematic | Test | Observed |
| --- | --- | --- | --- |
| CBUS0 | `FORCED_USB_BOOT_N` | held low across a reboot | the board enumerated as Qualcomm `QUSB_BULK`: flashing mode with no jumper |
| CBUS2 | `VBUS_POWER_SWITCH_DISABLE_N` | 1.5 s pulse, board in flashing mode | the board left the bus and was back on adb about 30 s later: a power cycle |
| CBUS3 | `VOLUME_DOWN_N` | 200 ms pulse, Linux awake | one `KEY_VOLUMEDOWN` press and release 205 ms apart, the interrupt count up by 2, and no reset |
| CBUS1 | `PM_RESIN_N`, expected | 0.5, 3 and 12 s pulses, board in flashing mode | no visible effect; **unverified** |

- The mapping of outputs to lines is read from the BugHopper pinout drawing against the UNO Q schematic and agrees with what CBUS0, CBUS2 and CBUS3 did.
- **For #18**: a 200 ms low on VOL_DOWN did not reset this board. That does not settle whether R708 is fitted, only that a pulse of that length is safe here.
- **For #14**: CBUS2 is a power cycle the host can actuate. It was used more than a dozen times in the image survey below, each time followed by a boot or by flashing mode, as intended.

### Power-off and halt (#14)

- `systemctl poweroff` on USB power: the console shows `reboot: Power down` and, 0.34 s later, the boot ROM's log headed `Since Boot(Power On Reset)`. The board does not stay off. No line gives the power-on reason. Capture on the bench host only.
- `systemctl halt`: the board was unreachable for about a minute and then booted. **Cause not established.**
- To remove power safely, an emergency read-only remount (`echo u > /proc/sysrq-trigger` after a sync) left all three filesystems `ro` before the cable was pulled. Done three times.

### `deep` with the console kept on (#28)

One boot of the shipped image with `no_console_suspend`, made through a second boot-loader entry and undone afterwards (both boot-loader files matched their saved copies by SHA-256). The kernel printed nothing between `psci: CPU1 killed` and `Enabling non-boot CPUs`, 21 ms apart. The image has no ftrace, kprobe events or `CONFIG_PM_DEBUG`, so the firmware call's return value cannot be read on it. Capture on the bench host only.

### The reflash and the image survey (#74, #28)

- **Before**: a snapshot, a copy of `/home/arduino`, and compressed raw images of the root and EFI partitions taken read-only, on the bench host. The shipped build, `20251210-442`, is **not offered** by `arduino-flasher-cli` v0.5.4, so it cannot be put back with the tool.
- **How**: the first flash (`20260528-558`) with a jumper placed by the operator; every later one with CBUS0 held and a CBUS2 power cycle, no hands. All with `--preserve-user`. `/home/arduino` came through all seven flashes that wrote the board (`558`, then `441`, `457`, `523`, `412`, `395`, and `441` again).
- **Per image**, one s2idle trial through `target/trial.py` with a 20 s RTC alarm and one single-write `deep` attempt (`image-survey-2026-11-18/<build>/`; for `558`, `image-20260528-558/`):

| Build | Kernel | cpuidle driver | arduino-router | s2idle, suspended | `deep` |
| --- | --- | --- | --- | --- | --- |
| `20260528-558` | 7.0.0-g122c2c22d838 *(terminal)* | none *(terminal)* | 0.9.0 *(terminal)* | 0.0 s by the clocks, over 21.3 s of wall time; verdict fails | refused, `EINVAL` |
| `20260407-523` | 6.16.7-g0dd6551ae96b | psci_idle | 0.8.0 | 20.37 s, pass | refused, `EINVAL` |
| `20251229-457` | 6.16.7-g0dd6551ae96b | psci_idle | 0.5.4 | 20.41 s, pass | refused, `EINVAL` |
| `20251127-441` | 6.16.7-g0dd6551ae96b | psci_idle | 0.5.3 | 19.56 s and 20.43 s, pass (flashed twice) | refused, `EINVAL` |
| `20251024-412` | 6.16.7-g0dd6551ae96b | psci_idle | 0.5.2 | 20.24 s, pass | refused, `EINVAL` |
| `20251006-395` | 6.16.7-g0dd6551ae96b | psci_idle | 0.5.2 | 19.99 s, pass | refused, `EINVAL` |
| `20251002-387` | not flashed | | | | |
| `20250807-136` | not flashed | | | | |

- **What backs the `558` row.** Its s2idle cell is from `image-20260528-558/trial.ndjson` and `suspend.json`; its `deep` cell from `deep-once.txt` there (`write error: Invalid argument`, `fail` 0 to 1, `errno=-22`) and `console-deep-excerpt.txt`. The cells marked *(terminal)* were read from a terminal when the build was on the board and are quoted on issue #74: `558` was tested before the survey script existed, so it has no `info.txt`, and it was not flashed again to make one.
- **`deep` is refused on every build that could be tested**, six here and the shipped one before, across two kernels. Each `deep.txt` shows the write failing in about 1.2 s with `last_failed_errno` -22. A different Arduino image is not the fix.
- **`558` suspends differently.** Its kernel logs `CPUidle PSCI: failed to create CPU PM domains ret=-517` and `CPU 0 failed to PSCI idle`, and has no cpuidle driver or idle states. In its one trial `success` rose by one and the trial took 21.3 s, but `CLOCK_BOOTTIME` and `CLOCK_MONOTONIC` advanced equally, so `estimated_suspended_s` is 0.0 and the verdict fails on `suspended_positive`. **Reading, not shown**: with no idle driver the CPUs never reach the state in which the kernel stops its clock. On this build `trial.py`'s measure of suspended time does not see a suspend that the counters do.
- **`387` and `136` were not flashed** and the board was not written: `387`'s archive lacks a file the flasher needs (`gpt_main0.bin`), and `136` cannot preserve the user partition, so the tool asked for confirmation and got none (`flash-tail.txt` in each).
- One trial per build, two on `441`. A comparison of builds, not a reliability figure for any.
- **The board is left on `20251127-441`**: the nearest offered build to the shipped `442`, with the same kernel and `arduino-router` version. The earlier sections of this file are results for `442`; whether they hold on `441` has been re-checked only by the trials in this entry.

### A wake through VOL_DOWN, with no wiring (#11, #10)

Record: `voldown-wake-2026-11-18T013603Z`. Image `441`, `gpio-keys` wakeup `enabled` as found, each trial s2idle through `trial.py` with a 60 s RTC alarm, started over SSH. In three trials the host pulsed CBUS3 for about 205 ms, 22 to 23 s after starting the trial; in the fourth it did not.

| Trial | Pulse | Linux suspended | VOL_DOWN interrupts, running total |
| --- | --- | --- | --- |
| P1 | yes | 21.56 s | 1 |
| P2 | yes | 21.57 s | 2 |
| P3 | yes | 21.70 s | 3 |
| C1 | no | 59.79 s | 3 |

- **A low pulse on VOL_DOWN wakes Linux from s2idle: MEASURED, 3 of 3**, against a control that slept to the alarm. One interrupt per pulse. All four verdicts pass.
- This is the external wake of Phase 1 (#11) with the BugHopper as the pulse source in place of the Pico and transistor, and the `evtest` check of #10. It is not yet AC-003: there is no energy window, and the pulse's timing is the host's, not a recorder's.
- **Not shown**: the time from the pulse to the resume (the host's timing of the pulse is only to the second); the STM32 driving this line (Phase 2 by wire, #12); anything on header power.

### The Bridge sketch after a Linux reboot (#78)

On `558` and on `441`, `eel_state` answered after an upload of `firmware/uno_q_wake_bridge` and returned `method eel_state not available` after the next reboot of Linux. On `558` the heartbeat bit was not toggling either, and `arduino-reset.sh` did not restore it; a new upload did. Whether the shipped `442` behaved the same was never tested. **Cause not established.** These observations were read from a terminal and are quoted on #78 and #74; no record file holds them.
