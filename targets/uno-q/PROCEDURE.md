# UNO Q Power Lab

**Revision 0.1 • 2026-11-14 • research prototype, not a qualified product**

Measure whole-board DC energy and verify whether the STM32U585 can continue running while the Qualcomm QRB2210 enters deep suspend, then wake Linux using a safe GPIO interface. The independent Pico (2 or W) provides the timebase, trigger control, and observations. No UNO Q PCB modification is required. The measurement system is deliberately separate from the device under test (DUT).

**Design status:** Arduino documents the 5 V input and the 1.8 V JCTL domain. Upstream Linux marks GPIO36/96 as wake-capable. This does not establish that the installed image can enter and recover from deep suspend, that the input stays biased, or that the STM32 keeps executing. No physical tests were performed in creating this package. The code is a first-pass implementation; see validation notes below.

## 1. Files and architecture

- `hardware/wiring.svg`: view in a browser; overview of the complete wiring.
- `hardware/connections.csv`: authoritative point-to-point wiring list, including Pico physical pin numbers.
- `firmware/pico2/main.py`: MicroPython INA228 recorder, timestamped marker observations and wake scheduling.
- `firmware/uno_q_wake/uno_q_wake.ino`: independent STM32 heartbeat, startup indication and one-shot wake timer.
- `target/suspend.py`: Linux state selection and before/after evidence.
- `host/capture.py`: USB serial capture and operator command console.
- `host/analyze.py`: interval energy integration, gaps, heartbeat and wake metrics.
- `tests/test_analysis.py`: synthetic tests; no board access required.

The shunt is on the high side of the 5 V input. INA228 logic power comes from the Pico (2 or W), not the UNO Q. The Pico receives USB power from the host. All logic grounds share the DUT supply negative reference. A selector chooses either the Pico or STM32 as the wake source; never short their outputs together. The external Pico wake test isolates Linux wake behavior from STM32 continuity. The STM32 then repeats the test using its own timer while the Pico observes independently.

## 2. Parts list

| Qty | Component | Specification / note |
|---:|---|---|
| 1 | Arduino UNO Q | 4 GB recommended; both RAM variants use the same design concept |
| 1 | Raspberry Pi Pico 2, Pico W or Adafruit Feather RP2040 | RP2350 (Pico 2, the archive's original) or RP2040 (Pico W, issue #118; Feather RP2040, issue #125), USB data cable |
| 1 | INA228 module | I²C, 3.3 V logic, accessible high-side inputs and load-side bus voltage sense |
| 1 | Shunt | 15 mΩ nominal (the bench module's `R015` marking, issue #119; the archive said 10 mΩ), 1 W minimum, 1% or better (0.1% preferred), Kelvin connections; may be integral to the module |
| 1 | Regulated supply | 5.0 V, ≥3 A capability, adjustable current limit preferred |
| 2 | Logic NMOS | Q1, Q2; e.g. 2N7002 variant specified for operation at 2.5–3.3 V gate drive; verify pinout |
| 5 | 100 kΩ resistors | Two gate pulldowns, three Pico input pulldowns |
| 3 | 4.7 kΩ resistors | Series protection on observed signals |
| 1 | SPDT selector / 3-pin jumper | Select external Pico or MCU wake, never both |
| 2 | 4.7 kΩ resistors (optional) | SDA/SCL pullups to Pico 3.3 V only if module lacks pullups |
| as needed | Wires, connectors, terminal block | 22 AWG or larger for short power wiring, suitably rated connectors; use proper terminals and strain relief |
| 1 | Solderless breadboard | Low-current control and I²C only; NOT the 5 V supply path |
| 1 | DMM | Check voltages, polarity, continuity and calibration |

A breakout with a fixed 100 mΩ shunt is not interchangeable with a 15 mΩ version. At 3 A the 100 mΩ shunt drops 300 mV and exceeds the INA228 measurement range. Do not place an external shunt in parallel with an onboard shunt unless the module is specifically designed for it. Use a module with a known 15 mΩ shunt and a power path rated for the full current, or a Kelvin external shunt with an appropriately configured module. Confirm the actual shunt value and sense wiring before energizing. Do not assume a marketplace module's rating.

## 3. Assembly

Open `hardware/wiring.svg` and use `hardware/connections.csv` for every connection. All connections are made with power disconnected.

### A. Power path

1. Set bench supply to 5.0 V; verify polarity and voltage with a DMM before connecting. Set current limit to 3 A; avoid setting higher simply to overcome a fault.
2. Supply positive → INA228 high-current IN+ terminal → 15 mΩ shunt → IN− terminal → UNO Q JANALOG 5 V pin. Use a rated header contact/adapter, not a thin loose Dupont lead. Supply negative → UNO Q GND via a rated return wire. Keep the main power loop short. Ensure the module's VBUS input senses the load-side voltage (IN−), using its documented connection.
3. Do NOT attach a separate powered USB-C cable or VIN source to the UNO Q during header-powered tests. USB-C VBUS and the 5 V pin are connected power paths. Connect the host via Wi-Fi SSH. Program the MCU first using the normal Arduino upload method, disconnect USB-C and then use the measurement supply. Never power the UNO from Pico 3V3 or VBUS.
4. Pico USB powers the INA228 logic at 3.3 V. Connect SDA GP4, SCL GP5, logic GND; verify SDA/SCL idle at 3.3 V, not 5 V. Default address 0x40; change `ADDR` if straps differ. Avoid grounded bench supply / PC ground loops; confirm common reference and no unexpected return paths.
5. Check the module terminals for short circuits, polarity and shunt continuity; confirm at least 4.75 V at the board under load (conservative test criterion), and no connector overheating or current-limit events. At 3 A the nominal 15 mΩ shunt drops 45 mV and dissipates 135 mW. Stop if voltage collapses, current saturates, or wiring heats.

### B. Wake and continuity wiring

The Arduino official pinout identifies D2/PB3, D3/PB0, D4/PA12, D5/PA11, and JCTL VOL_DOWN/GPIO36. **Use the named JCTL signal, not an assumed header orientation or numbering.** Consult the official full pinout and schematic (connector sheet, PDF page 20). Identify the physical connector and pin by its mating orientation and verify with a DMM; do not probe neighboring power/reset/USB boot pins with a live loose lead. JCTL is 1.8 V logic only (2.1 V absolute maximum). No external pull-up to 3.3 V or 5 V is permitted.

- Q1 source to common ground, drain to JCTL VOL_DOWN, gate to selector COM. 100 kΩ from gate to ground. A=GP15, B=UNO D2. A high gate pulls VOL_DOWN low; otherwise the board's own input bias should hold it high. Use no external supply on this drain. With the board awake, verify high-state voltage and low pulse; if bias is absent or the pin identification is uncertain, stop. A 200 ms pulse is a conservative starting value, not a validated minimum.
- Q2 source to common ground, drain to UNO D4, gate to GP14. 100 kΩ from gate to ground. D4 is an input with its internal pullup; Q2 can only sink. This is the independent arm command, not the wake input.
- D3 (heartbeat) → 4.7 kΩ → GP16; selector COM → 4.7 kΩ → GP17; D5 (boot indication) → 4.7 kΩ → GP18. Each Pico input has a 100 kΩ pulldown to ground. These monitor 3.3 V signals only, not JCTL. Power Pico first and disconnect DUT before Pico power is removed, or disconnect signal wiring; avoid back-power through GPIO protection structures. If other attached devices provide power, disconnect them before measuring.
- Change selector only when both boards are unpowered. Start with selector A. Leave Q1 drain disconnected during initial measurement setup and electrical checks. Verify Q1/Q2 pinouts for the exact package; do not assume SOT-23 or TO-92 pins are identical.

### C. Physical layout

Keep the supply and shunt on a terminal block or small fixture next to the UNO Q power header. Put the Pico, two NMOS devices, selector and low-current resistors on the breadboard. Keep I²C wires short (initially <20 cm). Separate switching/power leads from sense leads; Kelvin connections go directly to the shunt terminals. Use the same fixture and cables for every comparison. The UNO Q's internal rail currents are not separately measured.

## 4. Firmware configuration

### Pico 2, Pico W or Feather RP2040

1. Install a current stable MicroPython UF2 **for the board**: for a Pico 2 (RP2350), `RPI_PICO2`, not the original Pico; for a Pico W (RP2040, issue #118), `RPI_PICO_W`, not the Pico 2 build and not the plain `RPI_PICO` build. Hold BOOTSEL during USB connection, copy UF2, then reconnect. See https://micropython.org/download/RPI_PICO2/ and https://micropython.org/download/RPI_PICO_W/. The Pico W has the same 40-pin footprint, so the physical pins in `hardware/connections.csv` are unchanged. Whether an RP2040 holds the 10 ms period is not established (issue #8). The recorder's `start` record names the board and the MicroPython version. **Adafruit Feather RP2040 (issue #125):** install MicroPython's `ADAFRUIT_FEATHER_RP2040` UF2 (https://micropython.org/download/ADAFRUIT_FEATHER_RP2040/), not `RPI_PICO`. Its pins differ from the Pico's and the recorder chooses them from the board's identity (`os.uname().machine`): I²C on `I2C(1)`, GP2 (SDA) and GP3 (SCL), the STEMMA QT connector; arm GP6 (D4), external wake GP7 (D5); heartbeat, wake and boot inputs GP8 (D6), GP9 (D9), GP10 (D10). The identity strings in `main.py`'s `BOARD_PINS` (`Raspberry Pi Pico with RP2040`, `Raspberry Pi Pico2 with RP2350`, `Raspberry Pi Pico W with RP2040`, `Adafruit Feather RP2040 with RP2040`) are built from MicroPython's source and are candidates until each is read on its board; a board not in the table stops the recorder before it emits a record, and the `start` record's `pin_map`, `pins` and `i2c` say which pins were used. The pins and string above are not checked against the board.
2. With the DUT disconnected, use Thonny or `mpremote` to copy `firmware/pico2/main.py` as `/main.py`. Set `SHUNT_OHM`, `OFFSET_V`, `GAIN` to the calibrated values; initial defaults are 0.015 (nominal, from the module's `R015` marking, not measured; issue #119), 0, 1. With calibrated values, also set `CALIBRATION` to the name of the calibration record they come from; while it is `None` the analyzer marks every window `uncalibrated` (issue #154). Verify 0x40 address first if uncertain. Example: `python -m pip install mpremote`; `mpremote connect auto fs cp firmware/pico2/main.py :main.py`; reset board and close mpremote/Thonny before opening the capture program. To interrupt a running script, connect to REPL and send Ctrl-C; edit then restart with Ctrl-D.
3. INA228 CONFIG=0x0000 (ADCRANGE = 0, ±163.84 mV; the archive had 0x0010, ±40.96 mV, issue #119, D59); ADC_CONFIG=0x3B40 for triggered shunt+bus, 1052 µs each, no averaging. Firmware clears stale conversion-ready status, triggers one conversion, polls ready, and reads stable output registers. VSHUNT signed 20-bit ×312.5 nV (datasheet value; 78.125 nV on the narrow range), a code at full scale of either sign is flagged `saturated`; VBUS unsigned positive 20-bit ×195.3125 µV. Current = (shunt voltage − offset)/R × gain. Power = measured load voltage × current. No SHUNT_CAL required for this raw-register method; on-chip energy accumulation is not used.
4. Target sample period = 10 ms (100 Hz). Timing is based on Pico ticks_us with wrap handling. Markers are polled between conversions (not hardware interrupt timestamps); expect millisecond-scale latency and verify with a scope. JSON/USB backpressure and I²C timeouts can increase gaps. Use a continuously draining host; do not claim lossless sampling without checking sequence numbers and timing. The approach measures multi-second energy, not sub-millisecond transients. For high-speed characterization migrate to C/C++ + hardware timer/PIO, alert IRQ and bounded buffers.
5. Output records: `start` (configuration), `sample` (sequence, Pico time, V/I/W, raw codes, cumulative missed/error counters), `event` (heartbeat, boot, gate wake edges), `mark` (host commands), and `acq_error` / `command_error`. All power and GPIO observations use the same Pico clock. A host marker denotes receipt of the command, not an exact Linux event.

### UNO Q STM32

1. Install Arduino IDE 2.x and the Arduino UNO Q / Arduino Zephyr Boards core via Boards Manager; select UNO Q. Use Arduino's documented upload workflow for the installed image. Set **Tools → Startup mode → Immediate**. Do not use Wait for Linux or Wait for App for this test.
2. Open `firmware/uno_q_wake/uno_q_wake.ino`, compile and upload. If using CLI, inspect `arduino-cli board details -b arduino:zephyr:unoq` and select the correct board options and upload port. Example compile: `arduino-cli compile --fqbn arduino:zephyr:unoq --board-options wait_linux_boot:no firmware/uno_q_wake`. Upload with your board's supported port/method; the IDE workflow is preferred until confirmed.
3. Firmware has no Arduino Bridge or Linux dependency. D3 toggles every 250 ms; D5 is high for the first second after sketch start; D4 falling edge arms a one-shot 20-second countdown; D2 then emits 200 ms high to Q1. No automatic repeated wakes. If the MCU resets, the boot marker and heartbeat gap may reveal it; a reset shorter than observation resolution cannot be excluded. The 20-second delay allows time for SSH and Linux suspend entry.
4. After upload, unplug UNO Q USB-C before applying external 5 V. Use Linux SSH over Wi-Fi. Validate the heartbeat and boot marker on an awake board; verify with DMM/scope or the trace. If MCU sketch does not run until Linux starts, recheck startup mode and core release. Do not assume a Linux shutdown preserves MCU execution.

### Linux target

Record board revision, RAM, image version, kernel, boot firmware and Arduino core version for every run. On the UNO Q:

```sh
uname -a
cat /etc/os-release
cat /sys/power/state
cat /sys/power/mem_sleep
find /sys/devices -path '*/power/wakeup' -print 2>/dev/null
ls /sys/power/suspend_stats 2>/dev/null
```

If `deep` is absent, the installed image does not expose deep suspend through this interface; stop that test, report the limitation, and use s2idle only as a separate test. No silent fallback. Inspect the live device tree (optional install `device-tree-compiler`):

**A `deep` that is listed may still be refused (issue #28).** On the lab's unit `mem_sleep` reads `s2idle [deep]`, offered and selected by default, and writing `mem` to `/sys/power/state` with `deep` selected fails with `EINVAL`: on the shipped image and on each of the six others tried (`docs/VALIDATION.md`). The firmware's refusal is the likely cause, not shown. Treat it as an absent `deep`: report the limitation and test s2idle as a separate test, reported as s2idle. Because `deep` is the default, a suspend that does not write `mem_sleep` first asks for `deep`: name the state each time, as `suspend.py` does.

```sh
sudo dtc -I fs -O dts /sys/firmware/devicetree/base > live.dts
grep -A25 'gpio-keys {' live.dts
```

Expect an active-low GPIO36 volume-down key and `wakeup-source` in the upstream device tree. Verify the installed image instead of assuming it matches upstream. Locate the gpio-keys device and its wakeup attribute, typically `/sys/devices/platform/gpio-keys/power/wakeup`. Use the actual path found on the target:

```sh
cat /sys/devices/platform/gpio-keys/power/wakeup
# If present but disabled, enable for this experiment only:
echo enabled | sudo tee /sys/devices/platform/gpio-keys/power/wakeup
```

With Linux awake, use `sudo evtest` (install if needed) to select gpio-keys and verify one KEY_VOLUMEDOWN press/release per external pulse. If no event, resolve wiring, bias, driver or device tree before attempting sleep. Disconnect evtest before power baseline. Preserve the original wake setting and restore it afterward. Do not disable all alternative wake sources: retain a physical recovery method. Record spontaneous wakes and investigate them. An open SSH session, Wi-Fi, USB, RTC or other interrupts can alter behavior.

Copy `target/suspend.py` to your target using `scp target/suspend.py user@uno-q:~/unoq-suspend.py`. Use a separate SSH terminal and authenticate sudo before arming, or run a local root shell via `sudo -s`. `sudo python3 ~/unoq-suspend.py deep` selects `deep`, writes `mem` directly, and reports state snapshots before/after. It does not change boot configuration. It checks that the chosen variant is offered, and measures elapsed suspend time via CLOCK_BOOTTIME minus CLOCK_MONOTONIC. A successful return, boot ID continuity, positive suspended duration, suspend_stats and physical power trace together are stronger evidence than any one alone. Do not use a password prompt during a timed trial. Restore the original `/sys/power/mem_sleep` setting after testing.

## 5. Host setup and first test

On macOS, Linux or Windows with Python 3.10+, install the recorder dependency:

```sh
python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r host/requirements.txt
python -m serial.tools.list_ports
python host/capture.py --port /dev/ttyACM0 --out trial01.ndjson
# macOS usually /dev/cu.usbmodem... ; Windows COMn
```

Use a new trace filename every time (capture refuses overwrite). The program continuously saves samples and prints non-sample records other than heartbeat. Wait at least 10 seconds for stable acquisition. Type commands into the capture terminal, one per line. Mark labels must be unique within a trace. Keep the host awake, disable USB selective suspend if necessary, and don't run other serial clients.

**Calibration before target measurements:**

- Power INA228 from Pico, apply the 5 V supply common-mode with no load attached to IN−, record zero current for 30–60 s; estimate average raw shunt voltage and use it for `OFFSET_V`. Verify both shunt sense terminals are at approximately 5 V with zero current, not floating. Check bus voltage versus DMM.
- Connect a known load (e.g. electronic load at 0.05, 0.1, 0.5, 1 A, then up to 3 A if safely rated); measure reference current with suitable DMM/electronic load and fit gain after zero correction. Record temperature and reference uncertainty. Reflash with calibrated values. Don't claim 20-bit resolution as 20-bit accuracy.
- Confirm current sign positive under load. Compare integrated energy for a constant load to reference V × I × duration. Verify raw data near zero and saturation flags; choose wider shunt range only with corresponding firmware LSB change. Measure actual load-side voltage and confirm no undervoltage. At 100 Hz very short peaks may be missed; an oscilloscope or higher-speed profiler is needed to establish true peak current.

### Phase 1 — External wake and baseline

1. Selector A, Q1 drain initially disconnected. Boot UNO Q and record 60 s optimized idle after stabilization. In capture terminal type `MARK idle_start`, wait 60 s, `MARK idle_end`. Keep Wi-Fi state, LEDs, MCU heartbeat, power input and external loads identical across comparison.
2. Confirm physical wake waveform and awake GPIO event with Q1 connected. Type `ARM_PICO 1000` and check GP17 rises for about 200 ms, and `evtest` reports expected press/release. Wait for completion before another arm.
3. In separate SSH session authenticate sudo. Ensure manual recovery via board power button or power cycling is available. Start a new trace. Type `MARK request`, then `ARM_PICO 20000`. Immediately run `sudo python3 ~/unoq-suspend.py s2idle` in SSH terminal; do not repeatedly ping the DUT during sleep. If SSH returns before the wake pulse, record early wake, not success. Save target stdout/stderr and post-resume `journalctl -k -b` (especially PM, USB and wake IRQ messages). When the command returns, type `MARK ready` in capture; this is operator/SSH return timing, not exact kernel latency. Wait at least 5 s, type `MARK end`, then `quit`.
4. Verify same boot ID, positive suspended interval, one intended gate pulse, lower stable power if any, and no failed suspend counter increment. Check Wi-Fi and Arduino Bridge recovery as separate tests. If no resume within a predefined 60 s after wake, use manual recovery and save partial evidence; do not continue automatic cycles. Re-run with `deep` only after s2idle is understood and deep is exposed and has been entered once (issue #28, section 4).

### Phase 2 — MCU-triggered wake

Power down both boards, move selector to B, boot and start capture. Confirm D3 heartbeat and D5 startup pulse. With target awake, type `ARM_MCU`; wait 20 s and verify D2/GP17 pulse and Linux key event. Repeat sleep trial as above, using `ARM_MCU` instead of `ARM_PICO 20000`. Pico sends a 200 ms arm pulse to D4, then the STM32 times its own 20-second delay. Pico does not drive Q1 in this mode. Confirm continuous D3 edges during the whole interval and no D5 rising edge. Compare against external wake to isolate failures.

### Phase 3 — Endurance and controls

After one successful run in each configuration, repeat 10 then 100 cycles with unique filenames and recorded state. Allow at least 10 s of stable awake idle between cycles. Do not advance when a trial fails. For each run capture the target JSON and kernel log, wake source, time until ready, heartbeat continuity and energy. This initial package uses operator-triggered trials rather than unattended cycling; a host orchestration wrapper can be added after the hardware has been validated. Test at least one negative control: arm without suspend, suspend with a known alternate wake source, and optionally measure MCU sketch with heartbeat disabled as a separate baseline. Check for unexpected wake sources from `/sys/kernel/debug/wakeup_sources` if available (root; debugfs may need mounting). Avoid diagnostic traffic during measured sleep. A board that merely attempts suspend and immediately returns is a failure, not a valid sleep baseline.

## 6. Analysis and acceptance

```sh
python host/analyze.py trial01.ndjson --start idle_start --end idle_end
python host/analyze.py trial02.ndjson --start request --end ready
```

Use extra unique marks for stable sleep analysis, if possible: e.g. `MARK sleep_start` 5 s after suspend request and `MARK sleep_end` 3 s before expected wake. Inspect the trace to confirm actual stable plateau and selected state; never assume marks are physical entry/exit. Use the same power configuration and matching window lengths for idle and sleep comparisons. For transition energy use a fixed complete cycle window including entry, sleep, wake and settled idle; compare to staying idle for the same total duration, and account for useful work identically. `ready` is operator/SSH return and may overestimate application latency. For precise application-ready timing, add a separately verified physical marker or timestamped protocol on a shared clock.

The analyzer integrates consecutive valid samples with trapezoidal integration and rejects windows with missing sequence intervals, saturation, invalid records or <98% coverage. It returns covered-only energy rather than inventing missing energy. Treat `valid_energy=false` as a failed measurement. Report sample rate, minimum voltage and maximum *sampled* current, not true transient peak. `max_heartbeat_gap_s` should be approximately 0.25 s or below 0.5 s with this polling design (calibrate timing tolerance). Zero boot edges and continuous heartbeat suggest continuity; they do not rule out every possible sub-sample reset. Verify Linux boot ID and target clock data independently.

For stable plateaus, calculate `ΔP = P_idle − P_sleep`. For complete matched intervals, `net savings = E_idle − E_cycle`. If a transition's overhead above the sleep baseline is measured as `E_transition`, the simplified break-even duration is `E_transition / ΔP` for positive ΔP. This formula assumes the same interval accounting and no change in useful workload. Report uncertainty, workload and temperature. Compare repeated trials (median, range, failures, p95/p99 where sample count supports them). A 100/100 success result is preliminary reliability evidence, not proof of production reliability. The proposed initial engineering goal is <150 mW suspended board power and 100/100 correct resumes, not a vendor guarantee. Negative results are valuable.

### Stating an uncalibrated figure (issue #154)

A verdict with `uncalibrated: true` was made with nominal constants. Its `uncertainty` is a worst-case sum of datasheet and vendor maximum values (candidates, none measured here) and not an accuracy the lab has shown; it does not set the uncertainty AC-002 asks for. By arithmetic from those values, at 5 V it is about 0.38 % of power at 0.05 A, 0.27 % at 0.3 A and 0.26 % at 1 A.

State all of this with the figure, beside the trace that produced it:

- **That it is uncalibrated**, with the verdict's `uncertainty` terms and its `not_included` list. Where `uncertainty` is null, say that there is no bound, and give `uncertainty_absent_because`.
- **Measurement point:** where the shunt sits in the supply path, and what is downstream of it (regulators, peripherals, an adapter). It is whole-board input power at that point.
- **Where bus voltage is sensed:** the load side (IN−), as section 3 asks, or the supply side (IN+). Check it on the module; do not assume it. Adafruit's guide says the module's VBUS jumper, open by default, joins VBUS to VIN+, the supply side: closed, the power includes the shunt's own drop (15 mV at 1 A in 15 mΩ, 0.3 % of 5 V, more than the whole bound). Sensed at the load side, the VBUS pin's current (about 5 µA at 5 V, from the datasheet's typical 1 MΩ) goes through the shunt and is counted as load.
- **Zero-current reading:** the shunt code with the supply applied and no load, from a trace of its own taken the same day with the same wiring. State it; do not subtract it from the figure, since `OFFSET_V` stays 0 in an uncalibrated figure.
- **Temperature:** at the sensor, and how it was read. The bound's values are at 25 °C. The datasheet's maximum gain drift is ±20 ppm/°C for shunt and for bus each, so 10 °C away adds up to 0.04 % of power from these two alone, and the shunt's own coefficient is not known.
- **Counts:** the verdict's `saturated_samples`, `error_records`, `gap_intervals`, `coverage_fraction` and `valid_energy`, and the trace's last cumulative `missed` and `errors`.

## 7. Known limitations / safety gates

- Deep suspend, JCTL GPIO wake, input bias in deep sleep, and MCU continuity are unverified on the actual board. The upstream device tree is not proof of shipping image configuration. The system may hang or wake spontaneously. Ensure recovery and back up data before suspend testing. No PCB modifications or PMIC register writes are prescribed.
- An INA228 measures averaged sequential voltage/current conversions, not simultaneous oscilloscope samples. Calibration, noise, timing and shunt tolerance bound accuracy. This is input power, not isolated STM32 or Qualcomm rail power. Peripheral and regulator consumption remain included.
- The firmware uses MicroPython USB CDC and polling. Actual performance and board compatibility require bring-up; serial blocking could distort pulse timing, so validate with a scope. Use hardware timer/IRQ in a later implementation if precise edges or higher sample rates are required.
- STM32 firmware build/upload and Pico firmware execution have not been tested on hardware. Host/target Python syntax and synthetic energy tests are verified locally. No fabricated power or wake measurements are included.
- The test is deliberately operator-supervised until actual recovery has been proven. A future unattended run needs a watchdog/recovery control, per-trial timeouts and explicit application health assertions.

## 8. Reference documentation

1. Arduino UNO Q power input and I/O specifications: https://docs.arduino.cc/tutorials/uno-q/power-specification/
2. Arduino UNO Q official pinout: https://docs.arduino.cc/resources/pinouts/ABX00162-full-pinout.pdf
3. Arduino UNO Q schematic, connector sheet (PDF page 20): https://docs.arduino.cc/resources/schematics/ABX00162-schematics.pdf
4. TI INA228 datasheet, SLYS021A, tables 7-5, 7-6, 7-9, 7-10, 7-16: https://www.ti.com/lit/ds/symlink/ina228.pdf
5. Upstream UNO Q device tree, gpio-keys entries (GPIO36 and GPIO96): https://linux.googlesource.com/linux/kernel/git/torvalds/linux/+/146cc263e457ff6055fe7829e4f4f4b0b5d5dd86/arch/arm64/boot/dts/qcom/qrb2210-arduino-imola.dts
6. Arduino forum discussion of MCU startup mode and resets: https://forum.arduino.cc/t/can-the-stm32u585-mcu-keep-running-uninterrupted-while-the-qrb2210-mpu-reboots-or-enters-sleep-on-arduino-uno-q/1447600
7. Linux sleep states: https://docs.kernel.org/admin-guide/pm/sleep-states.html
8. Pico 2 MicroPython: https://micropython.org/download/RPI_PICO2/; Pico W MicroPython (issue #118): https://micropython.org/download/RPI_PICO_W/; Feather RP2040 MicroPython (issue #125): https://micropython.org/download/ADAFRUIT_FEATHER_RP2040/

The design is a proposal derived from these published interfaces, not a validated hardware reference design. Verify the documentation for your actual board revision before construction.
